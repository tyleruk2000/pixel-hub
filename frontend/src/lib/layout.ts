/**
 * Integer-cell layout maths. Every framebuffer pixel becomes one LED cell of
 * `cell` *device* pixels, so cell edges always land on physical pixels.
 */

/** `"fit"`, or a fixed number of CSS pixels per LED. */
export type Zoom = "fit" | number;

export const MAX_ZOOM = 64;

export interface LayoutInput {
  /** Available area in device pixels. */
  readonly viewportWidth: number;
  readonly viewportHeight: number;
  readonly devicePixelRatio: number;
  /** Framebuffer size in pixels. */
  readonly columns: number;
  readonly rows: number;
  readonly zoom: Zoom;
}

export interface Layout {
  /** Device pixels per LED; always an integer ≥ 1. */
  readonly cell: number;
  /** Canvas backing-store size in device pixels. */
  readonly width: number;
  readonly height: number;
  /** Canvas element size and offset in CSS pixels (offset is device-pixel aligned). */
  readonly cssWidth: number;
  readonly cssHeight: number;
  readonly offsetX: number;
  readonly offsetY: number;
  /** Effective CSS pixels per LED, for display. */
  readonly cssZoom: number;
}

/** Largest integer cell (device px) at which the framebuffer fits; at least 1. */
export function fitCell(viewportWidth: number, viewportHeight: number, columns: number, rows: number): number {
  const cell = Math.floor(Math.min(viewportWidth / columns, viewportHeight / rows));
  return Math.max(1, cell);
}

export function computeLayout(input: LayoutInput): Layout {
  const { viewportWidth, viewportHeight, columns, rows, zoom } = input;
  const dpr = input.devicePixelRatio > 0 ? input.devicePixelRatio : 1;
  const cell =
    zoom === "fit"
      ? fitCell(viewportWidth, viewportHeight, columns, rows)
      : Math.max(1, Math.round(zoom * dpr));
  const width = columns * cell;
  const height = rows * cell;
  return {
    cell,
    width,
    height,
    cssWidth: width / dpr,
    cssHeight: height / dpr,
    offsetX: Math.max(0, Math.floor((viewportWidth - width) / 2)) / dpr,
    offsetY: Math.max(0, Math.floor((viewportHeight - height) / 2)) / dpr,
    cssZoom: cell / dpr,
  };
}

/** Next integer CSS zoom step from the current effective zoom (`direction` ±1). */
export function stepZoom(cssZoom: number, direction: 1 | -1): number {
  const next = direction > 0 ? Math.floor(cssZoom + 1e-6) + 1 : Math.ceil(cssZoom - 1e-6) - 1;
  return Math.min(MAX_ZOOM, Math.max(1, next));
}
