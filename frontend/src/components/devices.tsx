/** Small readouts for display targets: the status lamp and Wi-Fi bars. */

import type { TargetStatus } from "../api/types";
import { signalBars, STATUS_LAMP } from "../lib/devices";
import { Lamp } from "./panel";

const TEXT = { green: "text-green", amber: "text-amber", red: "text-red", off: "text-ink-faint" } as const;

export function DeviceLamp({ status }: { readonly status: TargetStatus }) {
  const lamp = STATUS_LAMP[status];
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 font-mono text-[10.5px] uppercase tracking-[0.14em] ${TEXT[lamp.colour]}`}>
      <Lamp on={lamp.lit} colour={lamp.colour === "off" ? "amber" : lamp.colour} />
      {lamp.label}
    </span>
  );
}

export function SignalBars({ rssi }: { readonly rssi: number }) {
  const bars = signalBars(rssi);
  return (
    <span className="inline-flex items-end gap-1" title={`${rssi} dBm`}>
      <span aria-hidden="true" className="inline-flex items-end gap-px">
        {[1, 2, 3, 4].map((n) => (
          <span key={n} className={`w-[3px] ${n <= bars ? "bg-green" : "bg-panel-700"}`} style={{ height: `${n * 3}px` }} />
        ))}
      </span>
      <span>{rssi} dBm</span>
    </span>
  );
}
