import {createElement as h} from "react";
import {renderToStaticMarkup as html} from "react-dom/server";
import {describe, expect, it, vi} from "vitest";
import type {AppInfo,DisplayTarget,DisplayCapabilities,TargetSettings} from "../api/types";
import {ApiClient} from "../api/client";
import {artworkUrl} from "../lib/artwork";
import {describeSchema,toFormValues} from "../lib/schemaForm";
import {InputControls, PreviewControls} from "./InputControls";
import {SchemaForm} from "./SchemaForm";
import FleetDoctor from "./FleetDoctor";
import FleetGroups from "./FleetGroups";
import FloorPlan from "./FloorPlan";
import {Gazette} from "./Gazette";
import {Wrapped} from "./Wrapped";
import type {Settings} from "./FleetModel";

const {resources,screens}=vi.hoisted(()=>({resources:new Map<string,unknown>(),screens:{id:"a",data:[] as DisplayTarget[]}}));
vi.mock("../hooks/useScreens",()=>({useScreens:()=>({id:screens.id,targets:{resource:{data:screens.data}},browsers:{resource:{data:[]}}})}));
vi.mock("../hooks/useApi",()=>({useApi:()=>({api:{}})}));
vi.mock("../hooks/useResource",()=>({useResource:(_:unknown,key:string)=>({resource:{data:resources.get(key)}})}));

const client=new ApiClient();
const plan={rooms:["Living room","Kitchen","Study","Office","Hall","Studio"],positions:{a:{x:77,y:22},b:{x:15,y:85}}};
const settings:Settings={plan,revision:1,presets:{Evening:{group:"Desk",assignment:null,brightness:40}}};
const screen=(status="online",kind="device",id="a")=>({
  id,name:"Console "+id,group:"Desk",kind,status,assignment:{kind:"main"},settings:{accept_input:true},
  effective:{brightness:50},available_apps:["pets"],capabilities:{touch:{gestures:["tap","swipe"]},buttons:["left","confirm"]},
  telemetry:{rssi_dbm:-90,battery_pct:10,charging:false,last_seen:"2026-01-01T12:34:00Z",next_check_in:null}
}) as unknown as DisplayTarget;

describe("Responsive screen controls",()=>{
  it.each(["online","offline","pending","revoked","sleeping"])("diagnoses %s with a real history",status=>{
    screens.data=[screen(status)];
    resources.set("fleet-history",{a:[{at:"2026-01-01T12:35:00Z",status:"offline",frames:60,rssi:null},{at:"2026-01-01T12:40:00Z",status,frames:80,rssi:-90}]});
    const panel=html(h(FleetDoctor,{client}));
    expect(panel).toContain("Performance history");
    expect(panel).toContain("Console a");
    expect(panel).toContain({online:"Connect power",offline:"Check power",pending:"pairing token",revoked:"Pair this display",sleeping:"Sleep is expected"}[status]);
  });
  it("separates virtual screens from hardware warnings",()=>{
    screens.data=[screen("online","virtual")];
    const virtual=html(h(FleetDoctor,{client}));
    expect(virtual).toContain("no network link");
    expect(virtual).not.toContain("Connect power");
    screens.data=[screen("online","main")];
    resources.set("doctor-panel",{state:"running",frames_shown:46,frames_dropped:2,restart_required:true});
    expect(html(h(FleetDoctor,{client}))).toContain("46 shown · 2 dropped");
  });
  it("shows saved positions and limits commands to compatible independent displays",()=>{
    screens.data=[screen(),screen("online","virtual","b"),screen("online","main","main")];
    const save=()=>Promise.resolve(true);
    const floor=html(h(FloorPlan,{settings,save}));
    expect(floor).toContain("Move Console a");
    expect(floor).toContain("Move Console b");
    expect(floor).not.toContain("Move Console main");
    expect(floor).toContain('value="2" selected="">Study');
    const apps=["pets","valley"].map(id=>({id,enabled:true,manifest:{name:id}} as AppInfo));
    const group=html(h(FleetGroups,{settings,save,apps,client,report:vi.fn(),playlists:[]}));
    expect(group).toContain("Whole house · 2");
    expect(group).toContain('value="app/pets"');
    expect(group).not.toContain('value="app/valley"');
    expect(group).toContain("Evening");
  });
  it("expands supported gestures and respects disabled input",()=>{
    const target=screen();
    const controls={settings:{...target.settings,input_bindings:{tap:"ignore" as const}},capabilities:target.capabilities,patch:vi.fn()};
    const panel=html(h(InputControls,controls));
    expect(panel).toContain("Restore input defaults");
    expect(panel).toContain("Swipe left");
    expect(panel).toContain("Confirm button");
    const hidden=html(h(InputControls,{...controls,capabilities:{touch:null,buttons:[]} as unknown as DisplayCapabilities}));
    expect(hidden).toBe("");
    expect(html(h(PreviewControls,{target,send:vi.fn(),result:"Applied"}))).toContain("Press left");
    const disabled={...target,settings:{accept_input:false} as TargetSettings};
    expect(html(h(PreviewControls,{target:disabled,send:vi.fn(),result:"Applied"}))).toContain("Input off");
  });
});

describe("Artwork controls",()=>{
  it.each([["pets","species","robot"],["aquarium","theme","kelp"],["living_city","scene","alien"],["pixel_studio","asset",""]])("draws %s choices", (appId,field,value)=>{
    const specs=describeSchema({type:"object",properties:{[field]:value?{type:"string",enum:[value,"other"]}:{type:"string"},clock:{type:"boolean"},speed:{type:"integer",minimum:5,maximum:100}}});
    const values=toFormValues(specs,{[field]:value,clock:true,speed:30});
    const form=html(h(SchemaForm,{appId,specs,values,errors:{},idPrefix:"draft",onChange:vi.fn()}));
    expect(form).toContain("Save GIF");
    expect(form).toContain(value||"Arcade crystal");
    expect(form).toContain("Range 5–100");
    expect(form).toContain('aria-checked="true"');
  });
  it("sends only requested draft controls to previews",()=>{
    expect(artworkUrl("/sample",{style:'"ice"',speed:"50",secret:"private",clock:true},["style","speed","clock"])).toBe("/sample?style=ice&speed=50");
  });
  it("keeps the private valley separate and prints actual recorded memories",()=>{
    resources.set("valley-a",{day:"2026-12-21",shared:false,residents:9,homes:4,births:1,gazette:["2026-12-21 Village grows","2026-12-20 Fishing season"],cast:[{name:"River",generation:2,partner:"Sky",memories:["Built a house"]}]});
    const book=html(h(Gazette,{target:"a"}));
    expect(book).toContain("Independent valley");
    expect(book).toContain("Built a house");
    expect(html(h(Gazette,{}))).not.toContain("Built a house");
  });
  it("distinguishes unknown readings from zero in a paused recap",()=>{
    resources.set("wrapped",{enabled:false,years:[{start:"2026-01-01",last:"2026-02-01",samples:4,limited:true,high:0,low:-2,aircraft:null,trains:1,apps:{clock:2,pets:3}}]});
    const page=html(h(Wrapped,{name:id=>id.toUpperCase()}));
    expect(page).toContain("0°C");
    expect(page).toContain("Limit reached");
    expect(page.indexOf("PETS")).toBeLessThan(page.indexOf("CLOCK"));
    expect(page).toContain("Resume recording");
  });
});
