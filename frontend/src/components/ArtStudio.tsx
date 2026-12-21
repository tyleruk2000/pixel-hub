import { choice, artworkUrl } from "../lib/artwork";
import { useEffect, useState } from "react";
import { ApiClient } from "../api/client";
import type { FieldSpec, FormValue, FormValues } from "../lib/schemaForm";
import { Field, Select } from "./ui";

const client = new ApiClient();
const path = "/api/studio/media";
interface Item { id: string; name: string; frames: number }
type Props = {
  values: FormValues;
  onChange: (name: string, value: FormValue) => void;
  disabled: boolean;
};

export function ArtPreview({url, title, animated=false}: {url:string; title:string; animated?:boolean}) {
  const [playing, play] = useState(false);
  const gif = url + (animated ? "" : "&moving=true");
  return (
    <div className="min-w-0 overflow-hidden rounded-sm border border-hairline bg-panel-950">
      <img className="w-full bg-black object-contain [image-rendering:pixelated]" alt={title}
        width="160" height="90" src={playing ? gif : url} />
      <div className="flex items-center justify-between gap-2 px-3 text-xs font-medium text-amber">
        {animated ? <span className="text-ink-dim">16∶9 preview</span> :
          <button className="min-h-10" type="button" aria-pressed={playing} onClick={() => {play(!playing);}}>{playing ? "Still image" : "Play sample"}</button>}
        <a className="py-3 hover:underline" href={gif} download={title+".gif"}>Save GIF ↓</a>
      </div>
    </div>
  );
}

export function Friends({values,onChange,disabled,spec,app}: Props & {spec: FieldSpec; app:string}) {
  const value=choice(values[spec.name]);
  const url="/api/studio/"+app+"/";
  return <div className="grid items-start gap-4 sm:grid-cols-2">
    <ArtPreview url={url+value+"?sample=1"} title={value+" sample"}/>
    <div role="group" aria-label={spec.label} className="grid grid-cols-3 gap-1.5">
      {spec.options.map(option => <button type="button" key={option.key} disabled={disabled}
        aria-pressed={values[spec.name]===option.key} onClick={()=>{onChange(spec.name,option.key);}}
        className="overflow-hidden rounded-sm border border-hairline bg-panel-950 text-xs text-ink-dim aria-pressed:border-amber aria-pressed:text-amber hover:border-amber">
        <img src={url+choice(option.key)} width="160" height="80" className="w-full [image-rendering:pixelated]" alt="" />
        <span className="block py-1">{option.label}</span>
      </button>)}
    </div>
  </div>;
}

async function encode(file:File) {
  if(file.type==="image/gif"){
    if(file.size>720000) throw new Error("Choose a GIF smaller than 720 KB.");
    return new Promise<string>((resolve,reject)=>{
      const reader=new FileReader();
      reader.onerror=()=>{reject(new Error("Could not read this GIF."));};
      reader.onload=()=>{resolve((typeof reader.result==="string"?reader.result:"").split(",")[1] ?? "");};
      reader.readAsDataURL(file);
    });
  }
  if(!["image/jpeg","image/png"].includes(file.type) || file.size>16000000) throw new Error("Choose a PNG or JPEG up to 16 MB.");
  const bitmap=await createImageBitmap(file);
  const scale=Math.min(1,512/Math.max(bitmap.width,bitmap.height));
  const canvas=document.createElement("canvas");
  canvas.width=Math.max(1,Math.round(bitmap.width*scale));
  canvas.height=Math.max(1,Math.round(bitmap.height*scale));
  const ctx=canvas.getContext("2d");
  if(!ctx) throw new Error("Unable to prepare this picture.");
  ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
  let payload=canvas.toDataURL("image/png").split(",")[1]??"";
  if(payload.length>960000){
    canvas.width=Math.max(1,Math.floor(canvas.width*0.75));
    canvas.height=Math.max(1,Math.floor(canvas.height*0.75));
    ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
    payload=canvas.toDataURL("image/png").split(",")[1]??"";
  }
  bitmap.close();
  return payload;
}

export function Studio({values,onChange,disabled}: Props) {
  const [items,setItems]=useState<Item[]>([]);
  const [error,report]=useState("");
  const [busy,setBusy]=useState(true);
  const id=choice(values.asset);
  const item=items.find(v=>v.id===id);
  useEffect(()=>{
    let active=true;
    void client.request<Item[]>("GET",path).then(result=>{if(active) setItems(result);})
      .catch((e:unknown)=>{if(active)report(String(e));}).finally(()=>{if(active)setBusy(false);});
    return ()=>{active=false;};
  },[]);
  async function add(file:File) {
    report(""); setBusy(true);
    try {
      const image=await encode(file);
      const saved=await client.request<Item>("POST",path,{image,name:file.name.slice(0,64)});
      setItems([...items,saved]); onChange("asset",saved.id);
    } catch(e) {report(String(e));} finally {setBusy(false);}
  }
  async function remove() {
    if(!item || !window.confirm("Delete "+item.name+" from the hub? All displays using this picture will lose it immediately.")) return;
    setBusy(true);
    try {
      await client.request("DELETE",path+"/"+id);
      setItems(items.filter(v=>v.id!==id)); onChange("asset","");
    } catch(e) {report(String(e));} finally {setBusy(false);}
  }
  return <section className="grid items-start gap-4 sm:grid-cols-2">
    {id && !item ? <p className="text-ink-dim">{busy?"Loading library…":"Picture unavailable. Select another."}</p> :
      <ArtPreview animated title={item?.name??"Arcade crystal"} url={artworkUrl(path+"/"+(id||"crystal"),values,["fit","pixels","style","colours","speed"])}/>}
    <div className="grid min-w-0 gap-3">
      <Field label="Art library" htmlFor="art-library"><Select id="art-library" value={id} disabled={disabled||busy} onChange={e=>{onChange("asset",e.target.value);}}>
        <option value="">Arcade crystal · built in</option>
        {items.map(v=><option value={v.id} key={v.id}>{v.name} · {v.frames===1?"still":String(v.frames)+" frames"}</option>)}
      </Select></Field>
      <label className="grid gap-2 text-sm font-medium text-amber">Add photo or GIF
        <input type="file" accept="image/gif,image/jpeg,image/png" className="w-full min-w-0 text-xs file:mr-2 file:rounded-sm file:bg-panel-700 file:p-2 file:text-ink" disabled={busy||disabled}
          onChange={e=>{const file=e.target.files?.[0];e.target.value=""; if(file)void add(file);}}/>
      </label>
      <p className="text-xs leading-relaxed text-ink-dim">Uploads go straight to this hub’s library. Save to apply to your display. GIFs up to 720 KB and 160 frames. E-paper holds one frame.</p>
      {item&&<button type="button" className="justify-self-start text-xs text-red" disabled={busy||disabled} onClick={()=>{void remove();}}>Delete from library</button>}
      {error&&<p role="alert" className="text-sm text-red">{error}</p>}
    </div>
  </section>;
}
