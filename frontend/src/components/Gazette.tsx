import {ApiClient} from "../api/client";
import {useResource} from "../hooks/useResource";
import {Panel} from "./ui";

interface Neighbour {
  name:string; job:string; age:number; trait:string; home:string; ambition:string;
  generation:number; partner:string|null; memories:string[];
}
interface RecordBook {
  day?:string; founded?:string; shared:boolean; residents:number; homes:number;
  births:number; gazette:string[]; cast:Neighbour[];
}
const client=new ApiClient();

export function Gazette({target="main"}:{target?:string}){
  const {resource}=useResource(()=>client.request<RecordBook>("GET","/api/studio/valley/"+target),"valley-"+target,60000);
  const book=resource.data;
  return <Panel id="valley-gazette" title="The Valley Gazette" className="mb-4" aside={<span className="label-engraved text-amber">SIM</span>}>
    {book?.day?<div className="grid gap-5 md:grid-cols-2">
      <div>
        <p className="label-engraved text-amber">{book.shared?"Shared valley":"Independent valley"} · {book.day}</p>
        <h3 className="mt-3 text-xl font-semibold leading-tight text-ink">{book.gazette[0]?.slice(11)}</h3>
        <p className="my-3 text-sm text-ink-dim">Founded {book.founded} · {book.residents} residents · {book.homes} homes · {book.births} births</p>
        {book.gazette.length>1&&<details><summary className="cursor-pointer text-sm text-amber">Recent stories</summary>
          {book.gazette.slice(1).map((line,i)=><p key={String(i)+line} className="mt-2 border-t border-hairline pt-2 text-sm text-ink-dim"><span className="mr-2 font-mono text-xs">{line.slice(0,10)}</span>{line.slice(11)}</p>)}
        </details>}
      </div>
      <div><h3 className="label-engraved mb-2 text-ink-dim">Meet the neighbours</h3>
        {book.cast.map(p=><details key={p.name} className="border-t border-hairline py-2 text-sm text-ink-dim">
          <summary className="cursor-pointer text-ink"><strong>{p.name}</strong> · {p.job} · {p.home}</summary>
          <p className="mt-2">Age {p.age} · Generation {p.generation} · {p.trait}{p.partner?" · Partner "+p.partner:""}</p>
          <p className="text-amber">Wants to {p.ambition}</p>
          {p.memories.map((line,i)=><p className="mt-1 text-xs" key={String(i)+line}>{line}</p>)}
        </details>)}
      </div>
    </div>:<p className="text-sm text-ink-dim">{resource.error?.message??"The first edition appears when Tidevale runs. Four real days make a resident year. No feeding or daily check-in needed."}</p>}
  </Panel>;
}
