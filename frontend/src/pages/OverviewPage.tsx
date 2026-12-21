import { Wrapped } from "../components/Wrapped";
import { useEffect, useState } from "react";
import type { AppInfo, Automation, DisplayClient, ProvidersOverview, SystemInfo } from "../api/types";
import { AppActions } from "../components/AppActions";
import { DataLine, SimBadge } from "../components/DataStatus";
import { EventList } from "../components/EventList";
import { InstallHelp } from "../components/InstallHelp";
import { QuickBrightness } from "../components/QuickControls";
import { MatrixPreview } from "../components/MatrixPreview";
import { WhyStrip } from "../components/automation/WhyStrip";
import { NavIcon } from "../components/icons";
import { Lamp } from "../components/panel";
import { Gauge, Loading, Notice, PageHeader, Panel, Readout } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useEventFeed } from "../hooks/useEventFeed";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { targetLabel } from "../lib/automation/form";
import { appName } from "../lib/automation/status";
import { useSchedulePreview } from "../hooks/useSchedulePreview";
import { describeDays, ruleColour } from "../lib/automation/timeline";
import { formatBytes, formatDuration } from "../lib/format";

const MODE_TEXT = {
  event: "Interrupted",
  override: "Diagnostics",
  pin: "Pinned",
  night: "Night",
  schedule: "Scheduled",
  default: "Default",
  idle: "Idle",
  setup: "Setup",
} as const;

export function OverviewPage() {
  const { api } = useApi();
  const feed = useEventFeed();
  const apps = useResource<AppInfo[]>(() => api.apps(), "apps");
  const automation = useResource<Automation>(() => api.automation(), "automation", 15000);
  const system = useResource<SystemInfo>(() => api.system(), "system", 5000);
  const clients = useResource<DisplayClient[]>(() => api.displayClients(), "clients", 10000);
  const providers = useResource<ProvidersOverview>(() => api.providers(), "providers", 30000);
  const latest = feed.events[0]?.id;
  const appsById = new Map((apps.resource.data ?? []).map((a) => [a.id, a]));
  const showing = apps.resource.data?.find((a) => a.active && (a.actions?.length ?? 0) > 0);
  const updateApp = (updated: AppInfo) => {
    apps.set((apps.resource.data ?? []).map((a) => (a.id === updated.id ? updated : a)));
  };

  useEffect(() => {
    document.title = "Overview · PixelHub";
  }, []);

  // Switches and settings changes arrive as events: refresh what they affect.
  const { reload: reloadApps } = apps;
  const { reload: reloadAutomation } = automation;
  const { reload: reloadClients } = clients;
  useEffect(() => {
    if (latest === undefined) return;
    reloadAutomation();
    reloadApps();
    reloadClients();
  }, [latest, reloadApps, reloadAutomation, reloadClients]);

  return (
    <>
      <PageHeader kicker="Status" title="Overview">
        <a href="/try" className="inline-flex min-h-10 items-center text-sm text-amber hover:underline">Try a display</a>
        <InstallHelp />
      </PageHeader>
      <div className="grid gap-4 lg:grid-cols-12 lg:gap-5">
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-7 lg:gap-5">
          <Panel title="Main display" bodyClassName="p-0" aside={<ModeTag automation={automation.resource.data} />}>
            <MatrixPreview label="Main display" />
            {automation.resource.data && (
              <div className="border-t border-hairline p-2 sm:p-3">
                <WhyStrip status={automation.resource.data.status} name={(id) => appName(appsById, id)} onChanged={reloadAutomation} compact />
              </div>
            )}
            {showing && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-hairline p-2 sm:p-3">
                <span className="label-engraved text-ink-faint">{showing.manifest.name}</span>
                <AppActions app={showing} onChange={updateApp} size="sm" />
              </div>
            )}
          </Panel>
          <QuickSwitch apps={apps.resource.data} automation={automation.resource.data} onBrightness={reloadAutomation}
            onSwitched={(a) => { automation.set(a); reloadApps(); }} />
          <ScheduleSummary automation={automation.resource.data} apps={apps.resource.data} error={automation.resource.error?.message ?? apps.resource.error?.message} />
          <Wrapped name={id=>appName(appsById,id)} />
        </div>
        <div className="flex min-w-0 flex-col gap-4 lg:col-span-5 lg:gap-5">
          <SystemPanel system={system.resource.data} error={system.resource.error?.message} clients={clients.resource.data} />
          <DataPanel overview={providers.resource.data} />
          <Panel
            title="Recent events"
            bodyClassName="p-0"
            aside={
              <span className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-ink-faint">
                <Lamp on={feed.live} colour="green" />
                {feed.live ? "Live" : "Offline"}
              </span>
            }
          >
            <EventList events={feed.events} limit={10} />
          </Panel>
        </div>
      </div>
    </>
  );
}

function ModeTag({ automation }: { readonly automation: Automation | null }) {
  if (!automation) return null;
  const { mode } = automation.status;
  const colour = mode === "event" ? "text-red" : mode === "override" || mode === "pin" ? "text-amber" : mode === "night" ? "text-violet" : "text-green";
  return <span className={`truncate font-mono text-[10.5px] uppercase tracking-[0.14em] ${colour}`}>{MODE_TEXT[mode]}</span>;
}

export function ScheduleSummary({ automation, apps, error, screen = "main", title = "Main display schedule" }: { readonly screen?: string; readonly title?: string; readonly automation: Automation | null; readonly apps: AppInfo[] | null; readonly error: string | undefined }) {
  const onLink = useLinkHandler();
  const settings = automation?.settings;
  const { plan, error: previewError } = useSchedulePreview(settings, screen);
  const names = new Map((apps ?? []).map((app) => [app.id, app]));
  const name = (id: string) => appName(names, id);
  const shown = new Set(plan?.days.flatMap((day) => day.blocks.map((block) => block.rule)));
  const highlights = settings?.rules.flatMap((rule, index) => shown.has(index) ? [{ rule, index }] : []) ?? [];

  return (
    <Panel title={title} id="overview-schedule" bodyClassName="p-0" aside={
      <a href="/automation" onClick={onLink} className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-xs border border-amber-dim bg-amber/8 px-2.5 font-mono text-[10.5px] font-medium whitespace-nowrap text-amber transition-colors hover:border-amber hover:bg-amber/15">
        <NavIcon section="automation" className="size-3.5" /> Manage schedule <span aria-hidden="true">→</span>
      </a>
    }>
      {settings && plan ? (
        <>
          {highlights.length ? (
            <ul className="divide-y divide-hairline">
              {highlights.slice(0, 3).map(({ rule, index }) => (
                <li key={rule.id} className="flex items-start gap-3 px-4 py-2.5">
                  <span aria-hidden="true" className="mt-1.5 size-2 shrink-0" style={{ backgroundColor: ruleColour(index) }} />
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      <p className="text-sm wrap-break-word text-ink">{rule.name}</p>
                      <span className="font-mono text-[10.5px] text-ink-dim tabular-nums">{describeDays(rule.days)} · {rule.start}–{rule.end}{rule.end <= rule.start ? " (+1 day)" : ""}</span>
                    </div>
                    <p className="text-xs wrap-break-word text-ink-dim">{targetLabel(rule.target, settings, name)}</p>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-4 py-3 text-sm leading-relaxed text-ink-dim">
              {settings.rules.length ? "No rules take effect this week." : "No scheduled rules. Set time windows for apps or rotating playlists."}
            </p>
          )}
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-t border-hairline px-4 py-2 text-xs text-ink-dim">
            <span className="min-w-0 wrap-break-word">Between rules · <span className="text-ink">{targetLabel(plan.fallback, settings, name)}</span></span>
            <span className="font-mono text-[10.5px]">{automation.timezone}</span>
          </div>
        </>
      ) : (
        <div className="px-4">{error || previewError ? <Notice tone="error" className="my-3">{error ?? previewError}</Notice> : <Loading label="Reading schedule" />}</div>
      )}
    </Panel>
  );
}

function QuickSwitch({
  apps,
  automation,
  onSwitched,
  onBrightness,
}: {
  readonly apps: AppInfo[] | null;
  readonly automation: Automation | null;
  readonly onBrightness: () => void;
  readonly onSwitched: (automation: Automation) => void;
}) {
  const { api } = useApi();
  const onLink = useLinkHandler();
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  if (!apps || !automation) return <Loading label="Reading controls" />;
  const choices = apps.filter((a) => a.enabled && a.renderable);
  const pinned = automation.status.mode === "pin";
  const favourites = ["clock", "living_city", "weather", "timers"];
  const featured = choices.filter((app) => app.active || favourites.includes(app.id));

  const show = (id: string) => {
    setPending(id);
    setError(null);
    api
      .selectApp(id)
      .then((status) => {
        onSwitched({ ...automation, status });
      })
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        setPending(null);
      });
  };

  return (
    <Panel id="quick-controls" title="Quick controls" bodyClassName="p-3" aside={
      choices.length > featured.length && featured.length > 0 &&
        <button type="button" className="-my-2 min-h-11 text-sm text-amber" aria-expanded={expanded}
          onClick={() => { setExpanded(!expanded); }}>{expanded ? "Show fewer" : `All apps (${choices.length})`}</button>
    }>
      <QuickBrightness automation={automation} onSaved={onBrightness} />
      {choices.length === 0 ? (
        <Notice>
          No app is enabled; the display shows the idle clock.{" "}
          <a href="/apps" onClick={onLink} className="text-amber underline-offset-4 hover:underline">
            Enable apps
          </a>
        </Notice>
      ) : (
        <div role="group" aria-label="Show now" className={`grid grid-cols-2 gap-2 ${expanded ? "sm:grid-cols-3" : ""}`}>
          {(expanded || !featured.length ? choices : featured).map((app) => (
            <button
              key={app.id}
              type="button"
              aria-pressed={app.active}
              disabled={pending !== null}
              onClick={() => {
                show(app.id);
              }}
              className={`flex h-12 min-w-0 items-center gap-2.5 rounded-xs border px-3 text-left transition-colors disabled:opacity-60 ${
                app.active ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-800 text-ink-dim hover:border-hairline-strong hover:text-ink"
              }`}
            >
              <Lamp on={app.active} />
              <span className="truncate text-sm">{app.manifest.name}</span>
              {pending === app.id && <span className="ml-auto size-1.5 animate-pulse bg-amber" aria-hidden="true" />}
            </button>
          ))}
        </div>
      )}
      <p className="mt-2 text-xs leading-relaxed text-ink-faint">
        {pinned ? "Pinned until the next schedule change, or until you resume the schedule." : "Choosing an app pins it until the next schedule change."}
      </p>
      {error && <Notice tone="error">{error}</Notice>}
    </Panel>
  );
}

function SystemPanel({
  system,
  error,
  clients,
}: {
  readonly system: SystemInfo | null;
  readonly error: string | undefined;
  readonly clients: DisplayClient[] | null;
}) {
  if (!system) {
    return (
      <Panel title="System">
        {error ? <Notice tone="error">{error}</Notice> : <Loading />}
      </Panel>
    );
  }
  const used = system.memory.total - system.memory.available;
  const memoryPercent = (used / system.memory.total) * 100;
  const main = clients?.filter((c) => c.kind === "main") ?? [];
  return (
    <Panel title="System" bodyClassName="p-0" aside={<span className="font-mono text-[10.5px] text-ink-faint">{system.hostname}</span>}>
      <dl className="grid grid-cols-2 gap-px bg-hairline">
        <Readout label="CPU" value={system.cpu_percent.toFixed(0)} unit="%" tone={system.cpu_percent > 85 ? "red" : "ink"} />
        <Readout label="PixelHub RAM" value={formatBytes(system.memory.process_rss)} />
        <Readout label="Uptime" value={formatDuration(system.uptime_s)} />
        <Readout label="Displays" value={main.length} unit={main.length === 1 ? "client" : "clients"} tone={main.length ? "green" : "ink"} />
      </dl>
      <div className="flex flex-col gap-3 border-t border-hairline px-4 py-3">
        <div className="flex flex-col gap-1.5">
          <div className="flex justify-between font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">
            <span>Host memory</span>
            <span className="tabular-nums">
              {formatBytes(used)} / {formatBytes(system.memory.total)}
            </span>
          </div>
          <Gauge percent={memoryPercent} label="Host memory in use" />
        </div>
        {system.load_average && (
          <p className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">
            Load <span className="text-ink-dim tabular-nums">{system.load_average.map((l) => l.toFixed(2)).join("  ")}</span>
          </p>
        )}
      </div>
      {main.length > 0 && (
        <ul className="border-t border-hairline px-4 py-2 text-xs text-ink-faint">
          {main.map((c) => (
            <li key={c.id} className="flex justify-between gap-3 py-1">
              <span className="font-mono text-ink-dim">{c.address}</span>
              <span className="truncate">{describeAgent(c.user_agent)}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function describeAgent(agent: string): string {
  if (/iPhone|iPad/.test(agent)) return "iOS browser";
  if (/Android/.test(agent)) return "Android browser";
  if (/Firefox/.test(agent)) return "Firefox";
  if (/Edg\//.test(agent)) return "Edge";
  if (/Chrome/.test(agent)) return "Chrome";
  if (/Safari/.test(agent)) return "Safari";
  return agent ? agent.slice(0, 24) : "Unknown client";
}

const PROVIDER_NAMES: Readonly<Record<string, string>> = {
  "open-meteo": "Open-Meteo",
  aviationweather: "AviationWeather.gov",
  "noaa-swpc": "NOAA SWPC",
};

/** Data health: one line per provider; errors here also make /api/health "degraded". */
function DataPanel({ overview }: { readonly overview: ProvidersOverview | null }) {
  const onLink = useLinkHandler();
  if (!overview || overview.providers.length === 0) return null;
  const idle = overview.providers.filter((p) => !p.entries.length);
  const failing = overview.providers.filter((p) => p.entries.some((e) => e.state === "error")).length;
  return (
    <Panel
      title="Data sources"
      bodyClassName="p-0"
      aside={
        <span className="inline-flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.14em]">
          {overview.simulate && <SimBadge />}
          <span className={failing ? "text-red" : "text-ink-faint"}>{failing ? `${failing} failing` : "No errors"}</span>
        </span>
      }
    >
      <ul className="divide-y divide-hairline">
        {overview.providers.filter((p) => p.entries.length).map((provider) => (
          <li key={provider.id} className="flex min-w-0 items-center justify-between gap-3 px-4 py-2.5">
            <span className="min-w-0 truncate text-sm text-ink-dim">{PROVIDER_NAMES[provider.id] ?? provider.id}</span>
            <DataLine statuses={provider.entries} />
          </li>
        ))}
      </ul>
      {idle.length > 0 && (
        <details className="border-t border-hairline px-4 text-sm text-ink-dim">
          <summary className="cursor-pointer py-3 hover:text-ink">Unused sources ({idle.length})</summary>
          <ul className="grid grid-cols-2 gap-2 pb-4 text-xs text-ink-faint">
            {idle.map((provider) => <li key={provider.id}>{PROVIDER_NAMES[provider.id] ?? provider.id}</li>)}
          </ul>
        </details>
      )}
      <p className="border-t border-hairline px-4 py-2 text-xs text-ink-faint">
        <a href="/settings#data" onClick={onLink} className="text-ink-dim underline-offset-4 hover:text-ink hover:underline">
          Live or simulated data →
        </a>
      </p>
    </Panel>
  );
}
