import {test} from "node:test"
import assert from "node:assert/strict"
import {timingSafeEqual,createHmac,createHash} from "node:crypto"
import {Bridge} from "../src/index.ts"
import {states,translate} from "../src/device.ts"
import controls from "../src/controls.ts"
import {signature} from "../src/tuya.ts"

Object.assign(crypto.subtle,{timingSafeEqual})
const dp={switch:true,sleep:false,level:"Auto",fault:0,humidity_current:555,temp_current:229,
  switch_8:false,ramp_rate:"Off",tvoc:370,tvoc_quality_value:"mild",filter_life:0,
  countdown_set:"cancel",switch_1:true,child_lock:false,adjust_humidity:"normal",auto_humidity_adj:"55"}

test("v4 choices roundtrip, including inverted DP 102 and sleep/airflow interactions",()=>{
  for(const [cap,c] of Object.entries(controls)){
    for(const [value,raw] of Object.entries(c.values)){
      const patch=translate(dp,[{capability:"ns."+cap,command:c.cmd,arguments:[value]}],"ns")
      assert.deepEqual(patch,{[c.code]:raw})
      assert.equal(states({...dp,...patch},true,"ns").find(s=>s.attribute===c.attr)?.value,value)
    }
  }
  assert.equal(states(dp,true,"ns").length,17)
  assert.equal(states(dp,true,"ns").find(s=>s.attribute==="display")?.value,"on")
  assert.deepEqual(translate({...dp,sleep:true},[{capability:"ns.zerowellAirflow",command:"setAirflow",arguments:["high"]}],"ns"),{sleep:false,level:"Turbo"})
  assert.throws(()=>translate(dp,[{capability:"st.fanSpeed",command:"setFanSpeed",arguments:[0]}],"ns"))
  assert.throws(()=>translate(dp,[{capability:"ns.zerowellTimer",command:"setTimer",arguments:["h7"]}],"ns"))
})
test("DP 101 is true when muted and false when buttons make sound",()=>{
  for(const [mute,muted] of [["on",true],["off",false]] as const){
    const cmd={capability:"ns.zerowellMute",command:"setMute",arguments:[mute]}
    assert.deepEqual(translate(dp,[cmd],"ns"),{switch_1:muted})
    assert.equal(states({...dp,switch_1:muted},true,"ns").find(s=>s.attribute==="mute")?.value,mute)
  }
})
test("Tuya signed POST",async()=>{
  const body=JSON.stringify({properties:JSON.stringify({switch:true})})
  const hash=createHash("sha256").update(body).digest("hex")
  const expected=createHmac("sha256","secret").update("idtoken123noncePOST\n"+hash+"\n\n/issue").digest("hex").toUpperCase()
  assert.equal(await signature("id","secret","token","123","nonce","/issue",body),expected)
})

test("single-account OAuth, callback allowlist, refresh, alarm retries and revocation",async t=>{
  const db=new Map()
  let alarm=null, pushes=0, reads=0, info=0
  const writes=[]
  const store={get:k=>db.get(k),put:(k,v)=>typeof k==="string"?db.set(k,v):
      Object.entries(k).forEach(([key,val])=>db.set(key,val)),
    delete:k=>[k].flat().forEach(x=>db.delete(x)),transaction:fn=>fn(store),
    setAlarm:at=>alarm=at,deleteAlarm:()=>alarm=null,getAlarm:()=>alarm}
  const env={OAUTH_CLIENT_ID:"id",OAUTH_CLIENT_SECRET:"s",ADMIN_PIN:"001234",DEVICE_ID:"dev",
    ST_CLIENT_ID:"client",ST_CLIENT_SECRET:"cs",ST_ZEROWELL_NAMESPACE:"ns",TUYA_ACCESS_ID:"id",TUYA_ACCESS_SECRET:"s"}
  const bridge=new Bridge({storage:store},env)
  const post=(path,body)=>bridge.fetch(new Request("https://example.com/"+path,{method:"POST",body}))
  const auth={client_id:"id",redirect_uri:"https://c2c-ap.smartthings.com/oauth/callback",pin:env.ADMIN_PIN}
  assert.equal((await post("oauth/authorize",new URLSearchParams({...auth,redirect_uri:"https://evil.example"}))).status,400)
  const redirect=await post("oauth/authorize",new URLSearchParams(auth))
  const code=new URL(redirect.headers.get("location")).searchParams.get("code")
  const exchange=payload=>post("oauth/token",new URLSearchParams({client_id:"id",client_secret:"s",...payload}))
  const grant={code,grant_type:"authorization_code",redirect_uri:auth.redirect_uri}
  let session=await (await exchange(grant)).json()
  assert.ok(session.access_token)
  assert.equal((await exchange(grant)).status,400)
  const send=async(type,extra={})=>(await post("st/schema",JSON.stringify({headers:{interactionType:type,requestId:"test"},
    authentication:{token:session.access_token},...extra}))).json()
  assert.equal((await send("discoveryRequest")).requestGrantCallbackAccess,true)
  assert.equal((await send("discoveryRequest")).requestGrantCallbackAccess,undefined)
  const cb={callbackAuthentication:{clientId:"client",code:"code"},callbackUrls:{
    oauthToken:"https://c2c-ap.smartthings.com/oauth/token",stateCallback:"https://evil.example"}}
  assert.ok((await send("grantCallbackAccess",cb)).globalError)
  cb.callbackUrls.stateCallback="https://c2c-ap.smartthings.com/device/events"
  t.mock.method(globalThis,"fetch",async(url,opts)=>{
    if(url.startsWith("https://c2c-ap.smartthings.com/")) assert.equal(opts.redirect,"manual")
    if(url.endsWith("/oauth/token")) return Response.json({callbackAuthentication:{accessToken:"a",refreshToken:"r"}})
    if(url.endsWith("/device/events")){
      assert.equal(JSON.parse(opts.body).deviceState[0].states.length,17)
      return new Response(null,{status:++pushes===1?500:204})
    }
    if(url.includes("/token?"))return Response.json({success:true,result:{access_token:"tuya",expire_time:7200}})
    if(url.endsWith("/devices/dev")){info++;return Response.json({success:true,result:{online:true,product_id:"kah29v0h4wdut7pc"}})}
    if(url.endsWith("/shadow/properties/issue")){
      writes.push(JSON.parse(JSON.parse(opts.body).properties))
      return Response.json({success:true,result:true})
    }
    assert.ok(url.endsWith("/shadow/properties"))
    reads++
    return Response.json({success:true,result:{properties:Object.entries(dp).map(([code,value])=>({code,value}))}})
  })
  assert.equal((await send("grantCallbackAccess",cb)).globalError,undefined)
  assert.equal((await send("discoveryRequest")).requestGrantCallbackAccess,undefined)
  assert.ok(alarm)
  await bridge.alarm(); await bridge.alarm(); await bridge.alarm()
  assert.deepEqual([reads,info,pushes],[3,1,2])
  const health=await (await bridge.fetch(new Request("https://example.com/healthz"))).json()
  assert.ok(health.linked && health.authorized && health.polling && health.last_push && health.last_read)
  assert.equal(health.sync_error,false)
  for(const value of ["off","on"]){
    const command={component:"main",capability:"ns.zerowellMute",command:"setMute",arguments:[value]}
    const response=await send("commandRequest",{devices:[{externalDeviceId:"dev",commands:[command]}]})
    assert.equal(response.deviceState[0].states.find(s=>s.attribute==="mute").value,value)
  }
  assert.deepEqual(writes,[{switch_1:false},{switch_1:true}])
  session=await (await exchange({grant_type:"refresh_token",refresh_token:session.refresh_token})).json()
  assert.equal((await send("discoveryRequest")).devices.length,1)
  await send("integrationDeleted")
  assert.equal(alarm,null)
  assert.equal((await send("discoveryRequest")).globalError.errorEnum,"INVALID-TOKEN")
})
