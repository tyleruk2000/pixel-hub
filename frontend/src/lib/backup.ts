/** Wording for a restore's result. */

import type { RestoreResult } from "../api/types";

const SECTION_NAMES: Readonly<Record<string, string>> = {
  mqtt: "MQTT",
  homeassistant: "Home Assistant",
  custom_sources: "custom sources",
  discovery: "device discovery",
  network: "network",
  tls: "HTTPS",
};

const name = (section: string) => SECTION_NAMES[section] ?? section;

export function restoreSummary(result: RestoreResult): { readonly text: string; readonly notes: readonly string[] } {
  const parts = [`Restored settings for ${result.restored_apps.length} app(s)`];
  const restored = result.restored_sections ?? [];
  if (restored.length) parts.push(`and ${restored.map(name).join(", ")}`);
  let text = `${parts.join(" ")}.`;
  if (result.skipped_apps.length) text += ` Skipped (not installed): ${result.skipped_apps.join(", ")}.`;
  const unchanged = result.unchanged_sections ?? [];
  if (unchanged.length) text += ` Not in this older backup, so left as they were: ${unchanged.map(name).join(", ")}.`;
  return { text, notes: result.notes ?? [] };
}
