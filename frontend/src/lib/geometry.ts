/** Matrix size helpers: panels × chain ↔ total pixels. */

export interface PanelLayout {
  readonly panelWidth: number;
  readonly panelHeight: number;
  /** Panels side by side (daisy-chained). */
  readonly chain: number;
  /** Rows of panels stacked vertically. */
  readonly rows: number;
}

export const PANEL_SIZES: readonly number[] = [16, 32, 64, 128];
export const MIN_SIZE = 8;
export const MAX_SIZE = 512;

export function totalSize(layout: PanelLayout): { width: number; height: number } {
  return { width: layout.panelWidth * layout.chain, height: layout.panelHeight * layout.rows };
}

/** Best guess of the panel layout behind a total size (prefers square 64 px panels). */
export function guessLayout(width: number, height: number): PanelLayout {
  const panelHeight = [64, 32, 16, 128].find((p) => height % p === 0 && height >= p) ?? height;
  const panelWidth = [panelHeight, 64, 32, 128, 16].find((p) => width % p === 0 && width >= p) ?? width;
  return { panelWidth, panelHeight, chain: width / panelWidth, rows: height / panelHeight };
}

export function sizeError(width: number, height: number): string | null {
  for (const [name, value] of [
    ["Width", width],
    ["Height", height],
  ] as const) {
    if (!Number.isInteger(value)) return `${name} must be a whole number.`;
    if (value < MIN_SIZE || value > MAX_SIZE) return `${name} must be ${MIN_SIZE}–${MAX_SIZE} pixels.`;
  }
  return null;
}
