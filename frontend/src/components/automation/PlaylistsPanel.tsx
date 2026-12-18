import { useState, type Dispatch } from "react";
import type { AppInfo, AutomationSettings, SchedulerStatus } from "../../api/types";
import { errorIndices, errorsUnder, MAX_PLAYLISTS, playlistUsers, type Action } from "../../lib/automation/form";
import { useScreens } from "../../hooks/useScreens";
import { usesPlaylist } from "./devicePlan";
import { formatDuration } from "../../lib/format";
import { addItem, cycleSeconds, moveItem, removeItem, setDuration } from "../../lib/playlist";
import { AppGlyph } from "../icons";
import { Button, Field, Panel, Select, TextInput } from "../ui";
import { NumberField } from "./controls";

const MAX_ITEMS = 50;

/** Named playlists: pick one, rename it, set times, reorder its apps. */
export function PlaylistsPanel({
  settings,
  dispatch,
  apps,
  errors,
  status,
}: {
  readonly settings: AutomationSettings;
  readonly dispatch: Dispatch<Action>;
  readonly apps: readonly AppInfo[];
  readonly errors: Readonly<Record<string, string>>;
  readonly status: SchedulerStatus;
}) {
  const [selected, setSelected] = useState(0);
  const [adding, setAdding] = useState(apps[0]?.id ?? "");
  const index = Math.min(selected, settings.playlists.length - 1);
  const playlist = settings.playlists[index];
  const byId = new Map(apps.map((a) => [a.id, a]));
  const flagged = errorIndices(errors, "playlists");

  const create = () => {
    const taken = new Set(settings.playlists.map((p) => p.name));
    let n = settings.playlists.length + 1;
    while (taken.has(`Playlist ${n}`)) n++;
    dispatch({ type: "playlist.add", name: `Playlist ${n}` });
    setSelected(settings.playlists.length);
  };

  return (
    <Panel
      title="Playlists"
      id="playlists"
      className="scroll-mt-20"
      bodyClassName="p-0"
      aside={
        <>
          <a href="#schedule" aria-label="Back to schedule" className="px-1.5 py-2 font-mono text-[10.5px] uppercase tracking-wider text-ink-dim hover:text-ink">Schedule ↑</a>
          <Button size="sm" disabled={settings.playlists.length >= MAX_PLAYLISTS} onClick={create}>
            + New
          </Button>
        </>
      }
    >
      <p className="px-4 pt-3 text-sm leading-relaxed text-ink-dim">
        Shared across screens. Editing a playlist changes it everywhere it’s used.
      </p>
      <div role="tablist" aria-label="Playlists" className="flex gap-1 overflow-x-auto border-b border-hairline px-3 py-2">
        {settings.playlists.map((p, i) => {
          const live = status.playlist === p.id;
          return (
            <button
              key={p.id}
              type="button"
              role="tab"
              aria-selected={i === index}
              onClick={() => { setSelected(i); }}
              className={`inline-flex h-8 shrink-0 items-center gap-2 rounded-xs border px-3 font-mono text-[11px] uppercase tracking-[0.1em] transition-colors ${
                i === index ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-800 text-ink-dim hover:text-ink"
              } ${flagged.has(i) ? "border-red/70" : ""}`}
            >
              {live && <span aria-label="on screen" className="size-1.5 bg-green shadow-[0_0_6px_var(--color-green)]" />}
              {p.name || "Untitled"}
              <span className="text-ink-faint">{p.items.length}</span>
            </button>
          );
        })}
      </div>
      {playlist ? (
        <PlaylistEditor key={playlist.id} {...{ settings, dispatch, index, byId, apps, errors: errorsUnder(errors, `playlists.${index}.`), status, adding, setAdding }} />
      ) : (
        <p className="px-4 py-5 text-sm text-ink-faint">No playlists. Create one to rotate apps on a schedule.</p>
      )}
    </Panel>
  );
}

function PlaylistEditor({
  settings,
  dispatch,
  index,
  byId,
  apps,
  errors,
  status,
  adding,
  setAdding,
}: {
  readonly settings: AutomationSettings;
  readonly dispatch: Dispatch<Action>;
  readonly index: number;
  readonly byId: ReadonlyMap<string, AppInfo>;
  readonly apps: readonly AppInfo[];
  readonly errors: Readonly<Record<string, string>>;
  readonly status: SchedulerStatus;
  readonly adding: string;
  readonly setAdding: (app: string) => void;
}) {
  const { targets } = useScreens();
  const playlist = settings.playlists[index];
  if (!playlist) return null;
  const screens = (targets.resource.data ?? []).filter((t) => usesPlaylist(t.assignment, playlist.id));
  const users = [...playlistUsers(settings, playlist.id), ...screens.map((t) => t.name)];
  const items = playlist.items;
  const update = (patch: Extract<Action, { type: "playlist.update" }>["patch"]) => {
    dispatch({ type: "playlist.update", index, patch });
  };
  const playable = items.filter((item) => {
    const app = byId.get(item.app);
    return app?.enabled && app.renderable;
  });
  const live = status.playlist === playlist.id;

  return (
    <div>
      <div className="grid gap-3 px-4 pt-4 sm:grid-cols-[minmax(0,1fr)_10rem]">
        <Field label="Name" htmlFor={`pl-${index}-name`} error={errors.name}>
          <TextInput id={`pl-${index}-name`} value={playlist.name} maxLength={40} invalid={Boolean(errors.name)} onChange={(e) => { update({ name: e.target.value }); }} />
        </Field>
        <NumberField id={`pl-${index}-dwell`} label="Default time" unit="s" min={5} max={86400} value={playlist.default_dwell_s} error={errors.default_dwell_s} onChange={(default_dwell_s) => { update({ default_dwell_s }); }} />
      </div>
      <p className="wrap-anywhere px-4 pt-2 pb-3 font-mono text-[10.5px] uppercase tracking-[0.1em] text-ink-faint">
        Main display cycle {formatDuration(cycleSeconds(playable, playlist.default_dwell_s))} · {users.length ? `used by ${users.join(", ")}` : "available to add to a rule"}
      </p>
      {items.length === 0 ? (
        <p className="border-t border-hairline px-4 py-5 text-sm text-ink-faint">Empty. Add apps below; a playlist with nothing available is skipped.</p>
      ) : (
        <ol className="divide-y divide-hairline border-t border-hairline">
          {items.map((item, i) => {
            const app = byId.get(item.app);
            const current = live && status.playlist_index === i;
            const error = errors[`items.${i}.duration_s`] ?? errors[`items.${i}.app`];
            return (
              <li key={`${item.app}-${i}`} className={`flex flex-wrap items-center gap-3 px-4 py-2.5 ${current ? "bg-panel-850" : ""}`}>
                <span className="w-4 font-mono text-xs text-ink-faint tabular-nums">{i + 1}</span>
                <AppGlyph icon={app?.manifest.icon ?? "app"} art={app?.manifest.icon_art} lit={app?.enabled ?? false} className="size-7 shrink-0" />
                <div className="min-w-[7rem] flex-1">
                  <p className="truncate text-sm text-ink">{app?.manifest.name ?? item.app}</p>
                  <p className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-faint">
                    {current ? <span className="text-green">On screen</span> : !app ? "Not installed" : !app.enabled ? "Disabled · skipped" : app.renderable ? "Ready" : "Doesn’t fit main display"}
                  </p>
                </div>
                <label className="flex items-center gap-1">
                  <span className="sr-only">Seconds for {app?.manifest.name ?? item.app}</span>
                  <input
                    inputMode="numeric"
                    placeholder={String(playlist.default_dwell_s)}
                    value={item.duration_s ?? ""}
                    aria-invalid={error ? true : undefined}
                    title={error}
                    onChange={(e) => {
                      const text = e.target.value.replace(/\D/g, "");
                      update({ items: setDuration(items, i, text ? Number(text) : null) });
                    }}
                    className="h-8 w-16 rounded-xs border border-hairline bg-panel-950 px-2 text-right font-mono text-sm text-ink aria-[invalid=true]:border-red/70"
                  />
                  <span aria-hidden="true" className="font-mono text-[10.5px] text-ink-faint">s</span>
                </label>
                <div className="flex gap-1">
                  <Button size="sm" aria-label={`Move ${item.app} up`} disabled={i === 0} onClick={() => { update({ items: moveItem(items, i, -1) }); }}>↑</Button>
                  <Button size="sm" aria-label={`Move ${item.app} down`} disabled={i === items.length - 1} onClick={() => { update({ items: moveItem(items, i, 1) }); }}>↓</Button>
                  <Button size="sm" variant="danger" aria-label={`Remove ${item.app}`} onClick={() => { update({ items: removeItem(items, i) }); }}>✕</Button>
                </div>
                {error && <p role="alert" className="w-full text-xs text-red">{error}</p>}
              </li>
            );
          })}
        </ol>
      )}
      <div className="flex flex-wrap items-end gap-2 border-t border-hairline px-4 py-3">
        <Field label="Add app" htmlFor={`pl-${index}-add`} className="min-w-40 flex-1">
          <Select id={`pl-${index}-add`} value={adding} onChange={(e) => { setAdding(e.target.value); }}>
            {apps.map((a) => <option key={a.id} value={a.id}>{a.manifest.name}{a.enabled ? "" : " (disabled)"}</option>)}
          </Select>
        </Field>
        <Button disabled={!adding || items.length >= MAX_ITEMS} onClick={() => { update({ items: addItem(items, adding) }); }}>
          Add
        </Button>
        <Button
          variant="danger"
          disabled={users.length > 0}
          title={users.length ? `Used by ${users.join(", ")}` : undefined}
          onClick={() => { dispatch({ type: "playlist.remove", index }); }}
        >
          Delete playlist
        </Button>
      </div>
    </div>
  );
}
