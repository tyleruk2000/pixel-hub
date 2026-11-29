/** HTTPS status wording and addresses for Settings → Security. */

import type { HttpsStatus } from "../api/types";

export type Tone = "ok" | "degraded" | "failed" | "off";

export function httpsSummary(status: HttpsStatus): { readonly tone: Tone; readonly label: string } {
  switch (status.state) {
    case "serving":
      return { tone: "ok", label: `Serving on ${status.settings.port}` };
    case "off":
      return { tone: "off", label: "Off" };
    case "not_running":
      return { tone: "degraded", label: "Restart required" };
    case "no_certificate":
      return { tone: "degraded", label: "No certificate" };
    case "not_installed":
      return { tone: "failed", label: "Not installed" };
    case "error":
      return { tone: "failed", label: "Error" };
  }
}

/** The HTTPS address of this page's host on the HTTPS port. */
export function httpsAddress(hostname: string, port: number): string {
  const host = hostname.includes(":") && !hostname.startsWith("[") ? `[${hostname}]` : hostname;
  return port === 443 ? `https://${host}/` : `https://${host}:${port}/`;
}

/** Days until ``iso`` (negative once past), rounded down. */
export function daysUntil(iso: string, now: Date = new Date()): number {
  return Math.floor((new Date(iso).getTime() - now.getTime()) / 86_400_000);
}

/** Whether a page at this origin can use Web Serial (the firmware flasher needs it). */
export function secureForFlashing(protocol: string, hostname: string): boolean {
  return protocol === "https:" || hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]";
}
