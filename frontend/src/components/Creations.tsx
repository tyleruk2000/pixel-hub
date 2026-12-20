import { useRef, useState } from "react";
import type { DisplayTarget } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useScreens } from "../hooks/useScreens";
import { describeDays } from "../lib/automation/timeline";
import { scenes } from "../lib/city";
import { ArtPreview } from "./ArtStudio";
import { addPresets, readCreation, samples, sceneCreation, scheduleCreation, themeCreation, themes, type Creation } from "./CreationsModel";
import { Button, Field, Notice, Select } from "./ui";

function download(item: Creation) {
  const file = new Blob([JSON.stringify(item)], { type: "application/json" });
  const anchor = document.createElement("a");
  anchor.href = URL.createObjectURL(file);
  anchor.download = `pixelhub-${item.kind}.json`;
  anchor.click();
  URL.revokeObjectURL(anchor.href);
}

function title(item: Creation) {
  if (item.kind === "theme") return themes[item.theme][0];
  if (item.kind === "scene") return scenes[item.style.scene];
  return "Weekly schedule";
}

function Preview({ item, small = false }: { readonly item: Creation; readonly small?: boolean }) {
  if (item.kind === "scene") {
    const { scene, lighting, atmosphere, layer, clock } = item.style;
    const url = `/api/studio/worlds/${scene}?${new URLSearchParams({ lighting, atmosphere, layer }).toString()}`;
    if (small) return <img alt="" width={160} height={90} src={url} className="w-full [image-rendering:pixelated]" />;
    return <div className="grid gap-2">
      <ArtPreview url={url} title={scenes[scene]} />
      <p className="text-xs text-ink-dim">Lighting · {lighting} · Weather · {atmosphere} · Layer · {layer} · Clock {clock ? "on" : "off"}</p>
    </div>;
  }
  if (item.kind === "theme") {
    const colour = themes[item.theme][1];
    return <div className="flex aspect-video w-full flex-col items-center justify-center gap-2 bg-black font-mono" style={{ color: colour }}>
      <span className="text-3xl font-bold tracking-tight">12:45</span>
      <span className="flex gap-1" aria-hidden>{[0.25, 0.45, 0.65, 0.85, 1].map(opacity => <span key={opacity} className="h-2 w-5 bg-current" style={{ opacity }} />)}</span>
    </div>;
  }
  if (small) return <span className="flex aspect-video w-full flex-col justify-center gap-3 bg-panel-900 px-4 font-mono text-xs">
    {item.slots.map(row => <span key={row.start} className="flex gap-3 text-ink-dim"><span className="text-amber">{row.start}</span>{describeDays(row.days)}</span>)}
  </span>;
  return <ol className="grid max-h-80 gap-3 overflow-auto pr-2">
    {item.slots.map((row, i) => (
      <li key={i} className="border-l-2 border-amber pl-3 text-sm">
        <strong className="text-ink">{describeDays(row.days)} · {row.start}–{row.end}</strong>
        <p className="break-words text-ink-dim">{row.items.map(({ app, duration_s }) => duration_s ? `${app} (${duration_s}s)` : app).join(" → ")}</p>
        <p className="text-xs text-ink-dim">
          {row.start_date && `From ${row.start_date} `}{row.end_date && `through ${row.end_date} `}
          {row.sun && `${row.sun} only `}{!row.enabled && "Disabled"}
        </p>
      </li>
    ))}
  </ol>;
}

function effect(item: Creation, target: DisplayTarget) {
  if (item.kind === "schedule") return "Add these rules to Shared presets in Automation. Any rotations become new playlists. Current playback and active schedules stay unchanged.";
  const shared = target.kind === "main";
  if (item.kind === "theme") return shared
    ? "Update the main theme and colour displays that follow it."
    : `Change the colour theme only on ${target.name}.`;
  return (shared ? "Update the shared Living city settings, including screens that follow them." : `Save Living city settings only for ${target.name}.`) +
    " Existing panel positions and data connections stay unchanged. This does not switch apps.";
}

export function Creations() {
  const { api } = useApi();
  const { targets, selected, updated } = useScreens();
  const file = useRef<HTMLInputElement>(null);
  const [targetId, setTargetId] = useState(selected?.kind === "browser" ? "main" : selected?.id ?? "main");
  const target = targets.resource.data?.find(screen => screen.id === targetId);
  const [kind, setKind] = useState<Creation["kind"]>("scene");
  const [item, setItem] = useState<Creation | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (task: () => Promise<void>) => {
    setError(""); setMessage(""); setBusy(true);
    try { await task(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to open this creation."); }
    finally { setBusy(false); }
  };
  const review = async (creation: Creation) => {
    if (creation.kind === "schedule") {
      const builtins = new Set((await api.apps()).filter(app => app.source === "builtin").map(app => app.id));
      if (creation.slots.some(row => row.items.some(entry => !builtins.has(entry.app)))) {
        throw new Error("Schedules can only use built-in apps available on this hub.");
      }
    }
    setItem(creation);
  };
  const fromHub = async () => {
    const screen = await api.target(targetId);
    if (kind === "scene") {
      const saved = screen.kind === "main" ? await api.app("living_city") : await api.targetAppConfig(screen.id, "living_city");
      await review(sceneCreation(saved.config));
    } else if (kind === "theme") {
      await review(themeCreation(screen.settings.theme ?? (await api.displaySettings()).theme ?? "instrument"));
    } else {
      const { settings } = await api.automation();
      if (screen.assignment.kind === "weekly") await review(scheduleCreation(settings, screen.assignment.rules));
      else if (screen.kind === "main" || screen.assignment.kind === "main") await review(scheduleCreation(settings, settings.rules));
      else throw new Error("This display has no weekly schedule. Choose a screen with weekly rules.");
    }
  };
  const apply = async (creation: Creation) => {
    if (creation.kind === "schedule") {
      const [{ settings }, apps] = await Promise.all([api.automation(), api.apps()]);
      await api.putAutomation(addPresets(settings, creation.slots, new Set(apps.filter(app => app.source === "builtin").map(app => app.id))));
      setMessage("Saved in Automation → Shared presets. Use a preset to add it to a schedule.");
    } else if (creation.kind === "theme") {
      if (targetId === "main") {
        await api.putDisplaySettings({ ...await api.displaySettings(), theme: creation.theme });
        targets.reload();
      } else {
        const { settings } = await api.target(targetId);
        updated(await api.putTarget(targetId, { settings: { ...settings, theme: creation.theme } }));
      }
      setMessage("Display theme applied.");
    } else {
      if (targetId === "main") {
        const current = await api.app("living_city");
        await api.putAppConfig("living_city", { ...current.config, ...creation.style });
      } else {
        const current = await api.targetAppConfig(targetId, "living_city");
        await api.putTargetAppConfig(targetId, "living_city", { ...current.config, ...creation.style });
        targets.reload();
      }
      setMessage("Scene saved. Open Living city to see it.");
    }
    setItem(null);
  };
  const openFile = async (chosen: File) => {
    if (chosen.size > 256 * 1024) throw new Error("Choose a creation up to 256 KB.");
    const text = await chosen.text();
    let content: unknown;
    try { content = JSON.parse(text); } catch { throw new Error("Choose a valid PixelHub creation JSON file."); }
    await review(readCreation(content));
  };
  const monochrome = target?.kind !== "main" && target?.capabilities.colour !== "rgb";
  return (
    <section aria-label="Community creations" className="mb-4 grid min-w-0 gap-4 border-y border-hairline py-4">
      <div className="grid items-end gap-3 sm:grid-cols-2">
        <div>
          <h3 className="text-lg font-semibold text-ink">Community creations</h3>
          <p className="text-sm text-ink-dim">Review scenes, themes and schedules locally. Nothing is published.</p>
        </div>
        <Field label="Display for creations" htmlFor="creation-screen">
          <Select id="creation-screen" value={targetId} disabled={busy || !!item} onChange={e => { setTargetId(e.target.value); setMessage(""); }}>
            {targets.resource.data?.map(screen => <option key={screen.id} value={screen.id}>{screen.name}{screen.kind === "main" && " · shared defaults"}</option>)}
          </Select>
        </Field>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {message && <Notice tone="ok">{message}</Notice>}
      {item ? (
        <div className="grid min-w-0 items-start gap-4 md:grid-cols-2">
          <Preview item={item} />
          <div className="grid gap-3 text-sm text-ink-dim">
            <h4 className="text-base font-semibold text-ink">{title(item)}</h4>
            {target ? <p>{effect(item, target)}</p> : <Notice tone="warn">Display unavailable.</Notice>}
            {item.kind === "theme" && monochrome && <Notice tone="warn">Choose a colour display for this theme.</Notice>}
            {item.kind === "schedule" && <p>Review times, dates and app choices before sharing. Names and app settings stay on this hub.</p>}
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" busy={busy} disabled={!target || (item.kind === "theme" && monochrome)}
                onClick={() => { void run(() => apply(item)); }}>{item.kind === "schedule" ? "Save as shared presets" : item.kind === "theme" ? "Apply theme" : "Save scene"}</Button>
              <Button disabled={busy} onClick={() => { download(item); }}>Download {item.kind}</Button>
              <Button disabled={busy} variant="ghost" onClick={() => { setItem(null); setError(""); }}>Back to creations</Button>
            </div>
          </div>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {samples.map(sample => (
              <button type="button" key={title(sample)} className="group flex min-w-0 flex-col overflow-hidden rounded-xs border border-hairline bg-panel-950 text-left hover:border-amber" disabled={busy}
                onClick={() => { void run(() => review(sample)); }}>
                <Preview item={sample} small />
                <span className="p-3 text-sm font-semibold text-ink group-hover:text-amber">{title(sample)}</span>
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <Field className="min-w-0 flex-1 basis-52" label="Share from this display" htmlFor="creation-kind">
              <Select id="creation-kind" value={kind} disabled={busy} onChange={e => { setKind(e.target.value as Creation["kind"]); }}>
                <option value="scene">Living city scene</option>
                <option value="theme">Display theme</option>
                <option value="schedule">Weekly rules</option>
              </Select>
            </Field>
            <Button disabled={!target || busy} onClick={() => { void run(fromHub); }}>Review for export</Button>
            <input type="file" ref={file} accept=".json,application/json" className="sr-only" aria-label="Choose a creation file"
              onChange={e => {
                const chosen = e.target.files?.[0];
                e.target.value = "";
                if (chosen) void run(() => openFile(chosen));
              }} disabled={busy} />
            <Button disabled={busy} onClick={() => { file.current?.click(); }}>Open creation file</Button>
          </div>
        </>
      )}
    </section>
  );
}
