/** Pure logic for the Applications catalogue: categories, filters and data-source status. */

import type { AppCategory, AppInfo, ProviderStatus } from "../api/types";

export interface CategoryInfo {
  readonly id: AppCategory;
  readonly label: string;
}

/** Display order of the catalogue sections. */
export const CATEGORIES: readonly CategoryInfo[] = [
  { id: "utilities", label: "Clock & utilities" },
  { id: "weather", label: "Weather" },
  { id: "aviation", label: "Aviation" },
  { id: "radio-space", label: "Radio & space" },
  { id: "transport", label: "Transport" },
  { id: "sport", label: "Sport" },
  { id: "other", label: "Other" },
  { id: "diagnostics", label: "Diagnostics" },
];

export function categoryOf(app: AppInfo): AppCategory {
  const known = CATEGORIES.some((c) => c.id === app.manifest.category);
  return known && app.manifest.category ? app.manifest.category : "other";
}

export type CategoryFilter = AppCategory | "all";

export interface CatalogueSection {
  readonly category: CategoryInfo;
  readonly apps: readonly AppInfo[];
}

/** Apps grouped by category in catalogue order; empty categories are left out. */
export function groupApps(apps: readonly AppInfo[], filter: CategoryFilter = "all", query = ""): CatalogueSection[] {
  const needle = query.trim().toLowerCase();
  const matches = (app: AppInfo) =>
    !needle ||
    app.manifest.name.toLowerCase().includes(needle) ||
    app.manifest.description.toLowerCase().includes(needle) ||
    app.id.includes(needle);
  return CATEGORIES.filter((c) => filter === "all" || c.id === filter)
    .map((category) => ({ category, apps: apps.filter((a) => categoryOf(a) === category.id && matches(a)) }))
    .filter((section) => section.apps.length > 0);
}

/** Categories that have at least one app, with counts, for the filter chips. */
export function categoryCounts(apps: readonly AppInfo[]): { readonly category: CategoryInfo; readonly count: number }[] {
  return CATEGORIES.map((category) => ({ category, count: apps.filter((a) => categoryOf(a) === category.id).length })).filter(
    (c) => c.count > 0,
  );
}

export type DataTone = "ok" | "stale" | "error" | "waiting" | "idle";

export interface DataSummary {
  /** Worst state across the app's providers. */
  readonly tone: DataTone;
  readonly label: string;
  readonly simulated: boolean;
  /** Newest successful fetch across providers (ISO), if any. */
  readonly lastSuccess: string | null;
  readonly error: string | null;
}

const RANK: Record<DataTone, number> = { idle: 0, ok: 1, waiting: 2, stale: 3, error: 4 };

function toneOf(status: ProviderStatus): DataTone {
  switch (status.state) {
    case "error":
      return "error";
    case "pending":
      return "waiting";
    case "idle":
      return status.stale ? "stale" : "idle";
    default:
      return status.stale ? "stale" : "ok";
  }
}

const LABELS: Record<DataTone, string> = {
  ok: "Data fresh",
  stale: "Data stale",
  error: "Fetch failing",
  waiting: "Waiting for data",
  idle: "Not polling",
};

/** One line of data status for an app card; null for apps without providers. */
export function summarise(statuses: readonly ProviderStatus[] | undefined): DataSummary | null {
  if (!statuses || statuses.length === 0) return null;
  let tone: DataTone = "idle";
  let error: string | null = null;
  let lastSuccess: string | null = null;
  for (const status of statuses) {
    const t = toneOf(status);
    if (RANK[t] > RANK[tone]) tone = t;
    if (status.last_error && !error) error = status.last_error;
    if (status.last_success && (!lastSuccess || status.last_success > lastSuccess)) lastSuccess = status.last_success;
  }
  return { tone, label: LABELS[tone], simulated: statuses.some((s) => s.source === "simulated"), lastSuccess, error };
}

/** "3 min ago" / "in 12 min" relative to `now` (ms). */
export function relative(iso: string | null, now: number): string {
  if (!iso) return "—";
  const delta = new Date(iso).getTime() - now;
  const minutes = Math.round(Math.abs(delta) / 60000);
  const amount = minutes < 1 ? "<1 min" : minutes < 90 ? `${minutes} min` : `${Math.round(minutes / 60)} h`;
  return delta < 0 ? `${amount} ago` : `in ${amount}`;
}

/** Validates 7×7 "#"/"." pictograms from manifests; anything else falls back to a named glyph. */
export function validArt(art: readonly string[] | null | undefined): readonly string[] | null {
  if (!art || art.length !== 7) return null;
  return art.every((row) => row.length === 7 && /^[#.]+$/.test(row)) ? art : null;
}
