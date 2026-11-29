/**
 * The dashboard designer: a live canvas at a real screen's resolution, the widget palette,
 * the inspector, pages, undo/redo, autosaved drafts and explicit publishing.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiClient } from "../api/client";
import { Button, Loading, Notice, PageHeader, Panel } from "../components/ui";
import { dashboardApi } from "../dashboard/api";
import {
  addPage,
  addWidget,
  alignWidgets,
  duplicatePage,
  editLayout,
  findPage,
  movePage,
  pasteWidgets,
  placeWidget,
  removePage,
  removeWidgets,
  setRows,
  toAutoPortrait,
  toCustomPortrait,
  updatePage,
  updateWidget,
  type Alignment,
} from "../dashboard/edit";
import { record, redo, start, undo, type History } from "../dashboard/history";
import { bodyOf, sourcesOf, type DashboardBody, type DashboardLink, type Orientation, type Rect, type Widget } from "../dashboard/model";
import { NARROW_PX } from "../dashboard/grid";
import { DEFAULT_SCREEN, SCREENS, screenFor, screenOrientation, type Screen } from "../dashboard/screens";
import { useDashboardStream } from "../dashboard/useStream";
import { defaultApp, type WidgetSpec } from "../dashboard/widgets/catalogue";
import type { WidgetEnv } from "../dashboard/widgets/context";
import { useApi } from "../hooks/useApi";
import { navigate } from "../hooks/useLocation";
import { EditorCanvas } from "./dashboards/EditorCanvas";
import { Inspector, type AppChoice } from "./dashboards/Inspector";
import { Palette } from "./dashboards/Palette";
import { AccessPanel, DisplayPanel, LookPanel, PagePanel } from "./dashboards/SettingsPanels";
import "../dashboard/dashboard.css";

type SaveState = "saved" | "unsaved" | "saving" | "published" | "error";
const AUTOSAVE_MS = 1200;

function same(a: DashboardBody, b: DashboardBody): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.isContentEditable || Boolean(target.closest("input, textarea, select")));
}

export function DashboardEditorPage({ dashboardId }: { readonly dashboardId: string }) {
  const { api: mainApi, signedOut } = useApi();
  const api = useMemo(() => dashboardApi(new ApiClient({ onUnauthorized: signedOut })), [signedOut]);
  const [history, setHistory] = useState<History<DashboardBody> | null>(null);
  const [published, setPublished] = useState<DashboardBody | null>(null);
  const [link, setLink] = useState<DashboardLink | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draftNote, setDraftNote] = useState<string | null>(null);
  const [apps, setApps] = useState<AppChoice[]>([]);

  useEffect(() => {
    api.get(dashboardId).then(
      (detail) => {
        const body = bodyOf(detail.dashboard);
        setPublished(body);
        setLink(detail.link);
        setHistory(start(detail.draft ?? body));
        if (detail.draft && detail.draft_saved_at) setDraftNote(`Unpublished changes from ${new Date(detail.draft_saved_at).toLocaleString()}.`);
      },
      (error: unknown) => {
        setLoadError(message(error));
      },
    );
    mainApi.apps().then(
      (list) => {
        setApps(list.filter((a) => a.enabled).map((a) => ({ id: a.id, name: a.manifest.name })));
      },
      () => undefined,
    );
  }, [api, mainApi, dashboardId]);

  if (loadError) {
    return (
      <>
        <PageHeader kicker="Dashboard" title="Not found" />
        <Notice tone="error">{loadError}</Notice>
      </>
    );
  }
  if (!history || !published) return <Loading label="Opening the dashboard" />;
  return (
    <Editor
      dashboardId={dashboardId}
      api={api}
      history={history}
      setHistory={setHistory}
      published={published}
      setPublished={setPublished}
      link={link}
      setLink={setLink}
      apps={apps}
      draftNote={draftNote}
    />
  );
}

interface EditorProps {
  readonly dashboardId: string;
  readonly api: ReturnType<typeof dashboardApi>;
  readonly history: History<DashboardBody>;
  readonly setHistory: (update: (h: History<DashboardBody> | null) => History<DashboardBody> | null) => void;
  readonly published: DashboardBody;
  readonly setPublished: (body: DashboardBody) => void;
  readonly link: DashboardLink | null;
  readonly setLink: (link: DashboardLink | null) => void;
  readonly apps: readonly AppChoice[];
  readonly draftNote: string | null;
}

function Editor({ dashboardId, api, history, setHistory, published, setPublished, link, setLink, apps, draftNote }: EditorProps) {
  const body = history.present;
  const [pageId, setPageId] = useState(() => body.pages[0]?.id ?? "p1");
  const [screen, setScreen] = useState<Screen>(DEFAULT_SCREEN);
  const [selection, setSelection] = useState<ReadonlySet<string>>(new Set());
  const [tab, setTab] = useState<"add" | "widget">("add");
  const [save, setSave] = useState<SaveState>(same(body, published) ? "published" : "saved");
  const [problem, setProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(draftNote);
  const [rowsProblem, setRowsProblem] = useState<string | null>(null);
  const clipboard = useRef<Widget[]>([]);
  const lastSaved = useRef<DashboardBody>(body);
  const orientation: Orientation = screenOrientation(screen);
  const page = findPage(body, pageId) ?? body.pages[0];
  const installed = useMemo(() => new Set(apps.map((a) => a.id)), [apps]);

  const snapshot = useDashboardStream({ id: null, sources: sourcesOf(body) });
  const env: WidgetEnv = useMemo(
    () => ({
      offsetMs: snapshot.offsetMs,
      zone: snapshot.hello?.timezone ?? null,
      hourFormat: snapshot.hello?.hour_format ?? 24,
      units: snapshot.hello?.units ?? "metric",
      link: snapshot.link,
      runAction: null,
      theme: body.theme,
    }),
    [snapshot.offsetMs, snapshot.hello, snapshot.link, body.theme],
  );

  const commit = useCallback(
    (next: DashboardBody, key: string | null = null) => {
      setHistory((h) => (h ? record(h, next, key) : h));
      setProblem(null);
    },
    [setHistory],
  );

  // Autosave a draft shortly after each change; publishing is explicit.
  useEffect(() => {
    if (same(body, lastSaved.current)) return;
    setSave("unsaved");
    const id = window.setTimeout(() => {
      setSave("saving");
      const target = body;
      const request = same(target, published) ? api.discardDraft(dashboardId) : api.saveDraft(dashboardId, target);
      request.then(
        () => {
          lastSaved.current = target;
          setSave(same(target, published) ? "published" : "saved");
        },
        (error: unknown) => {
          setSave("error");
          setProblem(message(error));
        },
      );
    }, AUTOSAVE_MS);
    return () => {
      window.clearTimeout(id);
    };
  }, [body, published, api, dashboardId]);

  const publish = () => {
    setSave("saving");
    api.publish(dashboardId, body).then(
      (detail) => {
        const next = bodyOf(detail.dashboard);
        lastSaved.current = next;
        setPublished(next);
        setSave("published");
        setNotice("Published. Screens showing this dashboard have it now.");
      },
      (error: unknown) => {
        setSave("error");
        setProblem(message(error));
      },
    );
  };

  const discard = () => {
    if (!window.confirm("Discard the unpublished changes and go back to the published dashboard?")) return;
    api.discardDraft(dashboardId).then(
      () => {
        lastSaved.current = published;
        setHistory(() => start(published));
        setSave("published");
        setNotice(null);
      },
      (error: unknown) => {
        setProblem(message(error));
      },
    );
  };

  const select = useCallback((ids: string[], additive: boolean) => {
    setSelection((current) => {
      if (!additive) return new Set(ids);
      const next = new Set(current);
      for (const id of ids) {
        if (next.has(id)) next.delete(id);
        else next.add(id);
      }
      return next;
    });
    if (ids.length > 0) setTab("widget");
  }, []);

  const add = (spec: WidgetSpec) => {
    if (!page) return;
    const result = addWidget(body, page.id, {
      type: spec.type,
      app: defaultApp(spec, apps.map((a) => a.id)),
      options: spec.defaults,
      size: spec.size,
    });
    if ("error" in result) {
      setProblem(result.error);
      return;
    }
    commit(result.body);
    setSelection(new Set([result.id]));
    setTab("widget");
  };

  const selected = page ? page.widgets.filter((w) => selection.has(w.id)) : [];
  const deleteSelected = () => {
    if (!page || selected.length === 0) return;
    commit(removeWidgets(body, page.id, selection));
    setSelection(new Set());
    setTab("add");
  };
  const duplicateSelected = () => {
    if (!page || selected.length === 0) return;
    const { body: next, ids } = pasteWidgets(body, page.id, selected);
    if (ids.length === 0) {
      setProblem("There is no room on this page for a copy.");
      return;
    }
    commit(next);
    setSelection(new Set(ids));
  };

  // Keyboard shortcuts for the whole editor.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (isTyping(event.target)) return;
      const mod = event.ctrlKey || event.metaKey;
      const key = event.key.toLowerCase();
      if (mod && key === "z") {
        event.preventDefault();
        setHistory((h) => (h ? (event.shiftKey ? redo(h) : undo(h)) : h));
      } else if (mod && key === "y") {
        event.preventDefault();
        setHistory((h) => (h ? redo(h) : h));
      } else if (!page) {
        return;
      } else if ((event.key === "Delete" || event.key === "Backspace") && selection.size > 0) {
        event.preventDefault();
        deleteSelected();
      } else if (mod && key === "d" && selection.size > 0) {
        event.preventDefault();
        duplicateSelected();
      } else if (mod && key === "c" && selection.size > 0) {
        clipboard.current = selected;
        if (window.isSecureContext && "clipboard" in navigator) {
          navigator.clipboard.writeText(JSON.stringify({ format: "pixelhub-widgets", widgets: selected })).catch(() => undefined);
        }
      } else if (mod && key === "v" && clipboard.current.length > 0) {
        event.preventDefault();
        const { body: next, ids } = pasteWidgets(body, page.id, clipboard.current);
        if (ids.length === 0) setProblem("There is no room on this page to paste.");
        else {
          commit(next);
          setSelection(new Set(ids));
        }
      } else if (mod && key === "a") {
        event.preventDefault();
        setSelection(new Set(page.widgets.map((w) => w.id)));
      } else if (event.key === "Escape") {
        setSelection(new Set());
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  });

  if (!page) return null;
  const narrow = screen.width < NARROW_PX;
  const rects = editLayout(page, orientation, narrow);
  const columns = orientation === "landscape" ? 12 : 6;
  const saveText = {
    saved: "Draft saved",
    unsaved: "Unsaved edits",
    saving: "Saving…",
    published: "Published",
    error: "Not saved",
  }[save];

  const changePage = (id: string) => {
    setPageId(id);
    setSelection(new Set());
  };

  return (
    <div className="dash-editor">
      <PageHeader kicker="Dashboard" title={body.name}>
        <span role="status" className={`font-mono text-[11px] uppercase tracking-[0.12em] ${save === "error" ? "text-red" : save === "published" ? "text-green" : "text-ink-faint"}`}>
          {saveText}
        </span>
        <Button size="sm" aria-label="Undo" title="Undo (Ctrl+Z)" disabled={history.past.length === 0} onClick={() => {
          setHistory((h) => (h ? undo(h) : h));
        }}>
          Undo
        </Button>
        <Button size="sm" aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={history.future.length === 0} onClick={() => {
          setHistory((h) => (h ? redo(h) : h));
        }}>
          Redo
        </Button>
        {!same(body, published) && (
          <Button size="sm" variant="ghost" onClick={discard}>
            Discard changes
          </Button>
        )}
        <Button variant="primary" busy={save === "saving"} disabled={same(body, published)} onClick={publish}>
          Publish
        </Button>
      </PageHeader>
      {notice && (
        <Notice tone={notice.startsWith("Published") ? "ok" : "info"} className="mb-3">
          {notice}
        </Notice>
      )}
      {problem && (
        <Notice tone="error" className="mb-3">
          {problem}
        </Notice>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <nav aria-label="Pages" className="flex min-w-0 flex-wrap items-center gap-1">
          {body.pages.map((p, i) => (
            <button
              key={p.id}
              type="button"
              aria-current={p.id === page.id ? "page" : undefined}
              onClick={() => {
                changePage(p.id);
              }}
              className={`h-8 rounded-xs border px-3 text-sm ${p.id === page.id ? "border-amber-dim bg-panel-800 text-amber" : "border-hairline text-ink-dim hover:text-ink"}`}
            >
              <span className="mr-1.5 font-mono text-[10px] text-ink-faint">{i + 1}</span>
              {p.name}
              <span className="ml-1.5 font-mono text-[10px] text-ink-faint">{p.widgets.length}</span>
            </button>
          ))}
          <Button size="sm" variant="ghost" aria-label="Add a page" onClick={() => {
            const result = addPage(body, `Page ${body.pages.length + 1}`);
            if (!result) setProblem("A dashboard has at most 12 pages.");
            else {
              commit(result.body);
              changePage(result.id);
            }
          }}>
            + Page
          </Button>
        </nav>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div role="radiogroup" aria-label="Orientation" className="flex">
            {(["landscape", "portrait"] as const).map((o) => (
              <button
                key={o}
                type="button"
                role="radio"
                aria-checked={orientation === o}
                onClick={() => {
                  setScreen((s) => screenFor(s, o));
                }}
                className={`h-8 border px-3 font-mono text-[10.5px] uppercase tracking-[0.12em] first:rounded-l-xs last:rounded-r-xs ${orientation === o ? "border-amber-dim bg-panel-800 text-amber" : "border-hairline text-ink-dim"}`}
              >
                {o === "landscape" ? "Landscape" : "Upright"}
              </button>
            ))}
          </div>
          <label className="sr-only" htmlFor="ed-screen">
            Preview screen
          </label>
          <select
            id="ed-screen"
            value={screen.id}
            onChange={(event) => {
              setScreen(SCREENS.find((s) => s.id === event.target.value) ?? DEFAULT_SCREEN);
            }}
            className="h-8 rounded-xs border border-hairline bg-panel-950 px-2 font-mono text-xs text-ink-dim"
          >
            {SCREENS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {orientation === "portrait" && (
        <p className="mb-2 text-xs text-ink-faint">
          {page.portrait === "auto"
            ? "Upright, this page is arranged automatically from the landscape layout. Move or resize a widget to arrange it yourself."
            : "This page has its own upright arrangement. "}
          {page.portrait === "custom" && (
            <button type="button" className="text-amber underline-offset-2 hover:underline" onClick={() => {
              commit(updatePage(body, page.id, toAutoPortrait));
            }}>
              Back to automatic
            </button>
          )}
        </p>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="min-w-0">
          <EditorCanvas
            body={body}
            pageId={page.id}
            orientation={orientation}
            screen={screen}
            snapshot={snapshot}
            env={env}
            selection={selection}
            onSelect={select}
            onCommit={(next) => {
              commit(next);
            }}
            maxHeight={orientation === "portrait" ? 720 : 620}
          />
          <p className="mt-2 text-xs text-ink-faint">
            Live data, with your unpublished changes. Drag a widget to move it (others make room), drag its corner to resize. Shift-click selects several. Ctrl+Z undoes; Ctrl+C, Ctrl+V and
            Ctrl+D copy, paste and duplicate; Delete removes.
          </p>
        </div>
        <aside className="surface rounded-sm lg:sticky lg:top-16" aria-label="Widgets">
          <div role="tablist" className="flex border-b border-hairline">
            {(["add", "widget"] as const).map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                aria-selected={tab === t}
                onClick={() => {
                  setTab(t);
                }}
                className={`h-10 flex-1 font-mono text-[11px] uppercase tracking-[0.14em] ${tab === t ? "border-b-2 border-amber text-amber" : "text-ink-faint hover:text-ink-dim"}`}
              >
                {t === "add" ? "Add widget" : selected.length > 1 ? `${selected.length} selected` : "Widget"}
              </button>
            ))}
          </div>
          <div className="max-h-[70vh] overflow-y-auto p-3">
            {tab === "add" ? (
              <Palette installed={installed} onAdd={add} />
            ) : selected.length === 0 ? (
              <p className="py-4 text-sm text-ink-faint">Select a widget on the canvas to change it, or add one.</p>
            ) : (
              <Inspector
                widgets={selected}
                rect={(id) => rects.get(id)}
                columns={columns}
                apps={apps}
                stateOf={(app) => snapshot.sources.get(app)?.state}
                onChange={(id, change, key) => {
                  commit(updateWidget(body, page.id, id, change), key);
                }}
                onPlace={(id, rect: Rect) => {
                  const next = placeWidget(body, page.id, id, rect, orientation, narrow);
                  if (next) commit(next, `${id}:place`);
                  else setProblem("That place is off the page or pushes widgets off it.");
                  return next !== null;
                }}
                onDuplicate={duplicateSelected}
                onDelete={deleteSelected}
                onAlign={(how: Alignment) => {
                  const next = alignWidgets(body, page.id, [...selection], how, orientation);
                  if (next) commit(next);
                  else setProblem("Those widgets do not fit lined up like that.");
                }}
              />
            )}
          </div>
        </aside>
      </div>

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Panel
          title={`Page ${body.pages.indexOf(page) + 1}`}
          aside={
            <>
              <Button size="sm" variant="ghost" aria-label="Move page left" disabled={body.pages.indexOf(page) === 0} onClick={() => {
                commit(movePage(body, page.id, -1));
              }}>
                ←
              </Button>
              <Button size="sm" variant="ghost" aria-label="Move page right" disabled={body.pages.indexOf(page) === body.pages.length - 1} onClick={() => {
                commit(movePage(body, page.id, 1));
              }}>
                →
              </Button>
              <Button size="sm" variant="ghost" onClick={() => {
                const result = duplicatePage(body, page.id);
                if (result) {
                  commit(result.body);
                  changePage(result.id);
                }
              }}>
                Duplicate
              </Button>
              <Button size="sm" variant="danger" disabled={body.pages.length <= 1} onClick={() => {
                const next = removePage(body, page.id);
                if (next && window.confirm(`Delete the page “${page.name}”?`)) {
                  commit(next);
                  changePage(next.pages[0]?.id ?? "");
                }
              }}>
                Delete
              </Button>
            </>
          }
        >
          <PagePanel
            page={page}
            rowsProblem={rowsProblem}
            onRename={(name) => {
              commit(updatePage(body, page.id, (p) => ({ ...p, name })), `${page.id}:name`);
            }}
            onRows={(rows) => {
              const next = setRows(body, page.id, rows);
              setRowsProblem(next ? null : "Some widgets reach below that row. Move them up first.");
              if (next) commit(next, `${page.id}:rows`);
            }}
            onDwell={(dwell) => {
              commit(updatePage(body, page.id, (p) => ({ ...p, dwell_s: dwell })), `${page.id}:dwell`);
            }}
            onPortrait={(mode) => {
              commit(updatePage(body, page.id, mode === "custom" ? (p) => toCustomPortrait(p, narrow) : toAutoPortrait));
            }}
          />
        </Panel>
        <Panel title="Look">
          <LookPanel body={body} onChange={(change, key) => {
            commit(change(body), key);
          }} />
        </Panel>
        <Panel title="Screen care">
          <DisplayPanel body={body} onChange={(change, key) => {
            commit(change(body), key);
          }} />
        </Panel>
        <Panel title="Sharing">
          <AccessPanel
            dashboardId={dashboardId}
            body={body}
            published={published}
            link={link}
            api={api}
            pageCount={body.pages.length}
            onLink={setLink}
            onChange={(change, key) => {
              commit(change(body), key);
            }}
          />
        </Panel>
      </div>
      <p className="mt-5">
        <a
          href="/dashboards"
          className="font-mono text-[11px] uppercase tracking-[0.14em] text-ink-faint hover:text-ink"
          onClick={(event) => {
            event.preventDefault();
            navigate("/dashboards");
          }}
        >
          ← All dashboards
        </a>
      </p>
    </div>
  );
}
