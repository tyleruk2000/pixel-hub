/** Framebuffer decoding: RGB888 from the wire to canvas RGBA, with brightness. */

/** Combined brightness factor (0–1) from the server's and the viewer's 0–100 settings. */
export function brightnessFactor(serverPercent: number, localPercent: number): number {
  const clamp = (v: number) => Math.min(100, Math.max(0, v)) / 100;
  return clamp(serverPercent) * clamp(localPercent);
}

/** 256-entry lookup table mapping a channel value to its dimmed value. */
export function brightnessLut(factor: number): Uint8Array {
  const lut = new Uint8Array(256);
  for (let v = 0; v < 256; v++) lut[v] = Math.round(v * factor);
  return lut;
}

export const IDENTITY_LUT = brightnessLut(1);

/**
 * Expands `rgb` (3 bytes per pixel) into `out` (4 bytes per pixel, opaque),
 * mapping every channel through `lut`. `out` must hold `rgb.length / 3 * 4` bytes.
 */
export function decodeFrame(rgb: Uint8Array, lut: Uint8Array, out: Uint8ClampedArray): void {
  const pixels = rgb.length / 3;
  if (!Number.isInteger(pixels) || out.length !== pixels * 4) {
    throw new RangeError(`cannot decode ${rgb.length} RGB bytes into ${out.length} RGBA bytes`);
  }
  for (let i = 0, o = 0; i < rgb.length; i += 3, o += 4) {
    out[o] = lut[rgb[i] as number] as number;
    out[o + 1] = lut[rgb[i + 1] as number] as number;
    out[o + 2] = lut[rgb[i + 2] as number] as number;
    out[o + 3] = 255;
  }
}
