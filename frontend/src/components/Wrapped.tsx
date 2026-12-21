import { useState } from "react";
import { ApiClient } from "../api/client";
import { useResource } from "../hooks/useResource";
import { Button, Panel, Select } from "./ui";

interface Year {
  start:string; last:string; samples:number; limited:boolean;
  apps:Record<string,number>;
  aircraft:number|null; trains:number|null; high:number|null; low:number|null;
}
interface WrappedData { enabled:boolean; years:Year[] }
const client=new ApiClient();
const path="/api/wrapped";
const temperature=(value:number|null)=>value===null?"--":String(value)+"°C";

export function Wrapped({name}:{name:(id:string)=>string}){
  const {resource,set}=useResource(()=>client.request<WrappedData>("GET",path),"wrapped",300000);
  const [selected,choose]=useState("");
  const [busy,save]=useState(false);
  const [message,report]=useState("");
  const data=resource.data;
  const year=data?.years.find(y=>y.start.startsWith(selected))??data?.years[0];
  async function update(enabled:boolean,erase=false){
    if(erase&&!window.confirm("Erase all Wrapped years for this hub and stop recording?"))return;
    save(true);
    report("");
    try{set(await client.request<WrappedData>("PUT",path,{enabled,erase}));}
    catch(e){report(String(e));}
    finally{save(false);}
  }
  const top=Object.entries(year?.apps??{}).sort((a,b)=>b[1]-a[1]).slice(0,5);
  return <Panel id="wrapped" title="PixelHub Wrapped" aside={year&&<Select aria-label="Recap year" value={year.start.slice(0,4)} onChange={event=>{choose(event.target.value);}}>
    {data?.years.map(y=><option key={y.start}>{y.start.slice(0,4)}</option>)}</Select>}>
    {year&&<div className="grid gap-3">
      <p className="label-engraved text-amber">{year.start.slice(0,10)} – {year.last.slice(0,10)} · {year.samples.toLocaleString()} {year.samples===1?"check":"checks"}</p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {([["Aircraft",year.aircraft],["Trains",year.trains],["Warmest",temperature(year.high)],["Coldest",temperature(year.low)]] as const).map(([key,value])=>
          <div key={key} className="rounded-sm border border-hairline bg-panel-950 p-3">
            <div className="text-xs text-ink-dim">{key}</div><div className="mt-1 font-mono text-lg text-ink">{value??"--"}</div>
          </div>)}
      </div>
      <p className="text-xs text-ink-dim">Most sampled apps across displays</p>
      <p className="text-xs text-ink-dim">Each check counts the app on each display. Four displays showing Clock add four to its total.</p>
      {top.map(([app,count])=><div key={app} className="grid grid-cols-[minmax(6rem,2fr)_3fr_auto] items-center gap-3 text-xs">
        <span className="truncate">{name(app)}</span>
        <span className="block h-1.5 bg-panel-700"><span className="block h-full bg-amber" style={{width:String(100*count/(top[0]?.[1]??1))+"%"}}/></span>
        <span className="font-mono">{count.toLocaleString()}</span></div>)}
      <p className="text-xs leading-relaxed text-ink-faint">Aircraft and train services count once per local day, up to 600 combined. {year.limited?"Limit reached on at least one day. ":""}Only recent live readings from shared apps count. Unknown values show --.</p>
    </div>}
    <p className="my-3 text-sm leading-relaxed text-ink-dim">Record the main and independent displays every five minutes, plus sightings and weather from running apps. Keep five years on this hub. No extra feed requests.</p>
    <div className="flex flex-wrap gap-2">
      <Button busy={busy} disabled={!data} onClick={()=>{void update(!data?.enabled);}}>{data?.enabled?"Pause recording":year?"Resume recording":"Start my recap"}</Button>
      {year&&<Button variant="ghost" disabled={busy} onClick={()=>{void update(false,true);}}>Erase history</Button>}
    </div>
    {(message||resource.error)&&<p className="text-xs text-red">{message||resource.error?.message}</p>}
  </Panel>;
}
