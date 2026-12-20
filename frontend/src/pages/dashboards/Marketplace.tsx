/** Offline-first gallery. Remote catalogues and local files are inert until the hub validates the portable format. */

import { useEffect, useRef, useState } from "react";
import { Creations } from "../../components/Creations";
import { TemplateThumb } from "../../components/TemplateThumb";
import { Button, Field, Loading, Notice, Panel, Select, TextInput, Toggle } from "../../components/ui";
import type { DashboardApi } from "../../dashboard/api";
import { sourcesOf, type DashboardBody, type DashboardSummary, type GalleryEntry, type LayoutPreset } from "../../dashboard/model";
import { widgetSpec } from "../../dashboard/widgets/catalogue";
import { navigate } from "../../hooks/useLocation";
import { useResource } from "../../hooks/useResource";

function download(preset: LayoutPreset) {
  const blob = new Blob([JSON.stringify(preset, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "pixelhub-layout.json";
  link.click();
  URL.revokeObjectURL(url);
}

export default function Marketplace({ api, dashboards, onClose }: {
  readonly api: DashboardApi;
  readonly dashboards: readonly DashboardSummary[];
  readonly onClose: () => void;
}) {
  const { resource, reload } = useResource(api.gallery, "gallery");
  const saved = useResource(api.catalogueAddress, "catalogue-address");
  const [gallery, setGallery] = useState("Built in");
  const online = gallery === "Online";
  const creations = gallery === "Creations";
  const [custom, setCustom] = useState(false);
  const [address, setAddress] = useState<string | null>(null);
  const [remember, setRemember] = useState(false);
  const [remote, setRemote] = useState<readonly GalleryEntry[] | null>(null);
  const url = address ?? saved.resource.data?.url ?? "";
  const entries = online ? remote : resource.data;
  const [review, setReview] = useState<DashboardBody | null>(null);
  const [source, setSource] = useState("");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const reviewing = review !== null;
  const sources = review ? sourcesOf(review) : [];
  useEffect(() => {
    top.current?.scrollIntoView({ block: "start" });
    top.current?.focus({ preventScroll: true });
  }, [reviewing, problem]);

  const run = async (task: () => Promise<void>) => {
    setBusy(true);
    setProblem("");
    try {
      await task();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Could not finish that action.");
    } finally {
      setBusy(false);
    }
  };

  const read = async (chosen: File) => {
    if (chosen.size > 512 * 1024) throw new Error("Choose a layout smaller than 512 KB.");
    const parsed: unknown = JSON.parse(await chosen.text());
    if (typeof parsed !== "object" || !parsed || !("format" in parsed) || parsed.format !== "pixelhub-layout") {
      throw new Error("Choose a PixelHub layout. For a trusted dashboard backup, use Import backup.");
    }
    setReview(await api.review(parsed));
  };

  return (
    <div className="min-w-0 scroll-mt-16" ref={top} tabIndex={-1}>
      <Panel id="marketplace" title="Layout marketplace" aside={<Button variant="ghost" size="sm" disabled={busy} onClick={onClose}>Close</Button>}>
        {problem && <Notice tone="error" className="mb-3 break-words">{problem}</Notice>}
        {review ? (
          <div className="grid items-start gap-4 sm:grid-cols-2">
            <div className="grid max-h-[55vh] gap-3 overflow-y-auto">
              {review.pages.map((page) => (
                <div key={page.id} className="grid gap-2 text-xs text-ink-dim">
                  <TemplateThumb body={{ theme: review.theme, pages: [page] }} />
                  <p>{page.name} · {page.widgets.map((widget) => widgetSpec(widget.type)?.name ?? widget.type).join(", ") || "Empty"}</p>
                </div>
              ))}
            </div>
            <div className="grid gap-4">
              <h3 className="text-lg font-semibold text-ink">Review layout</h3>
              <p className="text-sm leading-relaxed text-ink-dim">
                {sources.length ? `Uses local apps ${sources.join(", ")}. Opening the copy starts their usual data feeds.` : "No app feeds required."}
                {" "}Your copy starts private, with no display links or assigned screens.
              </p>
              <Field label="New dashboard name" htmlFor="copy-name">
                <TextInput id="copy-name" maxLength={60} value={review.name} disabled={busy}
                  onChange={(event) => { setReview({ ...review, name: event.target.value }); }} />
              </Field>
              <div className="flex flex-wrap gap-2">
                <Button variant="primary" busy={busy} disabled={!review.name.trim()} onClick={() => {
                  void run(async () => {
                    const detail = await api.importBody(review);
                    navigate(`/dashboards/${detail.dashboard.id}`);
                  });
                }}>Create private copy</Button>
                <Button disabled={busy} onClick={() => { setReview(null); setProblem(""); }}>Back to gallery</Button>
              </div>
            </div>
          </div>
        ) : (
          <>
            <div className="mb-4 flex flex-wrap items-center gap-3">
              <div className="flex flex-1 flex-wrap gap-1" role="group" aria-label="Gallery">
                {["Built in", "Online", "Creations"].map((name) => (
                  <Button key={name} aria-pressed={name === gallery} variant={name === gallery ? "primary" : "default"}
                    disabled={busy} onClick={() => { setGallery(name); setProblem(""); }}>{name}</Button>
                ))}
              </div>
              <input ref={file} type="file" accept=".json,application/json" aria-label="Choose a layout file" className="sr-only" disabled={busy || creations}
                onChange={(event) => {
                  const chosen = event.target.files?.[0];
                  event.target.value = "";
                  if (chosen) void run(() => read(chosen));
                }} />
              {!creations && <Button disabled={busy} onClick={() => { file.current?.click(); }}>Review shared file</Button>}
            </div>
            {creations ? <Creations /> : (<>
            {online && (
              <div className="mb-4 grid min-w-0 gap-3 border-y border-hairline py-4">
                <div className="grid items-end gap-3 md:grid-cols-[minmax(0,1fr)_auto]">
                  <div className="grid min-w-0 items-end gap-3 sm:grid-cols-2">
                    <Field label="Catalogue source" htmlFor="catalogue">
                      <Select id="catalogue" disabled={busy} value={custom ? "custom" : "starter"} onChange={(event) => {
                        setCustom(event.target.value === "custom"); setRemote(null); setProblem("");
                      }}>
                        <option value="starter">PixelHub collection</option>
                        <option value="custom">Community link</option>
                      </Select>
                    </Field>
                    {custom ? (
                      <Field label="Public HTTPS link" htmlFor="catalogue-link">
                        <TextInput id="catalogue-link" type="url" placeholder="https://…" autoComplete="off" maxLength={1024}
                          value={url} disabled={busy} onChange={(event) => {
                            setAddress(event.target.value); setRemote(null); setProblem("");
                          }} />
                      </Field>
                    ) : <p className="text-sm text-ink-dim">Four more layouts for travel, race days and night shifts.</p>}
                  </div>
                  <Button variant="primary" busy={busy} disabled={custom && !url.trim()}
                    onClick={() => {
                      void run(async () => {
                        setRemote(null);
                        const layouts = await api.browseCatalogue(custom ? url.trim() : null, custom && remember);
                        setRemote(layouts);
                        if (custom && remember) { saved.set({ url: url.trim() }); setRemember(false); }
                      });
                    }}>{remote ? "Refresh catalogue" : "Load catalogue"}</Button>
                </div>
                {custom && (
                  <div className="flex flex-wrap items-center gap-2 text-sm text-ink-dim">
                    {saved.resource.data?.url !== url.trim() && <>
                      <Toggle disabled={busy} checked={remember} onChange={setRemember} label="Remember link" />
                      <span>Remember link on this hub</span>
                    </>}
                    {saved.resource.data?.url && <Button variant="ghost" size="sm" disabled={busy} onClick={() => {
                      void run(async () => {
                        await api.forgetCatalogue(); saved.set({ url: null }); setRemember(false); setAddress(null); setRemote(null);
                      });
                    }}>Forget saved link</Button>}
                  </div>
                )}
                <p className="text-sm text-ink-dim">{custom ? "Use a public catalogue without login details." : "Loads from GitHub on request."} No display data is sent. You can review each layout before creating a private copy.</p>
                {remote && <p role="status" className="font-mono text-xs text-green">{remote.length} {remote.length === 1 ? "layout" : "layouts"}</p>}
              </div>
            )}
            {!online && resource.error && <Notice tone="error">{resource.error.message} <Button size="sm" onClick={reload}>Retry</Button></Notice>}
            {!online && resource.status === "loading" && <Loading label="Loading gallery" />}
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {entries?.map(({ name, description, preset }) => (
                <button key={name} type="button" disabled={busy} className="group flex min-w-0 flex-col break-words gap-2 rounded-xs border border-hairline bg-panel-950 p-3 text-left hover:border-amber-dim"
                  onClick={() => {
                    void run(async () => { setReview({ ...await api.review(preset), name }); });
                  }}>
                  <TemplateThumb body={preset} />
                  <span className="text-sm font-semibold text-ink group-hover:text-amber">{name}</span>
                  <span className="text-xs leading-relaxed text-ink-dim">{description}</span>
                </button>
              ))}
            </div>
            {dashboards.length > 0 && (
              <div className="mt-5 grid items-end gap-3 border-t border-hairline pt-4 sm:grid-cols-[1fr_auto]">
                <p className="text-sm text-ink-dim sm:col-span-2">
                  Share positions, colours and supported widget types. Names, notes, settings and links stay here. Unsupported widgets become empty notes.
                </p>
                <Field label="Published dashboard" htmlFor="shared-board">
                  <Select id="shared-board" value={source} disabled={busy} onChange={(event) => { setSource(event.target.value); }}>
                    <option value="">Choose a layout</option>
                    {dashboards.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
                  </Select>
                </Field>
                <Button disabled={!source || busy} onClick={() => {
                  void run(async () => { download(await api.preset(source)); });
                }}>Download layout</Button>
              </div>
            )}
            </>)}
          </>
        )}
      </Panel>
    </div>
  );
}
