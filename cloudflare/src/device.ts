import controls from "./controls.ts"

export type Dps = Record<string, boolean | string | number>
export interface Command { component?:string; capability:string; command:string; arguments?:unknown[] }
type State = { component:string; capability:string; attribute:string; value:unknown; unit?:string }
const quality: Record<string,string> = {
  great:"good", good:"good", mild:"moderate", medium:"unhealthy", severe:"veryUnhealthy"
}

export function states(dp:Dps, online:boolean, ns:string) {
  const result:State[] = []
  function add(capability:string, attribute:string, value:unknown, unit?:string) {
    result.push({component:"main", capability, attribute, value, ...(unit && {unit})})
  }
  add("st.healthCheck","healthStatus",online ? "online":"offline")
  add("st.switch","switch",dp.switch ? "on":"off")
  for (const [name, control] of Object.entries(controls)) {
    const raw = control.code === "sleep" && !dp.switch ? false : dp[control.code]
    const item = Object.entries(control.values).find(([,v])=>v===raw)
    if (item) add(ns+"."+name, control.attr, item[0])
  }
  const fault = dp.fault
  const tank = typeof fault !== "number" || fault<0 ? "unknown" :
    fault & 2 ? "check" : fault & 1 ? "low" : fault===0 ? "enough":"unknown"
  add(ns+".zerowellTank","tank",tank)
  if (typeof dp.humidity_current === "number")
    add("st.relativeHumidityMeasurement","humidity",Math.max(0,Math.min(100,Math.round(dp.humidity_current/10))),"%")
  if (typeof dp.temp_current === "number") add("st.temperatureMeasurement","temperature",dp.temp_current/10,"C")
  if (typeof dp.tvoc === "number") add("st.tvocMeasurement","tvocLevel",Math.max(0,dp.tvoc)/1000,"ppm")
  if (dp.tvoc_quality_value) add("st.airQualityHealthConcern","airQualityHealthConcern",
    quality[String(dp.tvoc_quality_value)] ?? "unknown")
  const life=Number(dp.filter_life)
  add("st.filterStatus","filterStatus",life>0 && life<=10 ? "replace":"normal")
  return result
}

export function translate(dp:Dps, commands:Command[], ns:string) {
  const patch:Dps={}
  for (const c of commands) {
    if ((c.component ?? "main") !== "main") throw Error("component")
    const cap=c.capability.replace(/^st\./,"")
    if ((cap==="refresh" && c.command==="refresh") || (cap==="healthCheck" && c.command==="ping")) continue
    if (cap==="switch" && ["on","off"].includes(c.command)) {
      patch.switch=c.command==="on"
      continue
    }
    const ctrl=Object.entries(controls).find(([name])=>ns+"."+name===cap)?.[1]
    const val=c.arguments?.[0]
    if (!ctrl || c.command!==ctrl.cmd || !Array.isArray(c.arguments) || c.arguments.length!==1 ||
        typeof val!=="string" || !Object.hasOwn(ctrl.values,val)) throw Error("command")
    const raw=(ctrl.values as Dps)[val]
    if (ctrl.code==="level" || (ctrl.code==="sleep" && raw===true)) {
      if (!(patch.switch ?? dp.switch)) patch.switch=true
      if (ctrl.code==="level" && (patch.sleep ?? dp.sleep)) patch.sleep=false
    }
    patch[ctrl.code]=raw
  }
  return patch
}
