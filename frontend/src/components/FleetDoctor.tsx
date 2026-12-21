import { useState } from "react";
import type { ApiClient } from "../api/client";
import type { DisplayTarget } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { useScreens } from "../hooks/useScreens";
import { signalBars, STATUS_LAMP } from "../lib/devices";
import { formatAge, formatClock } from "../lib/format";
import { DeviceLamp, SignalBars } from "./devices";
import type { Sample } from "./FleetModel";
import { Button, Field, Loading, Notice, Select } from "./ui";

function suggestions(target: DisplayTarget, history: Sample[]): string[] {
  const t = target.telemetry;
  if (target.kind === "virtual") return ["Virtual display. Open Preview to check rendering. There is no network link to test."];
  if (target.status === "pending") return ["Leave the device powered and connected so it can collect its pairing token."];
  if (target.status === "revoked") return ["Pair this display again. Choose it under Replaces to keep its configuration."];
  if (target.status === "offline") return ["Check power and Wi-Fi first. Verify the saved hub address and that the display can reach this network."];
  const advice: string[] = [];
  if (target.status === "sleeping") advice.push("Sleep is expected between polls. Wait for the next check-in before troubleshooting.");
  if (t.battery_pct !== null && t.battery_pct <= 15 && !t.charging) advice.push(`Battery at ${t.battery_pct}%. Connect power before the next refresh.`);
  if (t.rssi_dbm !== null && signalBars(t.rssi_dbm) <= 1) advice.push("The last Wi-Fi signal was weak. Move closer to the access point, then compare the next reading.");
  if (history.some((sample) => sample.status === "offline")) advice.push("Recent checks missed the display. Compare those times with your router and device logs.");
  if (!advice.length) advice.push(t.rssi_dbm === null ? "The hub has contact. Signal strength has not been reported." : "No connection or battery warning in the latest report.");
  return advice;
}

function Timeline({ samples, physical }: { readonly samples: Sample[]; readonly physical: boolean }) {
  const last = samples.at(-1);
  const first = samples[0];
  if (!last || !first) return <p>Waiting for a measurement.</p>;
  const peak = Math.max(1, ...samples.map((s) => s.frames));
  return <div className="grid gap-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="label-engraved">Frames {physical ? "sent" : "rendered"}</h3>
      <span className="font-mono text-xl text-amber">{last.frames.toLocaleString()}</span>
    </div>
    <div role="img" aria-label={`Frame count history, ${samples.length} observations`}
      className="flex h-24 items-end justify-end gap-1 border-b border-hairline-strong bg-panel-950 p-2">
      {samples.map((sample, index) => <span key={index}
        title={`${formatClock(sample.at)} · ${sample.frames} · ${sample.status}`}
        className={`max-w-5 min-w-0 flex-1 ${sample.status === "online" ? "bg-green" : sample.status === "offline" ? "bg-red" : "bg-amber"}`}
        style={{ height: `${Math.max(4, sample.frames * 100 / peak)}%` }} />)}
    </div>
    <p className="flex justify-between font-mono text-xs text-ink-dim">
      <span>{samples.length > 1 ? formatClock(first.at) : "First reading"}</span>
      <span>{formatClock(last.at)}</span>
    </p>
    <p className="text-xs leading-relaxed text-ink-dim">Cumulative counts can reset on restart. A still image can leave the count unchanged. Five-minute samples plus the latest check.</p>
    <details>
      <summary className="cursor-pointer text-sm text-amber">Performance history · {samples.length}</summary>
      <div className="max-h-56 overflow-auto">
        <table className="mt-3 w-full text-left font-mono text-[11px]">
          <thead><tr><th>Time</th><th>State</th>{physical && <th>Wi-Fi</th>}<th>Frames</th></tr></thead>
          <tbody>{samples.toReversed().map((s,i) => <tr key={i} className="border-t border-hairline">
            <td title={s.at} className="py-1">{formatClock(s.at)}</td>
            <td>{physical ? STATUS_LAMP[s.status].label : "Virtual"}</td>
            {physical && <td>{s.rssi === null ? "—" : `${s.rssi} dBm`}</td>}<td>{s.frames}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>
  </div>;
}

function MainPanel() {
  const { api } = useApi();
  const panel = useResource(() => api.panelStatus(), "doctor-panel", 15000);
  const status = panel.resource.data;
  if (panel.resource.error) return <Notice tone="error">{panel.resource.error.message}</Notice>;
  if (!status) return <Loading />;
  return <div className="space-y-2 text-sm">
    <h3 className="label-engraved">Local LED panel</h3>
    {status.state === "running" ? <p>{status.frames_shown.toLocaleString()} shown · {status.frames_dropped.toLocaleString()} dropped</p> :
      status.state === "error" ? <Notice tone="error">{status.message} Check the driver and panel settings.</Notice> :
        <p>No local panel running. The browser preview does not measure a physical connection.</p>}
    {status.restart_required && <Notice tone="warn">Saved driver changes require a restart. Review them in Main output settings.</Notice>}
  </div>;
}

export default function FleetDoctor({ client }: { readonly client: ApiClient }) {
  const { targets, id } = useScreens();
  const devices = targets.resource.data ?? [];
  const link = useLinkHandler();
  const [selected, setSelected] = useState("");
  const data = useResource(() => client.get<Record<string, Sample[]>>("/api/fleet/history"), "fleet-history", 15000);
  const history = data.resource.data;
  const flagged = devices.filter((t) => t.kind === "device" &&
    (["offline", "pending", "revoked"].includes(t.status) ||
      (t.telemetry.rssi_dbm !== null && signalBars(t.telemetry.rssi_dbm) <= 1) ||
      (t.telemetry.battery_pct !== null && t.telemetry.battery_pct <= 15 && !t.telemetry.charging)));
  const target = devices.find((t) => t.id === selected) ?? flagged[0] ?? devices.find((t) => t.id === id && t.kind !== "main") ?? devices.find((t) => t.kind !== "main") ?? devices[0];
  if (!target) return <Loading />;
  const samples = history?.[target.id] ?? [];
  const latest = samples.at(-1);
  const t = target.telemetry;
  const physical = target.kind === "device";
  return <div className="grid items-start gap-5 lg:grid-cols-2">
    <div className="grid min-w-0 gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm text-ink-dim">{devices.filter((t) => t.kind === "device").length} physical · {flagged.length} need attention</span>
        <Button size="sm" onClick={() => { targets.reload(); data.reload(); }}>Check again</Button>
      </div>
      <Field label="Inspect display" htmlFor="doctor-display">
        <Select id="doctor-display" value={target.id} onChange={(e) => { setSelected(e.target.value); }}>
          {devices.map((d) => <option key={d.id} value={d.id}>{d.name} · {d.kind === "device" ? d.status : d.kind}{flagged.includes(d) ? " · check" : ""}</option>)}
        </Select>
      </Field>
      {physical && <div className="flex flex-wrap items-center gap-3 text-xs text-ink-dim">
        <DeviceLamp status={target.status} />
        {t.rssi_dbm !== null ? <span>Last Wi-Fi <SignalBars rssi={t.rssi_dbm} /></span> : "Wi-Fi —"}
        {latest && t.last_seen && <span>Seen {formatAge(Date.parse(latest.at) - Date.parse(t.last_seen))} ago</span>}
        {t.next_check_in && <span>Next poll {formatClock(t.next_check_in)}</span>}
      </div>}
      {target.kind !== "main" && suggestions(target, samples).map((text) => <Notice key={text} tone={flagged.includes(target) ? "warn" : "info"}>{text}</Notice>)}
      <a className="text-sm text-amber hover:underline" href={target.kind === "main" ? "/displays" : `/devices/${target.id}`} onClick={link}>
        {target.kind === "main" ? "Main output settings" : physical ? "Manage display and check logs" : "Manage virtual display"} →
      </a>
    </div>
    {target.kind === "main" ? <MainPanel /> : data.resource.error ? <Notice tone="error">{data.resource.error.message}</Notice> :
      history ? <Timeline samples={samples} physical={physical} /> : <Loading />}
  </div>;
}
