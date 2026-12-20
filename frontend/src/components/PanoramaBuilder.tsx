/** Arrange independent RGB displays for one Living city scene, with no writes before review. */
import { useEffect, useRef, useState } from "react";
import type { Panorama } from "../api/endpoints";
import type { Assignment, DisplayTarget } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useDisplayStream } from "../hooks/useDisplayStream";
import { useLinkHandler } from "../hooks/useLocation";
import { useScreens } from "../hooks/useScreens";
import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { assignmentLabel, sameAssignment } from "../lib/devices";
import { decodeFrame, IDENTITY_LUT } from "../lib/frame";
import { Button, Field, Loading, Notice, Panel, Select, Toggle } from "./ui";

type CityPanel = DisplayTarget & { readonly assignment: Assignment };
type Options = Omit<Panorama, "panels">;
const scenes = { skyline: "Skyline", harbour: "Harbour", summit: "Summit", london: "London", tokyo: "Tokyo" } satisfies Record<Options["scene"], string>;
const switches = { clock: "Clock", weather: "Weather", aircraft: "Aircraft" };

function eligible(target: DisplayTarget): target is CityPanel {
  return target.kind !== "main" && target.assignment.kind !== "schedule"
    && target.capabilities.colour === "rgb" && target.effective.render_profile !== "eink"
    && target.status !== "revoked" && target.status !== "pending"
    && !!target.available_apps?.includes("living_city");
}

function size(target: DisplayTarget) {
  const { logical_width, logical_height, render_profile } = target.effective;
  return `${logical_width}×${logical_height} · ${render_profile}`;
}

/** An illustration of the join lines, independent of the clock, location and providers. */
function SceneSketch({ scene, count }: { readonly scene: Options["scene"]; readonly count: number }) {
  const height = [8, 5, 13, 7, 11, 16, 9, 12, 5, 8, 11, 6, 8, 11, 7, 15, 11, 5, 12, 9];
  return (
    <svg viewBox="0 0 160 40" className="w-full" role="img" aria-label={`${scenes[scene]} illustration across ${count} displays`} shapeRendering="crispEdges">
      <rect width="160" height="40" fill="#172643" />
      <path d="M0 10H160V30H0Z" fill="#534263" />
      <path d="M0 17H160V30H0Z" fill="#b46067" />
      <path d="M0 22H160V30H0Z" fill="#f29365" />
      <circle cx="110" cy="17" r="7" fill="#ffda83" />
      <path d="M4 7h13V6h4v1h7v1H4zm51 4h9v-1h5v1h7v1H55zm71-7h9v-1h6v1h7v1h-22z" fill="#ac7887" />
      <path d="M0 21 12 16 27 21 43 11 60 23 82 16 95 22 127 12 141 18 160 14V32H0Z" fill="#463758" />
      {scene === "summit" ? <>
        <path d="M0 22 19 12 29 18 48 4 69 25 87 14 106 26 135 10 160 26V31H0Z" fill="#1f2844" />
        <path d="M34 15 48 4 59 15 49 10 46 13 45 10ZM123 17 135 10 146 17 136 14 133 16 132 14Z" fill="#ffcb9c" />
        <path d="M0 22 38 26 45 21 75 29 113 28 147 20 160 23V32H0Z" fill="#101b32" />
      </> : height.map((h, i) => {
        const y = 30 - (scene === "harbour" || scene === "london" ? Math.ceil(h / 2) : h);
        return <g key={i} transform={`translate(${i * 8} ${y})`}>
          <rect width="8" height={30 - y} fill={i % 2 ? "#141d33" : "#0c152b"} />
          <path d="M1 2h2v1H1zm4 0h2v1H5zM1 5h2v1H1z" fill="#fcb265" />
          {y < 21 && <path d="M5 8h2v1H5zM1 8h2v1H1z" fill="#fcb265" />}
        </g>;
      })}
      {scene === "london" && <>
        <circle cx="99" cy="18" r="10" fill="none" stroke="#ffcb9c" />
        <path d="M89 18h20M99 8v20M92 11l14 14m0-14L92 25M94 30l5-12 5 12" stroke="#e7a176" fill="none" />
        <path d="M19 30V18h22v-7l4-9 4 9v19" fill="#161b32" />
        <path d="M19 19h30M21 22h18m-18 3h18M41 11h8" stroke="#f5ae67" />
        <circle cx="45" cy="15" r="3" fill="#ffdfa9" />
        <path d="M45 13v2h2" stroke="#161b32" fill="none" />
        <path d="M0 29h160" stroke="#387476" />
        <path d="M63 24h10v5H63z" fill="#f43849" />
        <path d="M64 25h8m-8 2h8" stroke="#ffdfa9" />
      </>}
      {scene === "tokyo" && <>
        <path d="M39 29l8-16 2-11 2 11 8 16-10-6z" fill="#fc5638" />
        <path d="M46 11h6m-8 6h10M41 23h16" stroke="#ffdfa9" />
        <path d="M14 17v8m17-8v5m36-8v9m42-6v9m26-12v11" stroke="#ff388b" strokeWidth="3" />
        <path d="M3 23h6m12-6h6m45 4h8m38-6h7m16 8h9M0 28h160" stroke="#3ce7fc" />
        <path d="M65 25h22l4 2H65z" fill="#ffdfa9" />
      </>}
      <rect y="30" width="160" height="10" fill="#122039" />
      <path d="M0 31h160M4 35h12m5-2h14m11 4h9m21-4h16m34 4h9m3-3h19" stroke="#37547a" />
      <path d="M102 32h18m-12 2h6m-11 2h9m-3 2h7" stroke="#f29566" />
      {scene === "harbour" && <path d="M61 32h21l-3 2H64zm10-17v15H62zm2 5 6 10h-6z" fill="#ffdfa9" />}
      {Array.from({ length: count - 1 }, (_, i) => <rect key={i} x={160 * (i + 1) / count - .5} width="1" height="40" fill="#060708" />)}
    </svg>
  );
}

function LivePanel({ target }: { readonly target: CityPanel }) {
  // Fit raw frames edge to edge. Per-device emulator bezels would interrupt the join.
  const { frame, link, hello } = useDisplayStream({ target: target.id, monitor: true });
  const canvas = useRef<HTMLCanvasElement>(null);
  const image = useRef<ImageData | null>(null);
  const width = frame?.columns ?? target.effective.logical_width;
  const height = frame?.rows ?? target.effective.logical_height;
  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!frame || !context) return;
    if (image.current?.width !== width || image.current.height !== height) {
      image.current = context.createImageData(width, height);
    }
    decodeFrame(frame.rgb, IDENTITY_LUT, image.current.data);
    context.putImageData(image.current, 0, 0);
  }, [frame, width, height]);
  return (
    <div className="relative min-w-0">
      <canvas ref={canvas} role="img" width={width} height={height}
        aria-label={`${target.name}: ${hello?.app ?? "display"}, ${width} by ${height} pixels`}
        className="block w-full" style={{ imageRendering: "pixelated", filter: link === "lost" ? "brightness(.35)" : undefined }} />
      {link !== "live" && <span role="status" className="absolute inset-0 grid place-items-center text-xs text-ink">
        {link === "lost" ? "Signal lost" : "Connecting"}
      </span>}
    </div>
  );
}

export default function PanoramaBuilder({ appName, playlistName, onClose }: {
  readonly appName: (id: string) => string;
  readonly playlistName: (id: string) => string;
  readonly onClose: () => void;
}) {
  const { api } = useApi();
  const { targets } = useScreens();
  const link = useLinkHandler();
  const [panels, setPanels] = useState<CityPanel[]>([]);
  const [options, setOptions] = useState<Options>({ scene: "skyline", clock: true, weather: true, aircraft: false });
  const [step, setStep] = useState<"edit" | "review" | "saved">("edit");
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const top = useRef<HTMLDivElement>(null);
  useUnsavedChanges(step !== "saved" && panels.length > 0);
  useEffect(() => {
    top.current?.scrollIntoView({ block: "start" });
    top.current?.focus({ preventScroll: true });
  }, [step]);

  const candidates = (targets.resource.data ?? []).filter(eligible);
  const first = panels[0];
  const remaining = candidates.filter((target) => !panels.some((item) => item.id === target.id));
  const changed = panels.some((panel) => {
    const current = candidates.find((item) => item.id === panel.id);
    return !current || size(current) !== size(panel) || current.name !== panel.name || !sameAssignment(current.assignment, panel.assignment);
  });
  const ready = !changed && panels.length >= 2 && !targets.resource.error;
  const move = (index: number, delta: -1 | 1) => {
    const next = [...panels];
    const [item] = next.splice(index, 1);
    if (item) next.splice(index + delta, 0, item);
    setPanels(next);
  };
  const apply = async () => {
    setBusy(true);
    setError("");
    try {
      await api.applyPanorama({ ...options, panels: panels.map(({ id, assignment }) => ({ id, expected_assignment: assignment })) });
      setStep("saved");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save the panorama.");
    } finally {
      targets.reload();
      setBusy(false);
    }
  };
  const providers = [options.weather && "Open-Meteo", options.aircraft && "adsb.lol"].filter(Boolean);
  const count = Math.max(2, panels.length);
  return (
    <div ref={top} tabIndex={-1} className="mb-5 scroll-mt-16 outline-none">
      <Panel id="panorama" title="Living city panorama" aside={<Button size="sm" variant="ghost" disabled={busy} onClick={onClose}>Close</Button>}>
        {step === "saved" && <Notice tone="ok" className="mb-3">Panorama saved on {panels.length} displays. Adjust an individual panel in its Living city settings.</Notice>}
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
          <div className="grid min-w-0 gap-3">
            <div className="flex flex-wrap justify-between gap-1 text-xs text-ink-dim">
              <span>{live ? "Live preview" : "Layout illustration"} · Left to right</span>
              {first && panels.length > 1 && <span className="font-mono">{first.effective.logical_width * count}×{first.effective.logical_height}</span>}
            </div>
            {live && first ? (
              <div className="mx-auto grid w-full items-center bg-black" style={{
                gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))`,
                maxWidth: `calc(42vh * ${count * first.effective.logical_width / first.effective.logical_height})`,
              }}>
                {panels.map((target) => <LivePanel key={target.id} target={target} />)}
              </div>
            ) : <SceneSketch scene={options.scene} count={count} />}
            {step === "edit" && (
              <>
                <p className="text-sm text-ink-dim">Choose two to four RGB displays with the same size and render profile. Virtual displays work too.</p>
                {targets.resource.status === "loading" ? <Loading /> : (
                  <Field label="Add display" htmlFor="city-panel">
                    <Select id="city-panel" value="" disabled={panels.length >= 4 || !remaining.length} onChange={(event) => {
                      const selected = remaining.find((item) => item.id === event.target.value);
                      if (selected) setPanels([...panels, selected]);
                    }}>
                      <option value="">{panels.length === 4 ? "Four displays selected" : !remaining.length ? "No more RGB displays" : "Choose a display"}</option>
                      {remaining.map((item) => (
                        <option key={item.id} disabled={!!first && size(item) !== size(first)} value={item.id}>
                          {item.name} · {size(item)} · {item.id.slice(-6)}
                        </option>
                      ))}
                    </Select>
                  </Field>
                )}
                {panels.length < 2 && !remaining.some((item) => !first || size(item) === size(first)) && (
                  <p className="text-xs text-amber">Add another matching virtual display or pair one in Devices. Living city must be enabled.</p>
                )}
              </>
            )}
            <ol className="divide-y divide-hairline" aria-label="Panel order">
              {panels.map((panel, index) => (
                <li key={panel.id} className="flex items-center gap-2 py-2">
                  <span className="font-mono text-sm text-amber">{index + 1}</span>
                  <div className="min-w-0 flex-1">
                    <p className="break-words text-sm font-semibold text-ink">{panel.name}</p>
                    <p className="text-xs text-ink-faint">{size(panel)} · {panel.id.slice(-6)}</p>
                    {step !== "saved" && <p className="break-words text-xs text-ink-dim">{assignmentLabel(panel.assignment, appName, playlistName)}</p>}
                  </div>
                  {step === "edit" && <>
                    <Button size="sm" aria-label={`Move ${panel.name} left`} disabled={index === 0} onClick={() => { move(index, -1); }}>←</Button>
                    <Button size="sm" aria-label={`Move ${panel.name} right`} disabled={index === panels.length - 1} onClick={() => { move(index, 1); }}>→</Button>
                    <Button size="sm" variant="ghost" aria-label={`Remove ${panel.name}`} onClick={() => { setPanels(panels.filter((item) => item.id !== panel.id)); }}>×</Button>
                  </>}
                  {step === "saved" && <a className="text-sm text-amber hover:underline" href={`/apps/living_city?screen=${panel.id}`} aria-label={`Settings for ${panel.name}`} onClick={link}>Settings</a>}
                </li>
              ))}
            </ol>
          </div>
          <div className="grid min-w-0 gap-4">
            {step === "edit" ? (
              <>
                <Field label="Scene" htmlFor="city-scene">
                  <Select id="city-scene" value={options.scene} onChange={(event) => { setOptions({ ...options, scene: event.target.value as Options["scene"] }); }}>
                    {Object.entries(scenes).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                  </Select>
                </Field>
                <div className="flex flex-wrap gap-3">
                  {(["clock", "weather", "aircraft"] as const).map((key) => (
                    <div key={key} className="flex flex-wrap items-center gap-1.5 text-sm text-ink-dim">
                      {switches[key]}
                      <Toggle checked={options[key]} label={switches[key]} onChange={(on) => { setOptions({ ...options, [key]: on }); }} />
                    </div>
                  ))}
                </div>
                <p className="text-xs leading-relaxed text-ink-dim">
                  {options.clock && "The clock appears on the leftmost panel. "}
                  Seasons follow the hub’s local date and hemisphere. {options.weather && "Storm forecasts add rain and lightning."}
                </p>
              </>
            ) : (
              <div>
                <h3 className="mb-2 font-semibold text-ink">{step === "review" ? "Review changes" : "Living city"} · {scenes[options.scene]}</h3>
                <p className="text-sm text-ink-dim">{(["clock", "weather", "aircraft"] as const).map((key) => `${switches[key]} ${options[key] ? "on" : "off"}`).join(" · ")}</p>
              </div>
            )}
            <p className="text-xs leading-relaxed text-ink-dim">
              {providers.length ? `Live data sends your saved location to ${providers.join(" and ")}. Without a location, these live effects stay off.` : "This panorama does not send your location to data providers."}
            </p>
            {step === "review" && <Notice tone="warn">
              This replaces the current assignment, including any weekly rules, and Living city settings on the {panels.length} listed displays. Other displays and app settings stay unchanged.
            </Notice>}
            {step !== "saved" && targets.resource.error && <Notice tone="error">{targets.resource.error.message}</Notice>}
            {step !== "saved" && changed && (
              <Notice tone="warn">A selected display changed or is no longer available. Check the latest assignments before saving.
                <Button size="sm" className="mt-2" disabled={busy} onClick={() => {
                  setPanels([]);
                  setStep("edit");
                  setError("");
                }}>Choose displays again</Button>
              </Notice>
            )}
            {error && <Notice tone="error">{error}</Notice>}
            <div className="flex flex-wrap gap-2">
              {step === "edit" && <Button variant="primary" disabled={!ready} onClick={() => { setStep("review"); }}>Review changes</Button>}
              {step === "review" && <>
                <Button variant="primary" busy={busy} disabled={!ready} onClick={() => { void apply(); }}>Apply to {panels.length} displays</Button>
                <Button disabled={busy} onClick={() => { setStep("edit"); setError(""); }}>Back to editing</Button>
              </>}
              {step === "saved" && <Button aria-pressed={live} onClick={() => { setLive(!live); }}>{live ? "Hide" : "Show"} live preview</Button>}
            </div>
          </div>
        </div>
      </Panel>
    </div>
  );
}
