import type {Dps} from "./device.ts"

const enc = new TextEncoder()
function hex(data:ArrayBuffer) {
  return Array.from(new Uint8Array(data),v=>v.toString(16).padStart(2,"0")).join("")
}
export async function signature(id:string,secret:string,token:string,t:string,nonce:string,path:string,body="") {
  const hash=hex(await crypto.subtle.digest("SHA-256",enc.encode(body)))
  const key=await crypto.subtle.importKey("raw",enc.encode(secret),{name:"HMAC",hash:"SHA-256"},false,["sign"])
  const data=id+token+t+nonce+(body?"POST":"GET")+"\n"+hash+"\n\n"+path
  return hex(await crypto.subtle.sign("HMAC",key,enc.encode(data))).toUpperCase()
}
export interface TuyaEnv { TUYA_ACCESS_ID:string; TUYA_ACCESS_SECRET:string; DEVICE_ID:string }
type Token={token:string; until:number}
type Reply<T>={success:boolean; result:T; code?:number}
export class Tuya {
  private env:TuyaEnv
  private store:DurableObjectStorage
  constructor(env:TuyaEnv,store:DurableObjectStorage) { this.env=env; this.store=store }

  private async signed<T>(path:string, token:string,body="") {
    const t=String(Date.now()), nonce=crypto.randomUUID().replaceAll("-","")
    const client_id=this.env.TUYA_ACCESS_ID
    const sign=await signature(client_id,this.env.TUYA_ACCESS_SECRET,token,t,nonce,path,body)
    const response=await fetch("https://openapi.tuyaus.com"+path,{
      method:body?"POST":"GET",body:body||undefined,signal:AbortSignal.timeout(5000),
      headers:{client_id,t,sign,nonce,sign_method:"HMAC-SHA256","content-type":"application/json",
        ...(token && {access_token:token})}
    })
    if(!response.ok) throw Error("Tuya HTTP "+response.status)
    return response.json<Reply<T>>()
  }
  private async token(force=false) {
    const old=await this.store.get<Token>("tuya")
    if(!force && old && old.until>Date.now()+60000) return old.token
    const r=await this.signed<{access_token:string;expire_time:number}>("/v1.0/token?grant_type=1","")
    if(!r.success || !r.result.access_token) throw Error("Tuya auth")
    const token=r.result.access_token
    await this.store.put("tuya",{token,until:Date.now()+r.result.expire_time*1000})
    return token
  }
  private async api<T>(path:string,body="") {
    let r=await this.signed<T>(path,await this.token(),body)
    if(!r.success && [1010,1011,1012].includes(Number(r.code)))
      r=await this.signed<T>(path,await this.token(true),body)
    return r
  }
  async read(fresh:boolean) {
    const id=this.env.DEVICE_ID
    let info=await this.store.get<{online:boolean;until:number}>("info")
    if(fresh || !info || info.until<Date.now()) {
      const r=await this.api<{online:boolean;product_id:string}>("/v1.0/devices/"+id)
      if(!r.success || r.result.product_id!=="kah29v0h4wdut7pc") throw Error("Device mismatch")
      info={online:r.result.online,until:Date.now()+300000}
      await this.store.put("info",info)
    }
    const r=await this.api<{properties:{code:string;value:string|number|boolean}[]}>(
      "/v2.0/cloud/thing/"+id+"/shadow/properties")
    if(!r.success) throw Error("Missing properties")
    const dp:Dps=Object.fromEntries(r.result.properties.map(p=>[p.code,p.value]))
    if(typeof dp.switch!=="boolean") throw Error("Incomplete status")
    return {dp,online:info.online}
  }
  async write(patch:Dps) {
    const id=this.env.DEVICE_ID
    let r=await this.api<boolean>("/v2.0/cloud/thing/"+id+"/shadow/properties/issue",
      JSON.stringify({properties:JSON.stringify(patch)}))
    if(!r.success) r=await this.api<boolean>("/v1.0/iot-03/devices/"+id+"/commands",
      JSON.stringify({commands:Object.entries(patch).map(([code,value])=>({code,value}))}))
    if(!r.success || r.result===false) throw Error("Tuya command")
  }
}
