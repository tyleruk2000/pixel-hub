import { useMemo, useState, type SyntheticEvent } from "react";
import { ApiError } from "../api/client";
import type { GeneralSettings } from "../api/types";
import { useApi } from "../hooks/useApi";
import { browserTimeZone, timeZones } from "../lib/timezones";
import { Button, Field, Notice, Select, TextInput } from "./ui";

interface Draft {
  name: string;
  latitude: string;
  longitude: string;
  timezone: string;
  units: GeneralSettings["units"];
  hourFormat: string;
}

function toDraft(settings: GeneralSettings): Draft {
  return {
    name: settings.location.name,
    latitude: settings.location.latitude?.toString() ?? "",
    longitude: settings.location.longitude?.toString() ?? "",
    timezone: settings.timezone ?? "",
    units: settings.units,
    hourFormat: String(settings.hour_format),
  };
}

function coordinate(text: string, limit: number, label: string): { value: number | null; error?: string } {
  const trimmed = text.trim();
  if (!trimmed) return { value: null };
  const n = Number(trimmed);
  if (!Number.isFinite(n) || Math.abs(n) > limit) return { value: null, error: `${label} must be between −${limit} and ${limit}.` };
  return { value: Math.round(n * 1e5) / 1e5 };
}

/** Location, time zone, units and clock format; used by first-run setup and Settings. */
export function GeneralForm({
  initial,
  onSaved,
  onChooseApps,
  submitLabel = "Save",
  secondary,
}: {
  readonly initial: GeneralSettings;
  readonly onSaved: (settings: GeneralSettings) => void;
  readonly onChooseApps?: (settings: GeneralSettings) => void;
  readonly submitLabel?: string;
  readonly secondary?: React.ReactNode;
}) {
  const { api } = useApi();
  const [draft, setDraft] = useState(() => toDraft(initial));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "error" | "ok"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [locating, setLocating] = useState(false);
  const zones = useMemo(() => timeZones(), []);
  const browserZone = browserTimeZone();
  const update = (patch: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setMessage(null);
  };

  const locate = () => {
    if (!("geolocation" in navigator)) {
      setMessage({ tone: "error", text: "This browser cannot share its location." });
      return;
    }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLocating(false);
        update({
          latitude: position.coords.latitude.toFixed(4),
          longitude: position.coords.longitude.toFixed(4),
        });
      },
      (error) => {
        setLocating(false);
        setMessage({
          tone: "error",
          text:
            error.code === error.PERMISSION_DENIED
              ? "Location permission was refused. Browsers only offer it on https or localhost; enter coordinates instead."
              : "Could not get a location. Enter coordinates instead.",
        });
      },
      { timeout: 15000, maximumAge: 600000 },
    );
  };

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const chooseApps = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "apps";
    const lat = coordinate(draft.latitude, 90, "Latitude");
    const lon = coordinate(draft.longitude, 180, "Longitude");
    const local: Record<string, string> = {};
    if (lat.error) local["location.latitude"] = lat.error;
    if (lon.error) local["location.longitude"] = lon.error;
    if ((lat.value === null) !== (lon.value === null)) local["location.longitude"] = "Give both latitude and longitude, or neither.";
    setErrors(local);
    if (Object.keys(local).length) return;
    const settings: GeneralSettings = {
      location: { name: draft.name.trim(), latitude: lat.value, longitude: lon.value },
      timezone: draft.timezone || null,
      units: draft.units,
      hour_format: draft.hourFormat === "12" ? 12 : 24,
    };
    setBusy(true);
    api.putGeneral(settings).then(
      (saved) => {
        setBusy(false);
        setMessage({ tone: "ok", text: "Saved." });
        if (chooseApps && onChooseApps) onChooseApps(saved);
        else onSaved(saved);
      },
      (error: unknown) => {
        setBusy(false);
        if (error instanceof ApiError) {
          setErrors({ ...error.fieldErrors });
          setMessage({ tone: "error", text: error.message });
        }
      },
    );
  };

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-3 sm:gap-4">
        <Field label="Place name" htmlFor="loc-name" hint={onChooseApps ? undefined : "Shown by apps, e.g. London."} error={errors["location.name"]} className="col-span-2">
          <TextInput id="loc-name" value={draft.name} maxLength={80} autoComplete="address-level2" onChange={(e) => { update({ name: e.target.value }); }} />
        </Field>
        <Field label="Latitude" htmlFor="loc-lat" error={errors["location.latitude"]}>
          <TextInput id="loc-lat" inputMode="decimal" placeholder="51.5072" value={draft.latitude} invalid={Boolean(errors["location.latitude"])} onChange={(e) => { update({ latitude: e.target.value }); }} />
        </Field>
        <Field label="Longitude" htmlFor="loc-lon" error={errors["location.longitude"]}>
          <TextInput id="loc-lon" inputMode="decimal" placeholder="-0.1276" value={draft.longitude} invalid={Boolean(errors["location.longitude"])} onChange={(e) => { update({ longitude: e.target.value }); }} />
        </Field>
        <div className="col-span-2">
          <Button onClick={locate} busy={locating} size="sm">
            Use my browser location
          </Button>
        </div>
        <Field label="Time zone" htmlFor="tz" error={errors.timezone} hint={browserZone ? `This browser: ${browserZone}` : undefined} className="col-span-2">
          <div className="flex gap-1">
            <Select id="tz" value={draft.timezone} onChange={(e) => { update({ timezone: e.target.value }); }}>
              <option value="">Host's local zone</option>
              {zones.map((zone) => (
                <option key={zone} value={zone}>
                  {zone}
                </option>
              ))}
            </Select>
            {browserZone && (
              <Button
                onClick={() => {
                  update({ timezone: browserZone });
                }}
                disabled={draft.timezone === browserZone}
              >
                Use browser
              </Button>
            )}
          </div>
        </Field>
        <Field label="Units" htmlFor="units" className={onChooseApps ? "" : "col-span-2 sm:col-span-1"}>
          <Select id="units" value={draft.units} onChange={(e) => { update({ units: e.target.value === "imperial" ? "imperial" : "metric" }); }}>
            <option value="metric">Metric (°C{!onChooseApps && ", km/h"})</option>
            <option value="imperial">Imperial (°F{!onChooseApps && ", mph"})</option>
          </Select>
        </Field>
        <Field label="Clock" htmlFor="hours" className={onChooseApps ? "" : "col-span-2 sm:col-span-1"}>
          <Select id="hours" value={draft.hourFormat} onChange={(e) => { update({ hourFormat: e.target.value }); }}>
            <option value="24">24-hour</option>
            <option value="12">12-hour</option>
          </Select>
        </Field>
      </div>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
      <fieldset disabled={busy} className="flex min-w-0 flex-wrap items-center gap-2">
        {onChooseApps && <Button type="submit" value="apps" variant="primary" className="w-full" busy={busy}>
          Save &amp; choose starter apps
        </Button>}
        <Button type="submit" variant={onChooseApps ? "default" : "primary"} busy={busy}>
          {submitLabel}
        </Button>
        {secondary}
      </fieldset>
    </form>
  );
}
