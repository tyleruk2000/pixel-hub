import { useEffect, useState, type ReactNode } from "react";
import type { DisplayTarget } from "../api/types";
import { useApi } from "../hooks/useApi";
import { navigate } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { ScreensContext, useScreens, type Screen } from "../hooks/useScreens";
import { confirmDiscard } from "../hooks/useUnsavedChanges";
import { emulatorPath } from "../lib/devices";
import type { Route } from "../lib/routes";
import { Button, Loading, Notice } from "./ui";

const KEY = "pixelhub.selectedScreen";

function remembered() {
  try { return sessionStorage.getItem(KEY) || "main"; } catch { return "main"; }
}

export function ScreenProvider({ route, children }: {
  readonly route: Extract<Route, { page: "manage" }>;
  readonly children: ReactNode;
}) {
  const { api } = useApi();
  const [choice, setChoice] = useState(remembered);
  const explicit = new URLSearchParams(window.location.search).get("screen");
  const id = route.target ?? (route.section === "displays" ? "main" : explicit || choice);
  const targets = useResource(() => api.targets(), "screens", 5000);
  const browsers = useResource(() => api.browserScreens(), "browser-screens", 15000);
  const { reload } = targets;
  const selected = targets.resource.data?.find((t) => t.id === id) ?? browsers.resource.data?.find((t) => t.id === id);

  // Detail links select their own screen before children can issue a request.
  if (choice !== id) setChoice(id);
  useEffect(() => {
    try { sessionStorage.setItem(KEY, id); } catch { /* Storage may be disabled. */ }
  }, [id]);
  useEffect(() => {
    if (route.target) reload();
  }, [route.target, reload]);

  const choose = (next: string) => {
    if (route.target || route.section === "displays") {
      if (next.startsWith("br_")) {
        navigate(`/?screen=${next}`);
      } else navigate(`/devices/${next}`);
    } else if (confirmDiscard()) {
      if (explicit) {
        const url = new URL(window.location.href);
        url.searchParams.set("screen", next);
        window.history.replaceState(null, "", url);
      }
      setChoice(next);
    }
  };
  const updated = (target: DisplayTarget) => {
    const data = targets.resource.data ?? [];
    targets.set(data.some((t) => t.id === target.id) ? data.map((t) => t.id === target.id ? target : t) : [...data, target]);
    reload();
  };
  return <ScreensContext value={{ selected, id, choose, targets, browsers, updated }}>{children}</ScreensContext>;
}

export function ScreenPicker() {
  const { id, selected, choose, targets, browsers } = useScreens();
  const items: Screen[] = [...(targets.resource.data ?? []), ...(browsers.resource.data ?? [])];
  const preview = selected?.kind === "browser" ? `/display/dashboard/${id}` : id === "main" ? "/display/matrix" : emulatorPath(id);
  return (
    <div className="flex min-w-0 flex-1 items-center gap-3 sm:justify-end">
      <label className="flex min-w-0 flex-1 items-center gap-3 sm:max-w-sm">
        <span className="label-engraved hidden text-ink-faint sm:inline">Screen</span>
        <select aria-label="Selected screen" value={id} onChange={(event) => { choose(event.target.value); }}
          className="h-10 min-w-0 flex-1 truncate rounded-xs border border-amber-dim/60 bg-panel-850 px-2 text-sm font-medium text-amber focus:border-amber">
          {!selected && <option value={id}>{items.length ? "Screen unavailable" : "Loading screens…"}</option>}
          {(["main", "device", "virtual", "browser"] as const).map((kind) => {
            const group = items.filter((item) => item.kind === kind);
            return group.length > 0 && <optgroup key={kind} label={{main:"Main output",device:"Physical displays",virtual:"Virtual displays",browser:"Browser dashboards"}[kind]}>
              {group.map((item) => <option key={item.id} value={item.id}>
                {item.name}{item.group && ` · ${item.group}`}{group.some((other) => other.id !== item.id && other.name === item.name && other.group === item.group) && ` · ${item.id.slice(-6)}`}
              </option>)}
            </optgroup>;
          })}
        </select>
      </label>
      {selected && <a href={preview} target="_blank" rel="noreferrer" className="label-engraved hidden shrink-0 text-ink-dim hover:text-ink sm:inline">
        {id === "main" ? "Preview main" : "Preview"} ↗
      </a>}
    </div>
  );
}

export function ScreenUnavailable() {
  const { id, browsers, targets, choose } = useScreens();
  const { resource, reload } = id.startsWith("br_") ? browsers : targets;
  if (resource.status === "loading") return <Loading label="Loading screens" />;
  return <Notice tone="warn">
    {resource.error ? "Could not load this screen." : "This screen is no longer available. Select another screen to continue."}
    <div className="mt-3 flex gap-2">
      <Button onClick={reload}>Try again</Button>
      {id !== "main" && <Button onClick={() => { choose("main"); }}>Select main display</Button>}
    </div>
  </Notice>;
}
