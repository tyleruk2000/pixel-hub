import { useEffect, useState } from "react";
import type { AppInfo } from "../api/types";
import { AppGlyph } from "../components/icons";
import { Button, Field, Loading, Notice, Select } from "../components/ui";
import { Wordmark } from "../components/Wordmark";
import { useApi } from "../hooks/useApi";
import { fullscreenSupported, useFullscreen } from "../hooks/useFullscreen";
import { useResource } from "../hooks/useResource";
import { sampleProfile, sampleProfiles } from "../lib/samples";

export default function TryDisplay({ setup }: { readonly setup: boolean }) {
  const { api } = useApi();
  const { resource, reload } = useResource(() => api.apps(), "catalogue");
  if (resource.error) return <Notice tone="error">{resource.error.message} <Button onClick={reload}>Retry</Button></Notice>;
  if (!resource.data) return <Loading label="Loading samples" />;
  const apps = resource.data.filter(app => app.source === "builtin")
    .sort((a,b) => a.manifest.name.localeCompare(b.manifest.name));
  return <Gallery apps={apps} setup={setup} />;
}

function Gallery({ apps, setup }: { readonly apps: AppInfo[]; readonly setup: boolean }) {
  const [id, setId] = useState(() => new URLSearchParams(location.search).get("app") ?? "valley");
  const [profile, setProfile] = useState(() => sampleProfile(location.search));
  const [playing, setPlaying] = useState(false);
  const fullscreen = useFullscreen();
  const index = Math.max(0, apps.findIndex(app => app.id === id));
  const current = apps[index];
  const previous = apps[(index + apps.length - 1) % apps.length];
  const next = apps[(index + 1) % apps.length];
  const query = current && new URLSearchParams({ profile, app: current.id }).toString();

  useEffect(() => {
    document.title = "Try a display · PixelHub";
    if (query) window.history.replaceState(null, "", "/try?" + query);
  }, [query]);
  useEffect(() => {
    if (!playing || !next) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) setId(next.id);
    }, 10000);
    return () => { window.clearInterval(timer); };
  }, [playing, next]);

  if (!current || !previous || !next || !query) return <Notice>No samples available. <a href="/">Go home</a></Notice>;
  const { manifest } = current;
  const choose = (app: string) => { setId(app); setPlaying(false); };
  const link = "inline-flex min-h-10 items-center text-sm text-amber hover:underline";
  return <div className="graticule min-h-full">
    {!fullscreen.active && <header className="flex min-h-14 items-center justify-between border-b border-hairline bg-panel-900 px-4 sm:px-6">
      <Wordmark />
      <a className={link} href="/">{setup ? "Back to setup" : "Back to overview"}</a>
    </header>}
    <main className={fullscreen.active ? "relative flex h-dvh flex-col justify-center bg-black" : "mx-auto max-w-6xl px-3 py-4 sm:px-6 sm:py-7"}>
      {!fullscreen.active && <div className="mb-4 sm:mb-6">
        <h1 className="text-2xl font-semibold tracking-tight text-ink sm:text-3xl">Try a display</h1>
        <p className="mt-1 text-sm text-ink-dim">Explore {apps.length} apps on this computer. Samples use simulated data and leave your screens unchanged.</p>
      </div>}
      <div className={fullscreen.active ? "" : "grid items-start gap-4 lg:grid-cols-[1fr_19rem] lg:gap-6"}>
        <section aria-label="Sample display" className={fullscreen.active ? "" : "surface min-w-0 rounded-sm"}>
          <div className="flex items-center justify-between gap-2 border-b border-hairline px-3 py-2.5">
            <div className="flex min-w-0 items-center gap-2">
              <AppGlyph icon={manifest.icon} art={manifest.icon_art} className="size-7 shrink-0" />
              <h2 className="truncate font-medium text-ink" aria-live="polite">{manifest.name}</h2>
            </div>
            <span className="shrink-0 font-mono text-xs text-amber">SIM · {index + 1} / {apps.length}</span>
          </div>
          <Sample key={query} app={current} profile={profile} expanded={fullscreen.active} />
          <div className="flex flex-wrap items-center justify-center gap-2 border-t border-hairline p-2 sm:p-3 max-sm:[&_button]:px-2">
            <Button aria-label="Previous app" onClick={() => { choose(previous.id); }}>←</Button>
            <Button variant="primary" onClick={() => { setPlaying(!playing); }}>{playing ? "Pause tour" : "Play tour"}</Button>
            <Button aria-label="Next app" onClick={() => { choose(next.id); }}>→</Button>
            {fullscreenSupported && <Button className="sm:ml-auto" onClick={fullscreen.toggle}>{fullscreen.active ? "Exit full screen" : "Full screen"}</Button>}
          </div>
        </section>
        {!fullscreen.active && <aside className="surface flex min-w-0 flex-col gap-4 rounded-sm p-4">
          <Field label="Sample app" htmlFor="sample-app">
            <Select id="sample-app" value={current.id} onChange={event => { choose(event.target.value); }}>
              {apps.map(app => <option key={app.id} value={app.id}>{app.manifest.name}</option>)}
            </Select>
          </Field>
          <Field label="Display type" htmlFor="sample-profile">
            <Select id="sample-profile" value={profile} onChange={event => { setProfile(event.target.value); }}>
              {sampleProfiles.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
            </Select>
          </Field>
          <div className="text-sm leading-relaxed text-ink-dim">
            <p>{manifest.description}</p>
            <p className="mt-2 text-xs text-ink-faint">The tour shows a still image of each app for 10 seconds.</p>
          </div>
          <div className="border-t border-hairline pt-4">
            <p className="label-engraved text-ink-faint">On this computer</p>
            {setup ? <>
              <a href="/" className={link}>Continue setup →</a>
              <p className="text-xs leading-relaxed text-ink-dim">Finish or skip setup to run live apps and build a dashboard in your browser.</p>
            </> : <>
              {current.enabled && <a href={"/display/matrix?" + query} target="_blank" rel="noreferrer" className={link}>Open live app</a>}
              <p className="text-xs leading-relaxed text-ink-dim">{current.enabled ? "Opens a new tab with shared settings. Live data may require setup." : "This app is disabled. Enable it in Applications to open a live display."}</p>
              <div className="mt-2 flex flex-wrap justify-between gap-x-3">
                <a className={link} href={"/devices?profile=" + profile + "#add-virtual"}>Create a virtual display</a>
                <a className={link} href="/dashboards">Build a dashboard</a>
              </div>
            </>}
          </div>
        </aside>}
      </div>
    </main>
  </div>;
}

function Sample({ app, profile, expanded }: { readonly app: AppInfo; readonly profile: string; readonly expanded: boolean }) {
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  return <div className={`relative grid place-items-center bg-black ${expanded ? "h-[calc(100dvh-10rem)]" : "h-[clamp(12rem,58vw,48vh)] sm:h-[min(54vw,55vh)]"}`}>
    {status === "loading" && <div className="absolute"><Loading label="Rendering sample" /></div>}
    {status === "error" ? <Notice tone="error">Sample unavailable. <Button onClick={() => { setStatus("loading"); }}>Retry</Button></Notice>
      : <img className={`absolute size-full object-contain ${status === "loading" ? "invisible" : ""} ${profile.startsWith("led-") ? "[image-rendering:pixelated]" : ""}`}
        src={`/api/apps/${app.id}/sample/${profile}`} alt={`${app.manifest.name} simulated sample on ${profile}`}
        onLoad={() => { setStatus("ready"); }} onError={() => { setStatus("error"); }} />}
  </div>;
}
