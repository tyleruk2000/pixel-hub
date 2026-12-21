/** Settings → Data sources: live or simulated data, globally and per provider. */

import { useState } from "react";
import type { DataSettings, ProviderInfo, ProvidersOverview } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { SimBadge } from "./DataStatus";
import { Loading, Notice, Panel, Select, Toggle } from "./ui";

/** Human names for the built-in providers; plugin providers show their id. */
const NAMES: Readonly<Record<string, string>> = {
  "raildata-ldb": "Rail Data Marketplace departures",
  "open-meteo": "Open-Meteo weather",
  aviationweather: "AviationWeather.gov METAR/TAF",
  "noaa-swpc": "NOAA space weather",
  mqtt: "MQTT topics",
  homeassistant: "Home Assistant entities",
  "custom-http": "Custom HTTP JSON sources",
  "custom-rss": "Custom RSS / Atom feeds",
  "custom-file": "Custom local files",
  webhook: "Webhooks",
};

export function DataSourcesPanel() {
  const { api } = useApi();
  const { resource, set } = useResource<ProvidersOverview>(() => api.providers(), "providers", 30000);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const data = resource.data;

  const save = (next: DataSettings) => {
    setBusy(true);
    setError(null);
    api
      .putDataSettings(next)
      .then(() => api.providers())
      .then(set)
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        setBusy(false);
      });
  };

  const current = (overview: ProvidersOverview): DataSettings => ({
    simulate: overview.simulate,
    providers: Object.fromEntries(
      overview.providers.filter((p) => p.mode !== "default").map((p) => [p.id, p.mode as "live" | "simulated"]),
    ),
  });

  const setMode = (overview: ProvidersOverview, provider: ProviderInfo, mode: string) => {
    const settings = current(overview);
    const providers = Object.fromEntries(Object.entries(settings.providers).filter(([id]) => id !== provider.id));
    if (mode === "live" || mode === "simulated") providers[provider.id] = mode;
    save({ ...settings, providers });
  };

  return (
    <Panel title="Data sources" id="data" aside={data?.simulate ? <SimBadge /> : undefined}>
      {!data ? (
        resource.error ? <Notice tone="error">{resource.error.message}</Notice> : <Loading />
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Use simulated data</p>
              <p className="mt-1 text-xs leading-relaxed text-ink-faint">
                Deterministic made-up data for demos, testing and offline use. No requests are made, and the display marks every
                screen <SimBadge className="align-middle" />. Switching drops cached data.
              </p>
            </div>
            <Toggle
              checked={data.simulate}
              disabled={busy}
              label="Use simulated data"
              onChange={(simulate) => {
                save({ ...current(data), simulate });
              }}
            />
          </div>
          {data.providers.length > 0 && (
            <ul className="flex flex-col divide-y divide-hairline border-t border-hairline">
              {data.providers.map((provider) => (
                <li key={provider.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5">
                  <div className="min-w-0 flex-1">
                    <p className="flex items-center gap-2 text-sm text-ink">
                      {NAMES[provider.id] ?? provider.id}
                      {provider.simulated && <SimBadge />}
                    </p>
                    <p className="font-mono text-[10.5px] text-ink-faint">
                      {provider.id} · used by {provider.apps.join(", ") || "no app"}
                    </p>
                  </div>
                  <div className="w-full sm:w-56">
                    <Select
                      aria-label={`${provider.id} data`}
                      value={provider.mode}
                      disabled={busy}
                      onChange={(e) => {
                        setMode(data, provider, e.target.value);
                      }}
                    >
                      <option value="default">Follow setting ({data.simulate ? "simulated" : "live"})</option>
                      <option value="live">Live</option>
                      <option value="simulated">Simulated</option>
                    </Select>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {error && <Notice tone="error">{error}</Notice>}
        </div>
      )}
    </Panel>
  );
}
