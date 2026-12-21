import { TemplateThumb } from "../components/TemplateThumb";
/** Dashboards: the list, templates to start from, import and export. */

import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { Button, Loading, Notice, PageHeader, Panel } from "../components/ui";
import { dashboardApi } from "../dashboard/api";
import { bodyOf, type BrowserScreen, type DashboardBody, type DashboardSummary } from "../dashboard/model";
import { THEMES } from "../dashboard/themes";
import { useApi } from "../hooks/useApi";
import { navigate, useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { ApiClient } from "../api/client";

const Marketplace = lazy(() => import("./dashboards/Marketplace"));

function message(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error);
}

function download(name: string, body: DashboardBody) {
  const blob = new Blob([JSON.stringify({ format: "pixelhub-dashboard", version: 1, dashboard: body }, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${name.replace(/[^a-z0-9]+/gi, "-").toLowerCase() || "dashboard"}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

/** A dashboard file from Export, or a bare dashboard body. */
function parseImport(text: string): DashboardBody {
  const parsed: unknown = JSON.parse(text);
  const candidate = typeof parsed === "object" && parsed !== null && "dashboard" in parsed ? parsed.dashboard : parsed;
  if (typeof candidate !== "object" || candidate === null || !("pages" in candidate)) throw new Error("That file is not a PixelHub dashboard.");
  if (typeof parsed === "object" && parsed && "format" in parsed && parsed.format === "pixelhub-layout") throw new Error("Review shared layouts in Marketplace.");
  return { ...bodyOf(candidate as DashboardBody), access: "private", public_control: false };
}

export function DashboardsPage({ screen }: { readonly screen?: BrowserScreen }) {
  useEffect(() => { document.title = "Dashboards · PixelHub"; }, []);
  const { refreshSession } = useApi();
  const handleLink = useLinkHandler();
  const api = useMemo(() => dashboardApi(new ApiClient({ onUnauthorized: refreshSession })), [refreshSession]);
  const list = useResource(api.list, "dashboards");
  const templates = useResource(api.templates, "templates");
  const [galleryOpen, setGalleryOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const templatePicker = useRef<HTMLDivElement>(null);

  const act = (key: string, run: () => Promise<unknown>) => {
    setBusy(key);
    setProblem(null);
    run().then(
      () => {
        setBusy(null);
        list.reload();
      },
      (error: unknown) => {
        setBusy(null);
        setProblem(message(error));
      },
    );
  };

  const create = (template: string) => {
    act(`template-${template}`, () => api.fromTemplate(template).then((detail) => {
      navigate(`/dashboards/${detail.dashboard.id}`);
    }));
  };

  const dashboards = list.resource.data ?? [];
  const makeDefault = (item: DashboardSummary) => {
    act(`default-${item.id}`, () => api.order([item.id, ...dashboards.filter((d) => d.id !== item.id).map((d) => d.id)]));
  };

  return (
    <>
      <PageHeader kicker="Browser screens" title="Dashboards">
        <Button aria-expanded={galleryOpen} onClick={() => { setGalleryOpen(!galleryOpen); }}>Marketplace</Button>
        <input
          ref={file}
          type="file"
          accept="application/json,.json"
          className="sr-only"
          aria-label="Import a dashboard file"
          onChange={(event) => {
            const chosen = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (!chosen) return;
            act("import", () => chosen.text().then((text) => api.importBody(parseImport(text))).then((detail) => {
              navigate(`/dashboards/${detail.dashboard.id}`);
            }));
          }}
        />
        <Button onClick={() => file.current?.click()} busy={busy === "import"}>
          Import backup
        </Button>
        <Button variant="primary" onClick={() => {
          templatePicker.current?.scrollIntoView({ block: "start" });
          templatePicker.current?.focus({ preventScroll: true });
        }}>
          New dashboard
        </Button>
      </PageHeader>
      <p className="mb-4 max-w-3xl text-sm leading-relaxed text-ink-dim">
        A dashboard is a shared layout. Assign it to one or more browser screens, then choose where each starts.{" "}
        <a href="/devices#add-browser" onClick={handleLink} className="text-amber underline-offset-2 hover:underline">Add a browser screen</a>
      </p>
      {screen && (
        <Notice className="mb-4">
          <strong className="break-words">{screen.name}</strong> opens{" "}
          <a href={`/dashboards/${screen.dashboard_id}`} onClick={handleLink} className="break-words text-amber underline-offset-2 hover:underline">{screen.dashboard_name}</a>
          {" "}on {screen.page_name}. Publishing changes updates every screen using this layout. Duplicate it to make a separate version.
        </Notice>
      )}
      {problem && (
        <Notice tone="error" className="mb-4">
          {problem}
        </Notice>
      )}
      <div className="grid gap-5">
        {galleryOpen && <Suspense fallback={<Loading label="Opening marketplace" />}>
          <Marketplace api={api} dashboards={dashboards} onClose={() => { setGalleryOpen(false); }} />
        </Suspense>}
        <Panel title="Your dashboards" bodyClassName="p-0">
          {list.resource.status === "loading" && (
            <div className="px-4">
              <Loading />
            </div>
          )}
          {list.resource.status !== "loading" && dashboards.length === 0 && (
            <p className="px-4 py-6 text-sm text-ink-dim">Choose a starting layout below to create your first dashboard.</p>
          )}
          <ul className="divide-y divide-hairline">
            {dashboards.map((item, index) => (
              <li key={item.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-auto basis-60">
                  <a
                    href={`/dashboards/${item.id}`}
                    onClick={(event) => {
                      event.preventDefault();
                      navigate(`/dashboards/${item.id}`);
                    }}
                    className="block truncate text-base font-semibold text-ink hover:text-amber"
                  >
                    {item.name}
                  </a>
                  <p className="mt-1 font-mono text-[11px] text-ink-faint">
                    {[
                      index === 0 ? "Default browser dashboard" : null,
                      `${item.pages} ${item.pages === 1 ? "page" : "pages"}`,
                      `${item.widgets} ${item.widgets === 1 ? "widget" : "widgets"}`,
                      THEMES.find((t) => t.id === item.theme)?.name,
                      item.access === "public" ? "Public on your network" : item.link ? "Private, display link" : "Private",
                      item.has_draft ? "Unpublished changes" : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="primary" aria-label={`Edit layout for ${item.name}`} onClick={() => {
                    navigate(`/dashboards/${item.id}`);
                  }}>
                    Edit layout
                  </Button>
                  <a
                    className="inline-flex h-8 items-center rounded-xs border border-hairline px-2.5 font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-dim hover:text-ink"
                    href={`/display/dashboard/${item.id}`}
                    target="_blank"
                    rel="noreferrer"
                    aria-label={`Open screen for ${item.name}`}
                  >
                    Open screen
                  </a>
                  <details className="relative">
                    <summary className="flex h-8 cursor-pointer list-none items-center rounded-xs border border-hairline px-2.5 font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-dim hover:text-ink" aria-label={`More actions for ${item.name}`}>More</summary>
                    <div className="surface absolute right-0 z-10 mt-1 grid w-max gap-1 rounded-sm p-2 shadow-lg">
                      {index > 0 && (
                        <Button size="sm" busy={busy === `default-${item.id}`} onClick={() => {
                          makeDefault(item);
                        }}>
                          Make default
                        </Button>
                      )}
                      <Button size="sm" busy={busy === `dup-${item.id}`} onClick={() => {
                        act(`dup-${item.id}`, () => api.duplicate(item.id));
                      }}>
                        Duplicate
                      </Button>
                      <Button size="sm" onClick={() => {
                        act(`export-${item.id}`, () => api.get(item.id).then((detail) => {
                          download(item.name, bodyOf(detail.dashboard));
                        }));
                      }}>
                        Export backup
                      </Button>
                      <Button size="sm" variant="danger" busy={busy === `del-${item.id}`} onClick={() => {
                        if (window.confirm(`Delete “${item.name}”? Screens showing it lose it.`)) act(`del-${item.id}`, () => api.remove(item.id));
                      }}>
                        Delete
                      </Button>
                    </div>
                  </details>
                </div>
              </li>
            ))}
          </ul>
        </Panel>
        <div ref={templatePicker} tabIndex={-1} className="min-w-0 scroll-mt-16">
          <Panel title="Choose a starting layout">
            {templates.resource.status === "loading" && <Loading />}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {(templates.resource.data ?? []).map((template) => (
                <button
                  key={template.id}
                  type="button"
                  disabled={busy !== null}
                  onClick={() => {
                    create(template.id);
                  }}
                  className="group flex flex-col gap-2 rounded-xs border border-hairline bg-panel-950 p-3 text-left transition-colors hover:border-amber-dim disabled:opacity-50"
                >
                  <TemplateThumb body={template.dashboard} />
                  <span className="text-sm font-semibold text-ink group-hover:text-amber">{template.name}</span>
                  <span className="text-xs leading-relaxed text-ink-dim">{template.description}</span>
                </button>
              ))}
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}
