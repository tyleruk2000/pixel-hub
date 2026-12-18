import type { Bridge } from "../api/simbridge";

const SIM_NAMES: Record<string, string> = { iracing: "iRacing", forza: "Forza Motorsport", msfs: "Microsoft Flight Simulator", xplane: "X-Plane" };

export function simName(sim: string): string {
  return SIM_NAMES[sim] ?? sim;
}

export type BridgeTone = "ok" | "degraded" | "off";

/** One line for a bridge: connected and what it reads, or how long since it was last heard. */
export function bridgeSummary(bridge: Bridge): { readonly tone: BridgeTone; readonly label: string; readonly detail: string } {
  const running = bridge.sims.filter((s) => s.running).map((s) => simName(s.sim));
  if (bridge.connected) {
    return {
      tone: running.length ? "ok" : "degraded",
      label: "Connected",
      detail: running.length ? `Reading ${running.join(", ")}` : "Waiting for a simulator",
    };
  }
  if (bridge.last_message_age_s === null) {
    return { tone: "off", label: "Never connected", detail: "Paste the token into the bridge on your PC" };
  }
  return { tone: "off", label: "Offline", detail: `Last message ${formatAge(bridge.last_message_age_s)} ago` };
}

export function formatAge(seconds: number): string {
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))} s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)} h`;
  return `${Math.round(seconds / 86400)} days`;
}
