/** Pure helpers for editing the rotation playlist. */

import type { PlaylistItem } from "../api/types";

export function moveItem<T>(items: readonly T[], index: number, delta: -1 | 1): readonly T[] {
  const target = index + delta;
  if (index < 0 || index >= items.length || target < 0 || target >= items.length) return items;
  const next = [...items];
  const [item] = next.splice(index, 1);
  if (item === undefined) return items;
  next.splice(target, 0, item);
  return next;
}

export function removeItem<T>(items: readonly T[], index: number): readonly T[] {
  return items.filter((_, i) => i !== index);
}

export function addItem(items: readonly PlaylistItem[], app: string): readonly PlaylistItem[] {
  return [...items, { app, duration_s: null }];
}

export function setDuration(items: readonly PlaylistItem[], index: number, duration: number | null): readonly PlaylistItem[] {
  return items.map((item, i) => (i === index ? { ...item, duration_s: duration } : item));
}

/** Total seconds for one pass through the playlist. */
export function cycleSeconds(items: readonly PlaylistItem[], defaultDwell: number): number {
  return items.reduce((sum, item) => sum + (item.duration_s ?? defaultDwell), 0);
}
