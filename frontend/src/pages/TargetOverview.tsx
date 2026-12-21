import { useEffect } from "react";
import type { DisplayTarget } from "../api/types";
import { TargetQuickControls } from "../components/QuickControls";
import { DevicePreview } from "../components/DevicePreview";
import { DeviceLamp } from "../components/devices";
import { TargetAppActions } from "../components/TargetAppActions";
import { PageHeader, Panel } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { assignmentLabel, resolutionLabel, technologyLabel } from "../lib/devices";
import { ScheduleSummary } from "./OverviewPage";

export function TargetOverview({ target }: { readonly target: DisplayTarget }) {
  const { api } = useApi();
  const onLink = useLinkHandler();
  const { resource: apps } = useResource(() => api.apps(), "apps");
  const { resource: automation } = useResource(() => api.automation(), "automation", 15000);
  const app = apps.data?.find((item) => item.id === target.app);
  const name = (id: string) => apps.data?.find((item) => item.id === id)?.manifest.name ?? id;
  const playlist = (id: string) => automation.data?.settings.playlists.find((item) => item.id === id)?.name ?? id;
  const plan = target.assignment;
  const following = plan.kind === "main";
  const timeZone = automation.data?.timezone;
  const next = target.next_app ?? (following ? automation.data?.status.next_app : null);
  const change = target.next_switch ?? (following ? automation.data?.status.next_change_at : null);
  const schedule = automation.data && plan.kind === "weekly"
    ? { ...automation.data, settings: { ...automation.data.settings, default: plan.default, rules: plan.rules } }
    : automation.data;
  const available = target.available_apps;
  const choices = apps.data && available && !following ? apps.data.map((item) => ({ ...item, renderable: available.includes(item.id) })) : apps.data;
  useEffect(() => { document.title = `${target.name} · Overview · PixelHub`; }, [target.name]);

  return <>
    <PageHeader kicker={`${target.kind === "virtual" ? "Virtual" : "Physical"} · ${technologyLabel(target.technology)} · ${resolutionLabel(target)}`} title={target.name}>
      <a href="/try" className="inline-flex min-h-10 items-center text-sm text-amber hover:underline">Try a display</a>
      {target.kind === "device" && <DeviceLamp status={target.status} />}
      <a href={`/devices/${target.id}`} onClick={onLink} className="text-sm text-amber hover:underline">Manage display →</a>
    </PageHeader>
    <div className="grid items-start gap-4 lg:grid-cols-12 lg:gap-5">
      <div className="flex min-w-0 flex-col gap-4 lg:col-span-7">
        <Panel title="Live preview" bodyClassName="p-0" aside={<span className="truncate text-xs text-ink-dim">{assignmentLabel(plan, name, playlist)}</span>}>
          <DevicePreview target={target.id} label={target.name} options={{ maxHeight: "45vh" }} />
          <dl className="grid grid-cols-2 divide-x divide-hairline border-t border-hairline">
            <div className="min-w-0 p-4">
              <dt className="label-engraved text-ink-faint">Showing now</dt>
              <dd className="mt-1 text-lg text-amber">{target.app ? name(target.app) : "--"}</dd>
              {app && <dd className="mt-1 text-xs text-ink-dim">{target.configured_apps.includes(app.id) ? "Custom settings" : "Shared settings"}</dd>}
            </div>
            <div className="min-w-0 p-4">
              <dt className="label-engraved text-ink-faint">Up next</dt>
              <dd className="mt-1 text-lg text-ink">{next ? name(next) : plan.kind === "app" ? "Single app" : "--"}</dd>
              {change && timeZone && <dd className="mt-1 text-xs text-ink-dim">{new Date(change).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit", timeZone })} · {timeZone}</dd>}
            </div>
          </dl>
        </Panel>
        <TargetQuickControls target={target} apps={apps.data} automation={automation.data} />
        {app && <Panel title={app.manifest.name} aside={<a className="text-sm text-amber hover:underline" href={`/apps/${app.id}`} onClick={onLink}>App settings →</a>}>
          <p className="text-sm text-ink-dim">{app.manifest.description}</p>
          <TargetAppActions key={app.id} target={target} app={app} />
        </Panel>}
      </div>
      <div className="flex min-w-0 flex-col gap-4 lg:col-span-5">
        {following || plan.kind === "weekly" ? <ScheduleSummary screen={following ? "main" : target.id} title={following ? "Following main" : "Weekly schedule"} automation={schedule} apps={choices} error={automation.error?.message ?? apps.error?.message} />
          : <Panel title="Content">
            <p className="text-sm text-ink-dim">{plan.kind === "app" ? "This display stays on one app." : "This display rotates through its own playlist."}</p>
            <a href="/automation" onClick={onLink} className="mt-3 inline-block text-sm text-amber hover:underline">Plan a weekly schedule →</a>
          </Panel>}
        <Panel title="This display">
          <div className="flex flex-col divide-y divide-hairline text-sm text-ink-dim">
            {([["/apps", "Customise apps"], ["/automation", "Plan weekdays and weekends"], [`/devices/${target.id}`, "Change content and settings"], ["/devices", "See all screens"]] as const).map(([href, label]) =>
              <a key={href} href={href} onClick={onLink} className="flex justify-between gap-2 py-3 hover:text-ink">{label}<span className="text-amber">→</span></a>)}
          </div>
        </Panel>
      </div>
    </div>
  </>;
}
