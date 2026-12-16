import { oauth, random, same, type OAuthEnv, type Session } from "./oauth.ts"
import { Tuya, type TuyaEnv } from "./tuya.ts"
import { states, translate, type Command } from "./device.ts"

interface Env extends OAuthEnv,TuyaEnv {
  BRIDGE:DurableObjectNamespace; ST_CLIENT_ID:string; ST_CLIENT_SECRET:string
  ST_DEVICE_PROFILE_ID:string; ST_ZEROWELL_NAMESPACE:string
}
interface Payload {
  headers?:{interactionType:string;requestId:string}
  authentication?:{token:string}
  callbackAuthentication?:{clientId:string;code:string}
  callbackUrls?:{oauthToken:string;stateCallback:string}
  devices?:{externalDeviceId:string;commands?:Command[]}[]
}
interface Callback { origin:string; access:string; refresh:string; until:number }
function headers(interactionType:string,requestId:string=random()) {
  return {schema:"st-schema",version:"1.0",interactionType,requestId}
}
const send=(url:string,body:unknown)=>fetch(url,{method:"POST",headers:{"content-type":"application/json"},
  body:JSON.stringify(body),signal:AbortSignal.timeout(6000),redirect:"manual"})

export default {
  async fetch(req:Request,env:Env) {
    const path=new URL(req.url).pathname
    if(!["/healthz","/oauth/authorize","/oauth/token","/st/schema"].includes(path)) return new Response(null,{status:404})
    if(req.method!=="POST" && !(req.method==="GET" && ["/oauth/authorize","/healthz"].includes(path)))
      return new Response(null,{status:405})
    if(Number(req.headers.get("content-length"))>65536) return new Response(null,{status:413})
    return env.BRIDGE.get(env.BRIDGE.idFromName("zerowell")).fetch(req)
  }
} satisfies ExportedHandler<Env>

export class Bridge {
  private env:Env
  private db:DurableObjectStorage
  private tuya:Tuya
  // Serialize polling, token rotation and commands, including across network awaits.
  private queue:Promise<void>=Promise.resolve()
  constructor(ctx:DurableObjectState, env:Env) {
    this.env=env
    this.db=ctx.storage
    this.tuya=new Tuya(env,this.db)
  }
  private run<T>(fn:()=>Promise<T>) {
    const task=this.queue.then(fn)
    this.queue=task.then(()=>{},()=>{})
    return task
  }
  fetch(req:Request) {
    return this.run(async()=>{
      const path=new URL(req.url).pathname
      if(path==="/healthz") {
        const linked=!!await this.db.get("callback")
        const sync=linked ? await this.db.get<{read:number;push:number;error:boolean}>("sync") : null
        const alarm=await this.db.getAlarm()
        return Response.json({status:"ok",model:"ZWH-820WI_V3",linked,
          authorized:!!await this.db.get("session"),
          callback_status:linked ? "active" : await this.db.get("grantStatus")??"pending",
          polling:linked && alarm!==null && alarm>Date.now()-90000,
          last_read:sync?.read || null, last_push:sync?.push || null, sync_error:sync?.error??false},
          {headers:{"cache-control":"no-store"}})
      }
      if(path.startsWith("/oauth/")) return oauth(req,this.env,this.db)
      const body=await req.json<Payload>().catch(()=>null)
      if(!body?.headers?.interactionType) return new Response(null,{status:400})
      return Response.json(await this.schema(body))
    }).catch(()=>Response.json({error:"unavailable"},{status:503}))
  }

  private async schema(body:Payload) {
    const {interactionType:type,requestId}=body.headers!
    const reply={headers:headers(type.replace(/Request$/,"Response"),requestId)}
    const fail=(errorEnum:string)=>({...reply,globalError:{errorEnum,detail:errorEnum}})
    const session=await this.db.get<Session>("session")
    if(!session || !same(body.authentication?.token??"",session.access)) return fail("INVALID-TOKEN")
    if(session.until<Date.now()) return fail("TOKEN-EXPIRED")
    const externalDeviceId=this.env.DEVICE_ID
    switch(type) {
      case "integrationDeleted":
        await this.db.deleteAlarm()
        await this.db.delete(["session","callback","last","info","tuya","sync","grantStatus","grantRequested"])
        return reply
      case "interactionResult":return reply
      case "discoveryRequest": {
        // Recover missing callback credentials after a clean migration. Do not
        // rotate valid grants or ask for a new grant on every discovery.
        const requested=await this.db.get<number>("grantRequested")??0
        const recover=!await this.db.get("callback") && Date.now()-requested>60000
        if(recover) await this.db.put("grantRequested",Date.now())
        return {...reply,...(recover && {requestGrantCallbackAccess:true}),devices:[{externalDeviceId,friendlyName:"ZWH-820WI_V3",
          manufacturerInfo:{manufacturerName:"ZEROWELL",modelName:"ZWH-820WI_V3",hwVersion:"V3",swVersion:"1.0.7"},
          deviceContext:{categories:["humidifier"]},deviceHandlerType:this.env.ST_DEVICE_PROFILE_ID}]}
      }
      case "grantCallbackAccess": {
        const auth=body.callbackAuthentication, urls=body.callbackUrls
        if(!auth?.code || (auth.clientId && auth.clientId!==this.env.ST_CLIENT_ID) || !urls) {
          await this.db.put("grantStatus","invalid_client")
          return fail("INVALID-CLIENT")
        }
        const origin=urls.oauthToken?.split("/oauth/token")[0]
        if(!/^https:\/\/c2c-(ap|us|eu)\.smartthings\.com$/.test(origin) ||
          urls.oauthToken!==origin+"/oauth/token" || urls.stateCallback!==origin+"/device/events") {
          await this.db.put("grantStatus","invalid_url")
          return fail("BAD-REQUEST")
        }
        try {
          await this.exchange(origin,{grantType:"authorization_code",code:auth.code})
          await this.db.delete(["last","sync","grantStatus","grantRequested"])
          await this.db.setAlarm(Date.now()+1000)
          return reply
        } catch (e) {
          const reason=e instanceof Error && /^exchange_\d{3}$/.test(e.message) ? e.message : "exchange_failed"
          await this.db.put("grantStatus",reason)
          return fail("INVALID-CODE")
        }
      }
      case "stateRefreshRequest":
      case "commandRequest": {
        const deviceState=[]
        for(const item of body.devices??[]){
          const error=(errorEnum:string)=>({externalDeviceId:item.externalDeviceId,deviceError:[{errorEnum,detail:errorEnum}]})
          if(item.externalDeviceId!==externalDeviceId){deviceState.push(error("DEVICE-NOT-FOUND"));continue}
          try {
            const {dp,online}=await this.tuya.read(true)
            if(type==="commandRequest"){
              if(!online){deviceState.push(error("DEVICE-UNAVAILABLE"));continue}
              let patch
              try {patch=translate(dp,item.commands??[],this.env.ST_ZEROWELL_NAMESPACE)}
              catch {deviceState.push(error("CAPABILITY-NOT-SUPPORTED"));continue}
              if(Object.keys(patch).length) {
                await this.tuya.write(patch)
                Object.assign(dp,patch)
                await this.db.delete("last")
              }
            }
            deviceState.push({externalDeviceId,states:states(dp,online,this.env.ST_ZEROWELL_NAMESPACE)})
          } catch {deviceState.push(error("DEVICE-UNAVAILABLE"))}
        }
        return {...reply,deviceState}
      }
      default:return fail("INVALID-INTERACTION-TYPE")
    }
  }

  private async exchange(origin:string,grant:{grantType:string;code?:string;refreshToken?:string}) {
    const r=await send(origin+"/oauth/token",{
      headers:headers(grant.code?"accessTokenRequest":"refreshAccessTokens",crypto.randomUUID()),
      callbackAuthentication:{...grant,clientId:this.env.ST_CLIENT_ID,clientSecret:this.env.ST_CLIENT_SECRET}
    })
    if(!r.ok) throw Error("exchange_"+r.status)
    const {callbackAuthentication:a}=await r.json<{callbackAuthentication:{
      accessToken:string;refreshToken:string;expiresIn:number}}>()
    if(!a?.accessToken || !(a.refreshToken || grant.refreshToken)) throw Error("callback grant")
    const cb:Callback={origin,access:a.accessToken,refresh:a.refreshToken||grant.refreshToken!,
      until:Date.now()+(a.expiresIn||86400)*1000}
    await this.db.put("callback",cb)
    return cb
  }

  alarm() {
    return this.run(async()=>{
      let cb=await this.db.get<Callback>("callback")
      if(!cb) return
      // Re-arm before I/O so a transient Tuya or SmartThings failure cannot stop polling.
      await this.db.setAlarm(Date.now()+30000)
      const sync=await this.db.get<{read:number;push:number;error:boolean}>("sync") ??
        {read:0,push:0,error:false}
      try {
        const {dp,online}=await this.tuya.read(false)
        sync.read=Date.now()
        sync.error=false
        const snapshot=states(dp,online,this.env.ST_ZEROWELL_NAMESPACE)
        const key=JSON.stringify(snapshot)
        if(key===await this.db.get("last")) return
        const push=(c:Callback)=>send(c.origin+"/device/events",{
          headers:headers("stateCallback"),authentication:{tokenType:"Bearer",token:c.access},
          deviceState:[{externalDeviceId:this.env.DEVICE_ID,states:snapshot}]
        })
        const refresh=()=>this.exchange(cb!.origin,{grantType:"refresh_token",refreshToken:cb!.refresh})
        if(cb.until<Date.now()+60000) cb=await refresh()
        let r=await push(cb)
        if(r.status===401) r=await push(await refresh())
        if(r.ok) {
          await this.db.put("last",key)
          sync.push=Date.now()
        }
        else if(r.status===410) {
          await this.db.delete("callback")
          await this.db.deleteAlarm()
        } else throw Error("callback")
      } catch {
        sync.error=true
        await this.db.setAlarm(Date.now()+60000)
      } finally {
        await this.db.put("sync",sync)
      }
    })
  }
}
