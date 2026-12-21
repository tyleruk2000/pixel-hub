import type { AppInfo } from "../api/types";

/** The one-word status shown on app cards and the detail page. */
export function appStatus(app: AppInfo): { status: "ok" | "degraded" | "failed" | "off"; text: string } {
  if (!app.enabled) return { status: "off", text: "Disabled" };
  if (app.health.status !== "ok") return { status: app.health.status, text: app.health.status === "failed" ? "Failed" : "Degraded" };
  if (app.active) return { status: "ok", text: "On display" };
  return { status: "ok", text: app.running ? "Running" : "Ready" };
}
