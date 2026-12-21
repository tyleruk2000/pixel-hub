import { useScreens } from "../hooks/useScreens";
/** Named browser screens share published layouts, never device or dashboard credentials. */

import { useEffect, useMemo, useRef, useState } from "react";
import { ApiClient } from "../api/client";
import { Button, Field, Loading, Notice, PageHeader, Panel, Select, TextInput } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { dashboardApi } from "./api";
import type { BrowserScreen, Dashboard, DashboardSummary } from "./model";

function useDashboardApi() {
  const { refreshSession } = useApi();
  return useMemo(() => dashboardApi(new ApiClient({ onUnauthorized: refreshSession })), [refreshSession]);
}

function address(screen: BrowserScreen) {
  return `/display/dashboard/${screen.id}`;
}

function OpenScreen({ screen }: { readonly screen: BrowserScreen }) {
  return (
    <a className="label-engraved inline-flex h-8 items-center text-amber hover:underline" href={address(screen)} target="_blank" rel="noreferrer">
      Open screen <span className="ml-1" aria-hidden="true">↗</span>
    </a>
  );
}

type Refresh = { readonly onChanged: () => void };
type Selection = { readonly screen: BrowserScreen };

export function BrowserScreens({ screens, onChanged, onSelect }: Refresh & {
  readonly screens: readonly BrowserScreen[];
  readonly onSelect: (id: string) => void;
}) {
  const { id: selectedId, browsers } = useScreens();
  const onLink = useLinkHandler();
  const allScreens = browsers.resource.data ?? [];
  const [groupSnapshot, setGroupSnapshot] = useState<readonly BrowserScreen[] | null>(null);
  const [failed, setFailed] = useState("");
  const [editor, setEditor] = useState<BrowserScreen | "add" | null>(() => window.location.hash === "#add-browser" ? "add" : null);
  const [saved, setSaved] = useState("");
  const open = (edit: BrowserScreen | "add") => {
    setSaved("");
    setFailed("");
    setEditor(edit);
  };
  useEffect(() => {
    const show = () => {
      if (!groupSnapshot && window.location.hash === "#add-browser") setEditor((previous) => previous ?? "add");
    };
    window.addEventListener("hashchange", show);
    return () => { window.removeEventListener("hashchange", show); };
  }, [groupSnapshot]);
  const close = () => {
    if (window.location.hash === "#add-browser") window.history.replaceState(null, "", window.location.pathname + window.location.search);
    setEditor(null);
    setGroupSnapshot(null);
  };

  return (
    <Panel id="add-browser" title="Browser screens" className="scroll-mt-20" bodyClassName="p-0">
      <div className="flex flex-wrap items-center gap-3 px-4 py-3">
        <p className="min-w-44 flex-1 text-sm text-ink-dim">
          Give a tablet or monitor a permanent address. Change its layout here, even while the page is open.
        </p>
        {!editor && !groupSnapshot && (
          <>
            {allScreens.some((item) => item.group) && (
              <Button size="sm" onClick={() => {
                setSaved("");
                setFailed("");
                setGroupSnapshot(allScreens);
              }}>Assign group</Button>
            )}
            <Button size="sm" onClick={() => { open("add"); }}>Add browser screen</Button>
          </>
        )}
      </div>
      {saved && <div role="status" className="break-words px-4 pb-3 text-sm text-green">{saved}</div>}
      {failed && <Notice className="break-words" tone="error">{failed}</Notice>}
      {groupSnapshot && <GroupAssignment screens={groupSnapshot} onCancel={close} onDone={(message, failure) => {
        close();
        setSaved(message);
        setFailed(failure);
        onChanged();
      }} />}
      {editor && (
        <div className="border-t border-hairline bg-panel-950/60 p-4">
          <ScreenEditor
            screen={editor === "add" ? null : editor}
            onCancel={close}
            onSaved={(message) => {
              close();
              setSaved(message);
              onChanged();
            }}
          />
        </div>
      )}
      {screens.length > 0 && (
        <ul>
          {screens.map((screen) => (
            <li key={screen.id} className={`flex flex-wrap items-center gap-3 border-t border-hairline px-4 py-3 ${screen.id === selectedId ? "ring-1 ring-inset ring-amber-dim" : ""}`}>
              <div className="min-w-0 flex-auto basis-48">
                <button type="button" aria-label={`Select ${screen.name}`} className="max-w-full break-words text-left font-semibold text-ink hover:text-amber" disabled={!!editor || !!groupSnapshot} onClick={() => { onSelect(screen.id); }}>
                  {screen.name}
                </button>
                <p className="mt-1 break-words text-sm text-ink-dim">
                  {screen.group && <span className="text-ink-faint">{screen.group} · </span>}{screen.dashboard_name} · {screen.page_name}
                </p>
              </div>
              {screen.id === selectedId && <span className="label-engraved text-amber">Selected</span>}
              <a href={`/dashboards/${screen.dashboard_id}?screen=${screen.id}`} onClick={onLink} className="label-engraved inline-flex h-8 items-center text-ink-dim hover:text-amber">
                Layout
              </a>
              <OpenScreen screen={screen} />
              <Button size="sm" disabled={!!editor || !!groupSnapshot} onClick={() => { open(screen); }}>Edit</Button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function LayoutFields({ layouts, layout, board, page, setLayout, setPage }: {
  readonly layouts: readonly DashboardSummary[];
  readonly layout: string;
  readonly board: Dashboard | undefined;
  readonly page: string;
  readonly setLayout: (id: string) => void;
  readonly setPage: (id: string) => void;
}) {
  return (
    <>
      <Field label="Dashboard layout" htmlFor="browser-layout">
        <Select id="browser-layout" value={layout} onChange={(e) => { setLayout(e.target.value); setPage(""); }}>
          {layouts.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </Select>
      </Field>
      <Field label="Start page" htmlFor="browser-page">
        <Select id="browser-page" value={page} disabled={!board} onChange={(e) => { setPage(e.target.value); }}>
          <option value="">First page</option>
          {board?.pages.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </Select>
      </Field>
      <p className="text-xs leading-relaxed text-ink-dim sm:col-span-2">
        {board?.display.rotate && board.pages.length > 1 && "Pages rotate using the layout’s timing. "}
        {board?.access === "public" ? "Anyone on your network can open this layout." : "Private layouts still require access. A screen address alone does not grant it."}
      </p>
    </>
  );
}

/** The list and revisions are captured on open. Polling must never add an unreviewed screen. */
function GroupAssignment({ screens, onCancel, onDone }: {
  readonly screens: readonly BrowserScreen[];
  readonly onCancel: () => void;
  readonly onDone: (message: string, failure: string) => void;
}) {
  const api = useDashboardApi();
  const { resource: layouts } = useResource(api.list, "layouts");
  const groups = [...new Set(screens.map((item) => item.group).filter(Boolean))].sort();
  const [group, setGroup] = useState(groups[0] ?? "");
  const [layout, setLayout] = useState(screens.find((item) => item.group === group)?.dashboard_id ?? "");
  const [page, setPage] = useState("");
  const [busy, setBusy] = useState(false);
  const { resource: detail } = useResource(() => api.get(layout), layout);
  const members = screens.filter((item) => item.group === group);
  const changed = members.filter((item) => item.dashboard_id !== layout || (item.page_id ?? "") !== page);
  const board = detail.data?.dashboard;
  useUnsavedChanges(busy);

  const apply = async () => {
    setBusy(true);
    const failed: string[] = [];
    for (const item of changed) {
      try {
        await api.editScreen(item, { name: item.name, group, dashboard_id: layout, page_id: page || null });
      } catch {
        failed.push(item.name);
      }
    }
    const count = changed.length - failed.length;
    onDone(count ? `Updated ${count} ${count === 1 ? "screen" : "screens"} in ${group}.` : "",
      failed.length ? `Could not update ${failed.join(", ")}. Review the latest assignments before trying again.` : "");
  };
  return (
    <fieldset disabled={busy} className="grid min-w-0 gap-4 border-t border-hairline bg-panel-950/60 p-4 sm:grid-cols-2">
      <Field label="Screen group" htmlFor="assignment-group" className="sm:col-span-2">
        <Select id="assignment-group" value={group} onChange={(event) => { setGroup(event.target.value); }}>
          {groups.map((name) => <option key={name}>{name}</option>)}
        </Select>
      </Field>
      <p className="break-words text-sm text-ink-dim sm:col-span-2">
        Includes every browser screen in the group, even if hidden by a search.
        <span className="mt-1 block text-ink">{members.map((member) => member.name).join(", ")}</span>
      </p>
      {layouts.data && <LayoutFields layouts={layouts.data} layout={layout} board={board} page={page} setLayout={setLayout} setPage={setPage} />}
      {(layouts.error || detail.error) && <Notice tone="error">{layouts.error?.message ?? detail.error?.message}</Notice>}
      <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
        <Button variant="primary" disabled={!board || !layouts.data?.some((item) => item.id === layout) || !changed.length} busy={busy} onClick={() => { void apply(); }}>
          {changed.length ? `Update ${changed.length} ${changed.length === 1 ? "screen" : "screens"}` : "Already assigned"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
    </fieldset>
  );
}

function ScreenEditor({ screen, onSaved, onCancel }: {
  readonly screen: BrowserScreen | null;
  readonly onSaved: (message: string) => void;
  readonly onCancel: () => void;
}) {
  const api = useDashboardApi();
  const layouts = useResource(api.list, "layouts");
  const link = useLinkHandler();
  const form = useRef<HTMLDivElement>(null);
  useEffect(() => {
    form.current?.scrollIntoView({ block: "nearest" });
    form.current?.focus({ preventScroll: true });
  }, []);
  const { data, error } = layouts.resource;
  return (
    <div ref={form} tabIndex={-1} className="scroll-mt-20 outline-none">
      {error ? <Notice tone="error">{error.message}</Notice> : !data ? <Loading label="Reading layouts" /> : data.length === 0 ? (
        <p className="text-sm text-ink-dim">Start with a layout for this screen.{" "}
          <a href="/dashboards" onClick={link} className="text-amber hover:underline">Create a dashboard</a>
        </p>
      ) : <ScreenForm screen={screen} layouts={data} onSaved={onSaved} onCancel={onCancel} />}
      {(error || !data || !data.length) && <Button className="mt-3" size="sm" onClick={onCancel}>Cancel</Button>}
    </div>
  );
}

function ScreenForm({ screen, layouts, onSaved, onCancel }: {
  readonly screen: BrowserScreen | null;
  readonly layouts: readonly DashboardSummary[];
  readonly onSaved: (message: string) => void;
  readonly onCancel: () => void;
}) {
  const api = useDashboardApi();
  const { browsers } = useScreens();
  const [name, setName] = useState(screen?.name ?? "");
  const [group, setGroup] = useState(screen?.group ?? "");
  const initial = screen?.dashboard_id ?? layouts[0]?.id ?? "";
  const [layout, setLayout] = useState(initial);
  const [page, setPage] = useState(screen?.page_id ?? "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const detail = useResource(() => api.get(layout), layout);
  const board = detail.resource.data?.dashboard;
  const dirty = name !== (screen?.name ?? "") || group !== (screen?.group ?? "") || layout !== initial || page !== (screen?.page_id ?? "");
  useUnsavedChanges(dirty || busy);

  const save = async (remove = false) => {
    setBusy(true);
    setError("");
    try {
      if (remove && screen) {
        await api.removeScreen(screen);
        onSaved(`Removed ${screen.name}. The layout is still available in Dashboards.`);
      } else {
        const assignment = { name: name.trim(), group: group.trim(), dashboard_id: layout, page_id: page || null };
        const next = screen ? await api.editScreen(screen, assignment) : await api.addScreen(assignment);
        onSaved(`${next.name} opens ${next.dashboard_name} · ${next.page_name}.`);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };
  return (
    <form onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <fieldset className="grid min-w-0 gap-4 sm:grid-cols-2" disabled={busy}>
        <Field label="Screen name" htmlFor="browser-name">
          <TextInput id="browser-name" required maxLength={60} value={name} placeholder="Kitchen tablet" onChange={(e) => { setName(e.target.value); }} />
        </Field>
        <Field label="Group (optional)" htmlFor="browser-group">
          <TextInput id="browser-group" list="browser-groups" maxLength={40} value={group} placeholder="Downstairs" onChange={(e) => { setGroup(e.target.value); }} />
          <datalist id="browser-groups">
            {[...new Set(browsers.resource.data?.map((item) => item.group).filter(Boolean))].map((item) => <option key={item}>{item}</option>)}
          </datalist>
        </Field>
        <LayoutFields layouts={layouts} layout={layout} board={board} page={page} setLayout={setLayout} setPage={setPage} />
        {(error || detail.resource.error) && <Notice tone="error" className="sm:col-span-2">{error || detail.resource.error?.message}</Notice>}
        <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
          <Button type="submit" variant="primary" busy={busy} disabled={!board || !name.trim() || (!!screen && !dirty)}>{screen ? "Save screen" : "Create screen"}</Button>
          <Button variant="ghost" onClick={onCancel}>Cancel</Button>
          {screen && <Button className="sm:ml-auto" size="sm" variant="danger" onClick={() => {
            if (window.confirm(`Remove “${screen.name}”? Its address will stop working. The dashboard layout will remain.`)) void save(true);
          }}>Remove screen</Button>}
        </div>
      </fieldset>
    </form>
  );
}

export function BrowserOverview({ screen, onChanged }: Refresh & Selection) {
  useEffect(() => { document.title = `${screen.name} · Overview · PixelHub`; }, [screen.name]);
  const params = new URLSearchParams({ screen: screen.id });
  if (screen.page_id) params.set("page", screen.page_id);
  const layoutPath = `/dashboards/${screen.dashboard_id}?${params.toString()}`;
  const link = useLinkHandler();
  const [editing, setEditing] = useState<BrowserScreen | null>(null);
  const [message, setMessage] = useState("");
  const api = useDashboardApi();
  const { resource } = useResource(() => api.get(screen.dashboard_id), screen.dashboard_id, 15000);
  const layout = resource.data?.dashboard;
  const pages = layout?.pages ?? [];
  const index = Math.max(0, pages.findIndex((p) => p.id === screen.page_id));
  const next = layout?.display.rotate && pages.length > 1 ? pages[(index + 1) % pages.length] : null;

  return (
    <>
      <PageHeader title={screen.name} kicker={screen.group ? `Browser · ${screen.group}` : "Browser screen"}>
        <a href={layoutPath + "&tab=apps"} onClick={link} className="inline-flex min-h-10 items-center text-sm text-amber hover:underline">Add apps to layout</a>
        <OpenScreen screen={screen} />
      </PageHeader>
      <div className="grid min-w-0 gap-4 lg:grid-cols-3">
        <Panel title="Layout preview" className="lg:col-span-2" bodyClassName="p-0">
          <div className="relative aspect-video overflow-hidden bg-black">
            <iframe title={`Preview of ${screen.name}`} src={address(screen)}
              className="pointer-events-none absolute inset-0 size-full origin-top-left border-none max-sm:h-[200%] max-sm:w-[200%] max-sm:scale-50" tabIndex={-1} inert />
          </div>
          <p className="border-t border-hairline p-3 text-xs text-ink-faint">Preview in this browser. Other browsers can change pages independently.</p>
        </Panel>
        <Panel title="Assignment">
          <h2 className="break-words text-lg font-semibold text-ink">{screen.dashboard_name}</h2>
          <dl className="my-4 grid gap-3 text-sm text-ink-dim">
            <div><dt className="label-engraved text-ink-faint">Starts on</dt><dd className="mt-1 break-words">{screen.page_name}</dd></div>
            {layout && <div><dt className="label-engraved text-ink-faint">Then</dt><dd className="mt-1 break-words">{next ? `${next.name} after ${pages[index]?.dwell_s ?? layout.display.dwell_s}s` : "Stays on this page until changed"}</dd></div>}
          </dl>
          {resource.error && <Notice tone="error">{resource.error.message}</Notice>}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" onClick={() => { setEditing(screen); setMessage(""); }} disabled={!!editing}>Edit screen</Button>
            <a href={layoutPath} onClick={link} className="label-engraved text-amber hover:underline">Edit layout</a>
          </div>
          <p className="mt-4 text-xs leading-relaxed text-ink-faint">Editing this screen changes its assignment. Publishing the layout updates every screen that uses it.</p>
        </Panel>
        {message && <Notice tone="ok" className="break-words lg:col-span-3">{message}</Notice>}
        {editing && <Panel title="Edit browser screen" className="lg:col-span-3">
          <ScreenEditor screen={editing} onCancel={() => { setEditing(null); }} onSaved={(note) => {
            setEditing(null);
            setMessage(note);
            onChanged();
          }} />
        </Panel>}
      </div>
    </>
  );
}
