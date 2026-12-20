import { useState, type PointerEvent } from "react";
import { useLinkHandler } from "../hooks/useLocation";
import { useScreens } from "../hooks/useScreens";
import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { DeviceLamp } from "./devices";
import type { Editor, Plan, Point } from "./FleetModel";
import { Button, Field, Notice, Select, TextInput } from "./ui";

const clamp = (n: number) => Math.max(0, Math.min(100, Math.round(n)));
const roomIndex = (p: Point) => (p.y < 50 ? 0 : 3) + (p.x < 34 ? 0 : p.x < 67 ? 1 : 2);

function Blueprint() {
  return <svg viewBox="0 0 600 360" preserveAspectRatio="none" className="absolute inset-0 size-full" aria-hidden="true">
    <defs>
      <pattern id="floor-grid" patternUnits="userSpaceOnUse" width="12" height="12">
        <path d="M0 12V0H12" fill="none" stroke="#27454f" strokeWidth="1" />
      </pattern>
    </defs>
    <rect width="600" height="360" fill="url(#floor-grid)" />
    <g stroke="#bad2ce" strokeWidth="4" fill="none">
      <path d="M274 358H2V2H598V358H326M202 2V122M202 161V199M202 238V358M402 2V122M402 161V199M402 238V358M2 180H287M332 180H598" />
      <path stroke="#5097a0" d="M36 2h72M237 2h89M490 2h57M2 78v44M598 251v70M32 358h105M474 358h72" />
    </g>
    <g stroke="#60858a" fill="none" strokeWidth="1.6">
      <path d="M274 358v-52a52 52 0 0152 52M202 122h39a39 39 0 01-39 39M402 122h-39a39 39 0 0039 39M202 238h39a39 39 0 00-39-39M402 238h-39a39 39 0 0139-39M287 180v-45a45 45 0 0145 45" />
      <path d="M36 8h72M237 8h89M490 8h57M8 78v44M592 251v70M32 352h105M474 352h72" />
    </g>
  </svg>;
}

export default function FloorPlan({ settings, save }: Pick<Editor, "settings" | "save">) {
  const { targets, browsers, id } = useScreens();
  const screens = [...(targets.resource.data ?? []), ...(browsers.resource.data ?? [])];
  const link = useLinkHandler();
  const [chosen, setChosen] = useState(id);
  const [draft, setDraft] = useState<Plan | null>(null);
  const [message, setMessage] = useState("");
  useUnsavedChanges(!!draft);
  const plan = draft ?? settings.plan;
  const selected = screens.find((s) => s.id === chosen) ?? screens[0];
  if (!selected) return null;
  const point = plan.positions[selected.id];
  const update = (next: Plan) => { setDraft(next); setMessage(""); };
  const place = (key: string, x: number, y: number) => {
    update({ ...plan, positions: { ...plan.positions, [key]: { x: clamp(x), y: clamp(y) } } });
  };
  const locate = (e: PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    place(selected.id, (e.clientX - rect.left) * 100 / rect.width, (e.clientY - rect.top) * 100 / rect.height);
  };
  const remove = () => {
    const positions = Object.fromEntries(Object.entries(plan.positions).filter(([key]) => key !== selected.id));
    update({ ...plan, positions });
  };
  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
      <div className="min-w-0">
        <div className="mb-3 flex justify-between gap-3 text-sm text-ink-dim">
          <span>Select a display, then tap the plan or drag its marker.</span>
          <span className="shrink-0 font-mono text-amber">{Object.keys(plan.positions).length}/{screens.length} placed</span>
        </div>
        <div role="group" aria-label="Home layout" className="relative h-60 w-full touch-none sm:aspect-[5/3] sm:h-auto overflow-hidden bg-[#10242b] select-none"
          onPointerDown={(e) => {
            if (!e.isPrimary || e.button !== 0) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            locate(e);
          }}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId)) locate(e);
          }}>
          <Blueprint />
          {plan.rooms.map((room, index) => <span key={index} className="pointer-events-none absolute w-[29%] truncate text-center font-mono text-[10px] text-[#b9d9d5] sm:text-xs"
            style={{ left: `${2.2 + (index % 3) * 33.3}%`, top: index < 3 ? "6%" : "55%" }}>{room}</span>)}
          {screens.map((screen,index) => {
            const pos = plan.positions[screen.id];
            if (!pos) return null;
            const active = selected.id === screen.id;
            return <button type="button" key={screen.id} aria-label={`Move ${screen.name}`} aria-pressed={active}
              className={`absolute grid size-9 cursor-grab touch-none place-items-center rounded-full border-2 font-mono text-xs font-semibold shadow-md active:cursor-grabbing ${active ? "z-10 border-amber bg-amber text-panel-950" : "border-ink bg-panel-900 text-ink"}`}
              style={{ left: `clamp(0px, calc(${pos.x}% - 18px), 100% - 36px)`, top: `clamp(0px, calc(${pos.y}% - 18px), 100% - 36px)` }}
              title={screen.name} onClick={() => { setChosen(screen.id); }}
              onPointerDown={(e) => {
                e.stopPropagation();
                if (!e.isPrimary || e.button !== 0) return;
                setChosen(screen.id);
                e.currentTarget.parentElement?.setPointerCapture(e.pointerId);
              }}
              onKeyDown={(e) => {
                if (!e.key.startsWith("Arrow")) return;
                e.preventDefault();
                setChosen(screen.id);
                place(screen.id, pos.x + (e.key === "ArrowLeft" ? -2 : e.key === "ArrowRight" ? 2 : 0),
                  pos.y + (e.key === "ArrowUp" ? -2 : e.key === "ArrowDown" ? 2 : 0));
              }}>{index + 1}</button>;
          })}
        </div>
        <details className="mt-3">
          <summary className="cursor-pointer text-sm text-amber">Edit room names</summary>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
            {plan.rooms.map((room,i) => <TextInput key={i} aria-label={`Room ${i + 1} name`} value={room} maxLength={40}
              onChange={(e) => { update({ ...plan, rooms: plan.rooms.map((name,j) => j === i ? e.target.value : name) }); }} />)}
          </div>
          <p className="mt-2 text-xs text-ink-dim">Labels only. Moving a display keeps its group and settings.</p>
        </details>
      </div>
      <div className="flex min-w-0 flex-col gap-3">
        <Field label="Place display" htmlFor="plan-screen">
          <Select id="plan-screen" value={selected.id} onChange={(e) => { setChosen(e.target.value); }}>
            {screens.map((s,i) => <option key={s.id} value={s.id}>{i+1} · {s.name} · {plan.positions[s.id] ? "Placed" : "Unplaced"}</option>)}
          </Select>
        </Field>
        <Field label="Room" htmlFor="plan-room" hint="Choose a room to place a marker. Use arrow keys on a marker for small moves.">
          <Select id="plan-room" value={point ? roomIndex(point) : ""} onChange={(e) => {
            if (!e.target.value) { remove(); return; }
            const i = Number(e.target.value);
            place(selected.id, 17 + (i%3)*33, i < 3 ? 29 : 79);
          }}>
            <option value="">Unplaced</option>
            {plan.rooms.map((room,i) => <option key={i} value={i}>{room}</option>)}
          </Select>
        </Field>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <a href={selected.kind === "browser" ? `/?screen=${selected.id}` : `/devices/${selected.id}`} onClick={link} className="break-all text-amber hover:underline">{selected.name} →</a>
          {selected.kind === "device" && <DeviceLamp status={selected.status} />}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" disabled={!draft || plan.rooms.some((room) => !room.trim())} onClick={() => {
            void save({ ...settings, plan }).then((ok) => { if (ok) { setDraft(null); setMessage("Floor plan saved."); } });
          }}>Save floor plan</Button>
          <Button disabled={!draft} onClick={() => { setDraft(null); }}>Discard</Button>
        </div>
        {message && <Notice tone="ok">{message}</Notice>}
        {browsers.resource.error && <Notice tone="error">{browsers.resource.error.message}</Notice>}
      </div>
    </div>
  );
}
