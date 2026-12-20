import { useState } from "react";
import type { ApiClient } from "../api/client";
import type { AppInfo, DisplayTarget, Playlist } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useScreens } from "../hooks/useScreens";
import { assignmentLabel } from "../lib/devices";
import type { Choice, Editor } from "./FleetModel";
import { Button, Field, Notice, Select, TextInput } from "./ui";

const empty: Choice = { group: null, brightness: "keep", assignment: null };

function Membership({ target, groups, onChange }: {
  readonly target: DisplayTarget;
  readonly groups: string[];
  readonly onChange: (name: string) => void;
}) {
  const [name, setName] = useState(target.group);
  return <div className="grid min-w-0 flex-1 gap-2">
    <Field label="Group name" htmlFor="new-group" hint="Type a new room or choose one. Clear this field to leave a group.">
      <TextInput id="new-group" list="group-names" maxLength={40} value={name} onChange={(e) => { setName(e.target.value); }} />
      <datalist id="group-names">{groups.map((group) => <option key={group}>{group}</option>)}</datalist>
    </Field>
    <Button disabled={target.group === name.trim()} onClick={() => { onChange(name.trim()); }}>Save membership</Button>
  </div>;
}

export default function FleetGroups({ client, settings, save, apps, playlists, report }: Editor & {
  readonly client: ApiClient;
  readonly apps: readonly AppInfo[];
  readonly playlists: readonly Playlist[];
}) {
  const { api } = useApi();
  const { targets, updated } = useScreens();
  const [choice, setChoice] = useState(empty);
  const [review, setReview] = useState<DisplayTarget[] | null>(null);
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [targetId, setTargetId] = useState("");
  const eligible = (targets.resource.data ?? []).filter((t) => t.kind !== "main");
  const member = eligible.find((t) => t.id === targetId) ?? eligible[0];
  const groups = [...new Set(eligible.map((t) => t.group).filter(Boolean))].sort();
  const members = eligible.filter((t) => !choice.group || t.group === choice.group);
  const change = (next: Choice) => { setChoice(next); setMessage(""); report(""); };
  const appName = (id: string) => apps.find((a) => a.id === id)?.manifest.name ?? id;
  const playlistName = (id: string) => playlists.find((p) => p.id === id)?.name ?? id;
  const label = (assignment: DisplayTarget["assignment"]) => assignmentLabel(assignment, appName, playlistName);
  const content = choice.assignment;
  const contentValue = !content ? "" : content.kind === "main" ? "main" :
    content.kind === "app" ? `app/${content.app}` : `playlist/${content.playlist}`;
  const compatible = apps.filter((a) => a.enabled && members.every((t) => t.available_apps?.includes(a.id)));
  const available = content?.kind === "app" ? compatible.some((a) => a.id === content.app)
    : content?.kind !== "playlist" || playlists.some((p) => p.id === content.playlist);
  const actionable = available && members.length > 0 && (!!content || (choice.brightness !== "keep" && members.some((t) => t.capabilities.brightness_control)));
  const run = async (action: () => Promise<string>) => {
    setBusy(true);
    setMessage("");
    report("");
    try {
      setMessage(await action());
    } catch (error) {
      report(error instanceof Error ? error.message : "Could not update displays.");
    } finally {
      targets.reload();
      setBusy(false);
    }
  };
  const savePreset = async (remove: boolean) => {
    const title = name.trim();
    if (remove) {
      if (!window.confirm(`Delete the saved preset “${title}”?`)) return;
    } else {
      if (Object.hasOwn(settings.presets, title) && !window.confirm(`Replace the saved preset “${title}”?`)) return;
    }
    const presets = remove ? Object.fromEntries(Object.entries(settings.presets).filter(([key]) => key !== title)) :
      { ...settings.presets, [title]: choice };
    if (await save({ ...settings, presets })) {
      setMessage(remove ? "Preset removed." : "Preset saved. No displays changed.");
      if (remove) setName("");
    }
  };
  if (!member) return <Notice>Add a virtual display or pair a screen to control a group. Main output and browser dashboards have separate controls.</Notice>;
  const list = review ?? members;
  return (
    <fieldset disabled={busy} className="min-w-0">
      <div className="mb-4 text-sm text-ink-dim">Groups control physical and virtual displays. Main output and browser dashboards keep their own schedules.</div>
      {message && <Notice tone="ok" className="mb-4">{message}</Notice>}
      <div className="grid gap-5 lg:grid-cols-2">
        {review ? (
          <div className="space-y-3">
            <h3 className="break-words font-medium">Review · {choice.group ?? "Whole house"}</h3>
            <p className="break-words text-sm text-ink-dim">Content · {content ? label(content) : "Keep current assignments"}</p>
            <p className="text-sm text-ink-dim">Brightness · {choice.brightness === "main" ? "Follow main" : choice.brightness === "keep" ? "Keep current levels" : `${choice.brightness}%`}</p>
            <Notice tone="warn">
              {content && "This replaces current assignments, including any weekly rules. "}
              {choice.brightness !== "keep" && "Displays without brightness control keep their current level. "}
              Sleeping and offline devices pick up changes when they reconnect.
            </Notice>
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" busy={busy} onClick={() => {
                void run(async () => {
                  const expected = Object.fromEntries(review.map((t) => [t.id, { assignment: t.assignment, brightness: t.settings.brightness }]));
                  await client.request("POST", "/api/fleet/apply", { ...choice, expected });
                  setReview(null);
                  return `Group settings applied to ${review.length} displays.`;
                });
              }}>Apply to {review.length} {review.length === 1 ? "display" : "displays"}</Button>
              <Button onClick={() => { setReview(null); report(""); }}>Back to editing</Button>
            </div>
          </div>
        ) : (
          <div className="grid min-w-0 gap-3">
            {Object.keys(settings.presets).length > 0 && <Field label="Load preset" htmlFor="fleet-preset">
              <Select id="fleet-preset" value="" onChange={(e) => {
                const preset = settings.presets[e.target.value];
                if (preset) { setName(e.target.value); change(preset); }
              }}>
                <option value="">Choose a saved configuration</option>
                {Object.keys(settings.presets).map((key) => <option key={key} value={key}>{key}</option>)}
              </Select>
            </Field>}
            <Field label="Control group" htmlFor="group-choice">
              <Select id="group-choice" value={choice.group ?? ""} onChange={(e) => { change({ ...choice, group: e.target.value || null }); }}>
                <option value="">Whole house · {eligible.length}</option>
                {choice.group && !groups.includes(choice.group) && <option value={choice.group}>{choice.group} · empty</option>}
                {groups.map((group) => <option key={group} value={group}>{group}</option>)}
              </Select>
            </Field>
            <Field label="Group content" htmlFor="fleet-content">
              <Select id="fleet-content" value={contentValue} onChange={(e) => {
                const option = e.target.value;
                change({ ...choice, assignment: option === "main" ? { kind: "main" } :
                  option.startsWith("app/") ? { kind: "app", app: option.slice(4) } :
                  option.startsWith("playlist/") ? { kind: "playlist", playlist: option.slice(9) } : null });
              }}>
                <option value="">Keep current assignments</option>
                <option value="main">Follow main schedule</option>
                {!available && content && <option disabled value={contentValue}>{label(content)} · unavailable</option>}
                <optgroup label="Apps available on all members">{compatible.map((app) => <option key={app.id} value={`app/${app.id}`}>{app.manifest.name}</option>)}</optgroup>
                <optgroup label="Shared playlists">{playlists.map((p) => <option key={p.id} value={`playlist/${p.id}`}>{p.name}</option>)}</optgroup>
              </Select>
            </Field>
            <Field label="Group brightness" htmlFor="fleet-brightness">
              <Select id="fleet-brightness" value={typeof choice.brightness === "number" ? "fixed" : choice.brightness} onChange={(e) => {
                change({ ...choice, brightness: e.target.value === "fixed" ? 50 : e.target.value === "main" ? "main" : "keep" });
              }}>
                <option value="keep">Keep current levels</option>
                <option value="main">Follow main brightness</option>
                <option value="fixed">Fixed percentage</option>
              </Select>
              {typeof choice.brightness === "number" && <label className="flex items-center gap-3 font-mono text-sm text-amber">
                <input aria-label="Brightness percentage" type="range" min="0" max="100" value={choice.brightness} className="min-w-0 flex-1 accent-amber"
                  onChange={(e) => { change({ ...choice, brightness: Number(e.target.value) }); }} />
                {choice.brightness}%
              </label>}
            </Field>
            <Button variant="primary" disabled={!actionable || !!targets.resource.error} onClick={() => { setReview(members); setMessage(""); }}>Review group changes</Button>
            <div className="flex flex-wrap items-end gap-2">
              <Field className="flex-1 basis-36" label="Preset name" htmlFor="preset-title">
                <TextInput id="preset-title" value={name} maxLength={40} onChange={(e) => { setName(e.target.value); }} />
              </Field>
              <Button disabled={!name.trim() || !actionable} onClick={() => { void savePreset(false); }}>Save preset</Button>
              {Object.hasOwn(settings.presets, name.trim()) && <Button variant="danger" onClick={() => { void savePreset(true); }}>Delete preset</Button>}
            </div>
          </div>
        )}
        <div className="min-w-0">
          <h3 className="label-engraved mb-2">Current assignments · {list.length}</h3>
          {!list.length && <Notice>This group has no members. Add a display below.</Notice>}
          <ul className="max-h-72 divide-y divide-hairline overflow-auto">
            {list.map((t) => <li key={t.id} className="flex items-center justify-between gap-3 py-2 text-sm">
              <div className="min-w-0 break-words">{t.name}<p className="font-mono text-xs text-ink-faint">{t.kind} · {t.id.slice(-6)}{t.kind === "device" && ` · ${t.status}`}</p></div>
              <span className="min-w-0 text-right break-words text-ink-dim">{label(t.assignment)} · {t.effective.brightness === null ? "n/a" : `${t.effective.brightness}%`}</span>
            </li>)}
          </ul>
          {!review && <div className="mt-4 grid min-w-0 gap-3 border-t border-hairline pt-3">
            <Field label="Edit membership" htmlFor="member-choice">
              <Select id="member-choice" value={member.id} onChange={(e) => { setTargetId(e.target.value); }}>
                {eligible.map((t) => <option key={t.id} value={t.id}>{t.name} · {t.group || "Ungrouped"}</option>)}
              </Select>
            </Field>
            <Membership key={`${member.id}/${member.group}`} target={member} groups={groups} onChange={(group) => {
              void run(async () => {
                const target = await api.putTarget(member.id, { group });
                updated(target);
                setChoice({ ...empty, group: target.group || null });
                setName("");
                return group ? `${target.name} joined ${group}.` : `${target.name} left its group.`;
              });
            }} />
          </div>}
        </div>
      </div>
    </fieldset>
  );
}
