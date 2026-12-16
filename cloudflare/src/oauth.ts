export interface OAuthEnv { OAUTH_CLIENT_ID:string; OAUTH_CLIENT_SECRET:string; ADMIN_PIN:string }
export type Session={access:string; refresh:string; until:number}
type Grant={code:string; redirect:string; until:number}

export const random=()=>crypto.randomUUID().replaceAll("-","")+crypto.randomUUID().replaceAll("-","")
const headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff"}
function reject(error:string,status=400) {return Response.json({error},{status,headers})}
export function same(a:string,b:string) {
  const enc=new TextEncoder(),x=enc.encode(a),y=enc.encode(b)
  return !!a && x.length===y.length && crypto.subtle.timingSafeEqual(x,y)
}
function html(s:string) {return s.replaceAll("&","&amp;").replaceAll('"',"&quot;").replaceAll("<","&lt;").replaceAll(">","&gt;")}

export async function oauth(req:Request,env:OAuthEnv,db:DurableObjectStorage) {
  const url=new URL(req.url)
  const form=req.method==="GET"?url.searchParams:new URLSearchParams(await req.text())
  const get=(name:string)=>form.get(name)??""
  const redirect=get("redirect_uri")
  if(url.pathname==="/oauth/authorize") {
    if(get("client_id")!==env.OAUTH_CLIENT_ID || (get("response_type")||"code")!=="code")
      return reject("invalid_client")
    let target:URL
    try {target=new URL(redirect)} catch {return reject("invalid_redirect_uri")}
    if(target.protocol!=="https:" || target.port || target.username || target.password || target.hash ||
       !/^[a-z0-9.-]+\.(smartthings\.com|samsungiotcloud\.com)$/.test(target.hostname))
      return reject("invalid_redirect_uri")
    if(req.method==="GET") {
      const fields=["client_id","redirect_uri","state"].map(k=>
        '<input type="hidden" name="'+k+'" value="'+html(get(k))+'">').join("")
      return new Response(`<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>제로웰 가습기 연결</title>
<style>body{font:16px/1.6 system-ui;background:#f1f6fb;color:#142844;margin:8vh auto;max-width:400px;padding:20px}
form{padding:28px;border-radius:22px;background:white}input,button{font:inherit;width:100%;padding:14px;box-sizing:border-box;border-radius:12px;border:1px solid #ccdae8}
button{background:#095acb;color:white;margin-top:18px}input{letter-spacing:.4em;margin-top:8px}h1{font-size:24px}</style>
<form method="post" action="/oauth/authorize"><small>ZEROWELL · ZWH-820WI_V3</small><h1>SmartThings 연결</h1>
<p>연결하면 SmartThings에서 가습기 상태를 확인하고 기기를 제어할 수 있습니다.</p>${fields}
<label>연동 PIN 6자리<input name="pin" type="password" inputmode="numeric" maxlength="6" pattern="[0-9]{6}" required></label>
<button>연결 승인</button></form></html>`,{headers:{...headers,"Content-Type":"text/html;charset=utf-8",
        "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"}})
    }
    const now=Date.now()
    const failures=(await db.get<number[]>("fails")??[]).filter(t=>now-t<900000)
    if(failures.length>=5) return reject("잠시 후 다시 시도하세요.",429)
    if(!same(get("pin"),env.ADMIN_PIN)) {
      await db.put("fails",[...failures,now])
      return reject("PIN을 확인하세요.",401)
    }
    const code=random()
    await db.put({fails:[],grant:{code,redirect,until:now+300000}})
    target.searchParams.set("code",code)
    if(get("state")) target.searchParams.set("state",get("state"))
    return new Response(null,{status:302,headers:{...headers,Location:target.href}})
  }
  let id=get("client_id"),secret=get("client_secret")
  const auth=req.headers.get("authorization")
  if(auth?.startsWith("Basic ")) {
    try { [id,secret]=atob(auth.slice(6)).split(":") } catch {return reject("invalid_client",401)}
  }
  if(id!==env.OAUTH_CLIENT_ID || !same(secret,env.OAUTH_CLIENT_SECRET)) return reject("invalid_client",401)
  const ttl=2592000
  const session:Session={access:random(),refresh:random(),until:Date.now()+ttl*1000}
  const ok=await db.transaction(async tx=>{
    if(get("grant_type")==="authorization_code"){
      const grant=await tx.get<Grant>("grant")
      if(!grant || grant.until<Date.now() || grant.redirect!==redirect || !same(get("code"),grant.code)) return false
      await tx.delete(["grant","callback","last"])
    } else if(get("grant_type")==="refresh_token"){
      const old=await tx.get<Session>("session")
      if(!old || !same(get("refresh_token"),old.refresh)) return false
    } else return false
    await tx.put("session",session)
    return true
  })
  if(!ok) return reject("invalid_grant")
  return Response.json({access_token:session.access,refresh_token:session.refresh,expires_in:ttl,token_type:"Bearer"},{headers})
}
