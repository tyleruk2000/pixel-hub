import { useState } from "react";
import type { AppInfo, AutomationSettings, Playlist, ScheduleRule } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { MAX_PLAYLISTS, MAX_RULES, uniqueId } from "../lib/automation/form";
import { DAYS, WEEKDAYS } from "../lib/automation/timeline";
import { TimeField } from "./automation/controls";
import { Button, Field, Loading, Notice, Panel, Select } from "./ui";

const SECTIONS = [
  ["Front page", ["newspaper", "clock", "word_clock"]],
  ["Weather", ["weather", "weather_radar", "sun_moon"]],
  ["Commute", ["uk_rail", "gtfs", "tfl"]],
  ["Calendar", ["agenda"]],
  ["News", ["feed"]],
  ["Reminders", ["countdown", "household", "message"]],
] as const;

interface Props {
  readonly apps: readonly AppInfo[];
  readonly settings: AutomationSettings;
  readonly onChange: (next: AutomationSettings) => void;
  readonly hasLocation: boolean;
}

/** Suggest only sources with the relevant setup. The user can still select another enabled app. */
function ready(app: AppInfo, hasLocation: boolean, keys: Set<string>): boolean {
  const config = app.config;
  switch (app.id) {
    case "uk_rail": return keys.has("rdm_ldb_api_key") && Array.isArray(config.stations) && config.stations.length > 0;
    case "gtfs": return config.source !== "Demo";
    case "tfl": return [config.stops, config.favourite_lines].some((value) => Array.isArray(value) && value.length > 0);
    case "agenda": return typeof config.credential === "string" && keys.has(config.credential);
    case "weather": return hasLocation || (typeof config.latitude === "number" && typeof config.longitude === "number");
    case "weather_radar":
    case "sun_moon": return hasLocation;
    case "feed": return Boolean(config.hacker_news || config.source);
    case "countdown": return Boolean(config.at_1 || config.at_2 || config.at_3 || config.at_4);
    case "household": return config.view === "bins" && Boolean(config.first_collection || config.second_collection);
    case "message": return false;
    default: return true;
  }
}

export function Briefing(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <Panel id="briefing" title="Morning briefing" aside={
      <Button size="sm" aria-expanded={open} onClick={() => { setOpen(!open); }}>{open ? "Close" : "Build briefing"}</Button>
    }>
      {open ? <Builder {...props} onClose={() => { setOpen(false); }} /> :
        <p className="text-sm leading-relaxed text-ink-dim">Start the day with your front page, forecast, commute, calendar, news and reminders.</p>}
    </Panel>
  );
}

function Builder({ apps, settings, hasLocation, onChange, onClose }: Props & { readonly onClose: () => void }) {
  const { api } = useApi();
  const { resource } = useResource(() => api.secrets(), "briefing-credentials");
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [start, setStart] = useState("07:00");
  const [end, setEnd] = useState("09:00");
  const [daily, setDaily] = useState(false);
  if (resource.status === "loading") return <Loading label="Checking available apps" />;

  const keys = new Set(resource.data?.map((secret) => secret.name));
  const available = new Map(apps.filter((app) => app.enabled && app.renderable).map((app) => [app.id, app]));
  const sections = SECTIONS.map(([label, ids]) => {
    const options = ids.flatMap((id) => {
      const app = available.get(id);
      return app ? [{ id, name: app.manifest.name, suggested: ready(app, hasLocation, keys) }] : [];
    });
    const selected = chosen[label] ?? options.find((item) => item.suggested)?.id;
    return { label, options, choice: options.find((item) => item.id === selected) };
  });
  const items = sections.flatMap(({ choice }) => choice ? [{ app: choice.id, duration_s: null }] : []);
  const full = settings.playlists.length >= MAX_PLAYLISTS || settings.rules.length >= MAX_RULES;
  const name = "Morning briefing";
  const append = () => {
    const playlist: Playlist = {
      id: uniqueId(name, settings.playlists.map((item) => item.id)),
      name, default_dwell_s: 30, items,
    };
    const rule: ScheduleRule = {
      id: uniqueId(name, settings.rules.map((item) => item.id)),
      name, start, end, enabled: true, days: daily ? DAYS : WEEKDAYS,
      target: { kind: "playlist", playlist: playlist.id },
    };
    onChange({ ...settings, playlists: [...settings.playlists, playlist], rules: [...settings.rules, rule] });
    onClose();
  };

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm leading-relaxed text-ink-dim">Choose the apps to rotate every 30 seconds. Check each app’s sources in Applications before saving.</p>
      {resource.error && <Notice tone="warn">Couldn’t check which credentials are set. Choose your apps manually.</Notice>}
      <div className="grid gap-3 sm:grid-cols-2">
        {sections.map(({ label, options, choice }) => (
          <Field key={label} label={label} htmlFor={`briefing-${label.replace(" ", "-")}`} hint={choice && !choice.suggested ? "Check setup in Applications" : undefined}>
            <Select id={`briefing-${label.replace(" ", "-")}`} disabled={!options.length} value={choice?.id ?? ""} onChange={(event) => { setChosen({ ...chosen, [label]: event.target.value }); }}>
              <option value="">{options.length ? "Skip" : "No enabled apps"}</option>
              {options.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
            </Select>
          </Field>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <TimeField id="briefing-start" label="Briefing starts" value={start} onChange={setStart} />
        <TimeField id="briefing-end" label="Briefing ends" value={end} onChange={setEnd} />
        <Field label="Repeat" htmlFor="briefing-repeat">
          <Select id="briefing-repeat" value={daily ? "daily" : "weekdays"} onChange={(event) => { setDaily(event.target.value === "daily"); }}>
            <option value="weekdays">Weekdays</option>
            <option value="daily">Every day</option>
          </Select>
        </Field>
      </div>
      {full ? <Notice tone="warn">Make space for a playlist and a schedule rule first.</Notice>
        : start >= end ? <Notice tone="warn">Choose an end time later that morning.</Notice>
        : <p className="text-sm text-ink-dim">Adds a shared playlist and a main display rule after your existing rules. Review the schedule before saving.</p>}
      <Button disabled={full || start >= end || !items.length} onClick={append}>Add briefing to draft ({items.length})</Button>
    </div>
  );
}
