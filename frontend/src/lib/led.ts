/** Geometry of one simulated LED inside its integer cell. */

import type { LedShape } from "./options";

export interface LedGeometry {
  /** Cell size in device pixels. */
  readonly cell: number;
  /** Device pixels of dark gap per cell (split before/after the LED). */
  readonly gap: number;
  /** Offset of the LED from the cell's top/left edge. */
  readonly inset: number;
  /** LED width/height in device pixels. */
  readonly size: number;
  /** Whether the LED is drawn as a disc (only when there are enough pixels for one). */
  readonly round: boolean;
  /** Whether a soft lens shading is worth drawing at this size. */
  readonly lens: boolean;
}

/** Fraction of the pitch left dark between LEDs on a typical P2.5–P4 panel. */
const GAP_RATIO = 0.22;
const MIN_ROUND_CELL = 4;
const MIN_LENS_CELL = 8;

export function ledGeometry(cell: number, shape: LedShape, withGap: boolean): LedGeometry {
  const gap = withGap && cell >= 3 ? Math.max(1, Math.round(cell * GAP_RATIO)) : 0;
  const size = cell - gap;
  return {
    cell,
    gap,
    inset: Math.floor(gap / 2),
    size,
    round: shape === "round" && cell >= MIN_ROUND_CELL,
    lens: size >= MIN_LENS_CELL,
  };
}

/** True when the LED fills its whole cell, i.e. the plain scaled bitmap is already exact. */
export function isPlainBitmap(geometry: LedGeometry): boolean {
  return geometry.gap === 0 && !geometry.round && !geometry.lens;
}

/** Device-pixel spans `[start, end)` of panel boundaries along one axis. */
export function panelBoundaries(pixels: number, panelSize: number, geometry: LedGeometry): [number, number][] {
  const width = Math.max(1, geometry.gap);
  const spans: [number, number][] = [];
  for (let p = panelSize; p < pixels; p += panelSize) {
    // The gap straddling a cell boundary is the tail of one cell plus the head of the next.
    const start = p * geometry.cell - (geometry.gap - geometry.inset || 1);
    spans.push([start, start + width]);
  }
  return spans;
}
