/**
 * The dashboard designer: a live canvas at a real screen's resolution, the widget palette,
 * the inspector, pages, undo/redo, autosaved drafts and explicit publishing.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { AppInfo } from "../api/types";
import { ApiClient } from "../api/client";
import { Button, Loading, Notice, PageHeader, Panel } from "../components/ui";
import { dashboardApi, type DashboardApi } from "../dashboard/api";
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
  reorderWidget,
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
import { ArrangePage, PageOverview, WidgetOrder } from "./dashboards/EditorNavigation";
import { Inspector } from "./dashboards/Inspector";
import { Palette } from "./dashboards/Palette";
import { AccessPanel, DisplayPanel, LookPanel, PagePanel } from "./dashboards/SettingsPanels";
import "../dashboard/dashboard.css";
import "./dashboards/editor.css";

type SaveState = "saved" | "unsaved" | "saving" | "published" | "error";
type WriteAction = "publish" | "discard";
const AUTOSAVE_MS = 1200;

interface DraftRevision {
  readonly published: DashboardBody;
  readonly saved: DashboardBody | null;
  readonly failed?: DashboardBody;
}

// Finish the old editor's last write before reopening the same dashboard.
const departingDrafts = new Map<string, { readonly body: DashboardBody; readonly saved: Promise<boolean> }>();

function same(a: DashboardBody, b: DashboardBody): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

function persistDraft(api: DashboardApi, id: string, body: DashboardBody, published: DashboardBody) {
  return same(body, published) ? api.discardDraft(id) : api.saveDraft(id, body);
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.isContentEditable || Boolean(target.closest("input, textarea, select")));
}

export function DashboardEditorPage({ dashboardId }: { readonly dashboardId: string }) {
  const { api: mainApi, refreshSession } = useApi();
  const api = useMemo(() => dashboardApi(new ApiClient({ onUnauthorized: refreshSession })), [refreshSession]);
  const [history, setHistory] = useState<History<DashboardBody> | null>(null);
  const [published, setPublished] = useState<DashboardBody | null>(null);
  const [initialSaved, setInitialSaved] = useState<DashboardBody | null>(null);
  const [link, setLink] = useState<DashboardLink | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draftNote, setDraftNote] = useState<string | null>(null);
  const [catalogue, setCatalogue] = useState<readonly AppInfo[]>([]);
  const [catalogueError, setCatalogueError] = useState(false);

  useEffect(() => {
    let mounted = true;
    const departing = departingDrafts.get(dashboardId);
    const load = async () => {
      try {
        const recovered = departing && !(await departing.saved) ? departing.body : null;
        const detail = await api.get(dashboardId);
        if (!mounted) return;
        const body = bodyOf(detail.dashboard);
        const saved = detail.draft ?? body;
        setPublished(body);
        setInitialSaved(saved);
        setLink(detail.link);
        setHistory(start(recovered ?? saved));
        if (recovered) {
          if (departingDrafts.get(dashboardId) === departing) departingDrafts.delete(dashboardId);
          setDraftNote("Changes from your previous visit are back in the editor. Saving them again.");
        } else if (detail.draft && detail.draft_saved_at) {
          setDraftNote(`Unpublished changes from ${new Date(detail.draft_saved_at).toLocaleString()}.`);
        }
      } catch (error) {
        if (mounted) setLoadError(message(error));
      }
    };
    void load();
    mainApi.apps().then(
      (list) => {
        if (mounted) { setCatalogue(list); setCatalogueError(false); }
      },
      () => { if (mounted) setCatalogueError(true); },
    );
    return () => { mounted = false; };
  }, [api, mainApi, dashboardId]);

  if (loadError) {
    return (
      <>
        <PageHeader kicker="Dashboard" title="Not found" />
        <Notice tone="error">{loadError}</Notice>
      </>
    );
  }
  if (!history || !published || !initialSaved) return <Loading label="Opening the dashboard" />;
  return (
    <Editor
      dashboardId={dashboardId}
      api={api}
      history={history}
      setHistory={setHistory}
      published={published}
      setPublished={setPublished}
      initialSaved={initialSaved}
      link={link}
      setLink={setLink}
      catalogue={catalogue}
      catalogueError={catalogueError}
      draftNote={draftNote}
    />
  );
}

interface EditorProps {
  readonly dashboardId: string;
  readonly api: DashboardApi;
  readonly history: History<DashboardBody>;
  readonly setHistory: (update: (h: History<DashboardBody> | null) => History<DashboardBody> | null) => void;
  readonly published: DashboardBody;
  readonly setPublished: (body: DashboardBody) => void;
  readonly initialSaved: DashboardBody;
  readonly link: DashboardLink | null;
  readonly setLink: (link: DashboardLink | null) => void;
  readonly catalogue: readonly AppInfo[];
  readonly catalogueError: boolean;
  readonly draftNote: string | null;
}

function Editor({ dashboardId, api, history, setHistory, published, setPublished, initialSaved, link, setLink, catalogue, catalogueError, draftNote }: EditorProps) {
  const body = history.present;
  useEffect(() => { document.title = `${body.name} · Designer · PixelHub`; }, [body.name]);
  const [pageId, setPageId] = useState(() => {
    const start = new URLSearchParams(window.location.search).get("page");
    return body.pages.find(page => page.id === start)?.id ?? body.pages[0]?.id ?? "p1";
  });
  const [overviewOpen, setOverviewOpen] = useState(false);
  const [screen, setScreen] = useState<Screen>(DEFAULT_SCREEN);
  const [selection, setSelection] = useState<ReadonlySet<string>>(new Set());
  const [multi, setMulti] = useState(false);
  const [tab, setTab] = useState<"add" | "apps" | "widget">(() => new URLSearchParams(window.location.search).get("tab") === "apps" ? "apps" : "add");
  const [save, setSave] = useState<SaveState>(same(body, published) ? "published" : "saved");
  const [writeAction, setWriteAction] = useState<WriteAction | null>(null);
  const [draft, setDraft] = useState<DraftRevision>({ published, saved: initialSaved });
  const [problem, setProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState(draftNote ? { text: draftNote, body } : null);
  const [rowsProblem, setRowsProblem] = useState<string | null>(null);
  const clipboard = useRef<Widget[]>([]);
  const overviewButton = useRef<HTMLButtonElement>(null);
  const screenLinks = useRef<HTMLDivElement>(null);
  const draftTimer = useRef<number | undefined>(undefined);
  const activeWrite = useRef<Promise<DashboardBody | null> | null>(null);
  const serverRevision = useRef(draft);
  const latestBody = useRef(body);
  const orientation: Orientation = screenOrientation(screen);
  const narrow = screen.width < NARROW_PX;
  const page = findPage(body, pageId) ?? body.pages[0];
  const apps = useMemo(() => catalogue.filter((a) => a.enabled).map((a) => ({ id: a.id, name: a.manifest.name })), [catalogue]);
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

  const recordRevision = useCallback((revision: DraftRevision) => {
    serverRevision.current = revision;
    setDraft(revision);
  }, []);

  useLayoutEffect(() => {
    latestBody.current = body;
  }, [body]);

  useEffect(() => () => {
    window.clearTimeout(draftTimer.current);
    const target = latestBody.current;
    const pending = activeWrite.current;
    const saved = serverRevision.current.saved;
    if (!pending && saved && same(target, saved)) return;

    const flush = async () => {
      if (await pending === target) return true;
      const revision = serverRevision.current;
      if (revision.saved && same(target, revision.saved)) return true;
      await persistDraft(api, dashboardId, target, revision.published);
      return true;
    };
    const departing = { body: target, saved: flush().catch(() => false) };
    departingDrafts.set(dashboardId, departing);
    void departing.saved.then((ok) => {
      if (ok && departingDrafts.get(dashboardId) === departing) departingDrafts.delete(dashboardId);
    });
  }, [api, dashboardId]);

  const pendingChanges = Boolean(writeAction) || save === "saving" || !draft.saved || !same(body, draft.saved);
  useEffect(() => {
    if (!pendingChanges) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => { window.removeEventListener("beforeunload", warn); };
  }, [pendingChanges]);

  // Recheck the latest edit when each write settles, including an undo to an earlier snapshot.
  useEffect(() => {
    if (writeAction || activeWrite.current || body === draft.failed || (draft.saved && same(body, draft.saved))) return;
    setSave("unsaved");
    const id = window.setTimeout(() => {
      setSave("saving");
      const matchesPublished = same(body, published);
      const writing = persistDraft(api, dashboardId, body, published).then(
        () => {
          recordRevision({ published, saved: body });
          setSave(matchesPublished ? "published" : "saved");
          return null;
        },
        (error: unknown) => {
          recordRevision({ published, saved: null, failed: body });
          setSave("error");
          setProblem(message(error));
          return null;
        },
      ).finally(() => {
        if (activeWrite.current === writing) activeWrite.current = null;
      });
      activeWrite.current = writing;
    }, AUTOSAVE_MS);
    draftTimer.current = id;
    return () => {
      window.clearTimeout(id);
    };
  }, [body, published, writeAction, draft, api, dashboardId, recordRevision]);

  const writeDashboard = (action: WriteAction) => {
    if (action === "discard" && !window.confirm("Discard the unpublished changes and go back to the published dashboard?")) return;
    window.clearTimeout(draftTimer.current);
    setWriteAction(action);
    setProblem(null);
    // A delayed draft request must reach the server before publishing or discarding it.
    const writing = Promise.resolve(activeWrite.current).then(() => action === "publish"
      ? api.publish(dashboardId, body)
      : api.discardDraft(dashboardId)
    ).then((detail) => {
      const next = bodyOf(detail.dashboard);
      if (action === "publish") {
        // The server fills defaults on publish. Match that published snapshot in history
        // while preserving any edits made since the request started.
        const canonical = (entry: DashboardBody) => entry === body ? next : entry;
        setHistory((h) => h ? {
          ...h,
          present: canonical(h.present),
          past: h.past.map(canonical),
          future: h.future.map(canonical),
        } : h);
        setNotice({ text: "Published. Screens showing this dashboard have it now.", body: next });
      } else {
        setHistory((h) => h?.present === body ? start(next) : h);
        setNotice(null);
      }
      recordRevision({ published: next, saved: next });
      setPublished(next);
      setSave("published");
      setProblem(null);
      return body;
    }, (error: unknown) => {
      setSave("error");
      setProblem(message(error));
      return null;
    }).finally(() => {
      if (activeWrite.current === writing) activeWrite.current = null;
      setWriteAction(null);
    });
    activeWrite.current = writing;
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

  const add = (spec: WidgetSpec, cell?: Pick<Rect, "x" | "y">) => {
    if (!page) return;
    if (spec.binding.kind === "fixed" && !spec.binding.app.startsWith("@") && !installed.has(spec.binding.app)) return;
    const result = addWidget(body, page.id, {
      type: spec.type,
      app: defaultApp(spec, apps.map((a) => a.id)),
      options: spec.defaults,
      size: spec.size,
    }, cell ? { ...cell, orientation, narrow } : undefined);
    if ("error" in result) {
      setProblem(result.error);
      return;
    }
    commit(result.body);
    setSelection(new Set([result.id]));
    setTab("widget");
  };

  const selected = page ? page.widgets.filter((w) => selection.has(w.id)) : [];
  const currentSelection = selected.length === selection.size ? selection : new Set(selected.map((w) => w.id));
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
        select(page.widgets.map((w) => w.id), false);
      } else if (event.key === "Escape") {
        setMulti(false);
        setSelection(new Set());
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  });

  if (!page) return null;
  const rects = editLayout(page, orientation, narrow);
  const columns = orientation === "landscape" ? 12 : 6;
  const saveStatus = writeAction ? "saving"
    : save === "unsaved" && draft.saved && same(body, draft.saved) ? (same(body, published) ? "published" : "saved")
    : save;
  const saveText = {
    saved: "Draft saved",
    unsaved: "Unsaved edits",
    saving: "Saving…",
    published: "Published",
    error: "Not saved",
  }[saveStatus];

  const changePage = (id: string) => {
    setMulti(false);
    setPageId(id);
    setSelection(new Set());
    setRowsProblem(null);
  };

  return (
    <div className="dash-editor">
      <PageHeader kicker="Dashboard" title={body.name}>
        <span role="status" className={`font-mono text-[11px] uppercase tracking-[0.12em] ${saveStatus === "error" ? "text-red" : saveStatus === "published" ? "text-green" : "text-ink-faint"}`}>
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
          <Button size="sm" variant="ghost" onClick={() => { writeDashboard("discard"); }} busy={writeAction === "discard"} disabled={writeAction === "publish"}>
            Discard changes
          </Button>
        )}
        <Button variant="primary" busy={writeAction === "publish"} disabled={writeAction === "discard" || same(body, published)} onClick={() => { writeDashboard("publish"); }}>
          Publish
        </Button>
      </PageHeader>
      {notice && notice.body === body && (
        <Notice tone={notice.text.startsWith("Published") ? "ok" : "info"} className="mb-3">
          {notice.text}
        </Notice>
      )}
      {problem && (
        <Notice tone="error" className="mb-3">
          {problem}
          {draft.failed === body && !writeAction && (
            <Button size="sm" className="ml-2" onClick={() => {
              setProblem(null);
              recordRevision({ published, saved: null });
            }}>Retry save</Button>
          )}
        </Notice>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        <nav aria-label="Pages" className="flex min-w-0 flex-wrap items-center gap-1">
          {body.pages.map((p) => (
            <button
              key={p.id}
              type="button"
              aria-current={p.id === page.id ? "page" : undefined}
              onClick={() => {
                changePage(p.id);
              }}
              className={`h-8 min-w-0 max-w-full truncate rounded-xs border px-3 text-sm ${p.id === page.id ? "border-amber-dim bg-panel-800 text-amber" : "border-hairline text-ink-dim hover:text-ink"}`}
            >
              {p.name}
            </button>
          ))}
          <Button size="sm" variant="ghost" onClick={() => {
            const result = addPage(body, `Page ${body.pages.length + 1}`);
            if (!result) setProblem("A dashboard has at most 12 pages.");
            else {
              commit(result.body);
              changePage(result.id);
            }
          }}>
            Add page
          </Button>
          <button
            ref={overviewButton}
            type="button"
            aria-expanded={overviewOpen}
            aria-controls="ed-page-overview"
            onClick={() => {
              setOverviewOpen((open) => !open);
            }}
            className={`h-8 rounded-xs border px-2.5 font-mono text-[10.5px] uppercase tracking-[0.10em] ${overviewOpen ? "border-amber-dim bg-panel-800 text-amber" : "border-hairline text-ink-dim hover:text-ink"}`}
          >
            Page overview
          </button>
        </nav>
        <div className="flex flex-wrap items-center gap-1">
          <Button
            size="sm"
            variant={body.display.rotate ? "primary" : "default"}
            aria-pressed={body.display.rotate}
            title="Cycle through pages on the published dashboard"
            onClick={() => {
              commit({ ...body, display: { ...body.display, rotate: !body.display.rotate } });
            }}
          >
            Rotate pages
          </Button>
          <Button size="sm" onClick={() => {
            screenLinks.current?.scrollIntoView({ block: "start" });
            screenLinks.current?.focus({ preventScroll: true });
          }}>
            Screen links
          </Button>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-1 sm:gap-2 xl:ml-auto">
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
                className={`h-8 border px-2 font-mono text-[10.5px] uppercase tracking-[0.12em] first:rounded-l-xs last:rounded-r-xs sm:px-3 ${orientation === o ? "border-amber-dim bg-panel-800 text-amber" : "border-hairline text-ink-dim"}`}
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
            className="h-8 max-w-[194px] rounded-xs border border-hairline bg-panel-950 px-2 font-mono text-[11px] text-ink-dim sm:max-w-none sm:text-xs"
          >
            {SCREENS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {overviewOpen && (
        <PageOverview
          pages={body.pages}
          currentPage={page.id}
          orientation={orientation}
          narrow={narrow}
          onOpen={(id) => {
            changePage(id);
            setOverviewOpen(false);
            overviewButton.current?.focus();
          }}
        />
      )}

      {orientation === "portrait" && (
        <p className="mb-2 text-xs text-ink-faint">
          {page.portrait === "auto"
            ? "Upright, this page is arranged automatically from the landscape layout. Edit it to make your own arrangement."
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
          {page.widgets.length > 1 && (
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <ArrangePage page={page} orientation={orientation} narrow={narrow}
                onApply={(next) => { commit(updatePage(body, page.id, () => next)); }} />
              <Button size="sm" variant={multi ? "primary" : "default"} aria-pressed={multi}
                onClick={() => { setMulti(!multi); }}>Multi-select</Button>
              <Button size="sm" variant="ghost" onClick={() => { select(page.widgets.map((widget) => widget.id), false); }}>Select all</Button>
              {selected.length > 0 && <Button size="sm" variant="ghost" onClick={() => {
                setMulti(false);
                select([], false);
              }}>Clear selection</Button>}
              {multi && <p className="basis-full text-xs text-ink-dim">Tap a widget to add it to the selection or remove it.</p>}
            </div>
          )}
          <WidgetOrder
            apps={apps}
            page={page}
            rects={rects}
            selection={selection}
            onChoose={(id) => {
              select([id], multi);
            }}
            onMove={(id, direction) => {
              const next = reorderWidget(body, page.id, id, direction, orientation, narrow);
              if (next) commit(next);
              else setProblem("These widgets do not fit in that order. Make room or change their sizes first.");
            }}
          />
          <EditorCanvas
            apps={apps}
            body={body}
            pageId={page.id}
            orientation={orientation}
            screen={screen}
            snapshot={snapshot}
            env={env}
            selection={currentSelection}
            multi={multi}
            onSelect={select}
            onCommit={(next) => {
              commit(next);
            }}
            onPaletteDrop={add}
            maxHeight={orientation === "portrait" ? 720 : 620}
          />
          <p className="ed-keyboard-help mt-2 text-xs text-ink-faint">
            Drag from Add widget to place a tile. Drag a tile to move it or drag its corner to resize. Shift-click selects several. Ctrl+Z undoes; Ctrl+C, Ctrl+V and Ctrl+D copy, paste and duplicate; Delete removes.
          </p>
        </div>
        <aside className="surface rounded-sm lg:sticky lg:top-16" aria-label="Widgets">
          <div role="tablist" className="flex border-b border-hairline">
            {(["add", "apps", "widget"] as const).map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                aria-selected={tab === t}
                onClick={() => {
                  setTab(t);
                }}
                className={`min-h-11 flex-1 font-mono text-[11px] uppercase tracking-[0.07em] ${tab === t ? "border-b-2 border-amber text-amber" : "text-ink-faint hover:text-ink-dim"}`}
              >
                {t === "add" ? "Add widget" : t === "apps" ? `Apps (${catalogue.length})` : selected.length > 1 ? `${selected.length} selected` : "Widget"}
              </button>
            ))}
          </div>
          <div key={tab} className="max-h-[70vh] overflow-y-auto p-3">
            {catalogueError && <Notice tone="error">Could not load applications. Reload to try again.</Notice>}
            {tab !== "widget" ? (
              <Palette catalogue={catalogue} appsOnly={tab === "apps"} installed={installed} onAdd={add} />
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
                  const next = alignWidgets(body, page.id, [...currentSelection], how, orientation, narrow);
                  if (next) commit(next);
                  else setProblem("That alignment overlaps another widget or goes off the page. Move the widgets apart first.");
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
        <div ref={screenLinks} tabIndex={-1} className="min-w-0 scroll-mt-16">
          <Panel title="Screen links" className="h-full">
            <AccessPanel
              dashboardId={dashboardId}
              body={body}
              published={published}
              link={link}
              api={api}
              onLink={setLink}
              onChange={(change, key) => {
                commit(change(body), key);
              }}
            />
          </Panel>
        </div>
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
