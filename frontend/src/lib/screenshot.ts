/** PNG export of the emulator, either as displayed or as the raw 1:1 framebuffer. */

import { decodeFrame, IDENTITY_LUT } from "./frame";
import { fileTimestamp } from "./format";

/** Matches the CSS applied to the glow layer in `MatrixCanvas`. */
export interface GlowStyle {
  readonly blurPx: number;
  readonly opacity: number;
}

function toPngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error("PNG encoding failed"));
    }, "image/png");
  });
}

function download(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  // Give the browser a moment to start the download before revoking.
  window.setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 1000);
}

function filename(app: string, suffix: string): string {
  const name = app.replace(/[^a-z0-9_-]+/gi, "-") || "display";
  return `pixelhub-${name}-${fileTimestamp(new Date())}${suffix}.png`;
}

/** Saves the LED canvas at device resolution, with the glow composited if enabled. */
export async function saveDisplayed(
  matrix: HTMLCanvasElement,
  glowLayer: HTMLCanvasElement,
  glow: GlowStyle | null,
  app: string,
): Promise<void> {
  const out = document.createElement("canvas");
  out.width = matrix.width;
  out.height = matrix.height;
  const ctx = out.getContext("2d");
  if (!ctx) throw new Error("2D canvas is not available");
  ctx.drawImage(matrix, 0, 0);
  if (glow) {
    ctx.globalCompositeOperation = "screen";
    ctx.globalAlpha = glow.opacity;
    ctx.filter = `blur(${glow.blurPx}px)`;
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(glowLayer, 0, 0, out.width, out.height);
  }
  download(await toPngBlob(out), filename(app, ""));
}

/** Saves the framebuffer exactly as received: one PNG pixel per LED, no brightness applied. */
export async function saveRaw(rgb: Uint8Array, columns: number, rows: number, app: string): Promise<void> {
  const out = document.createElement("canvas");
  out.width = columns;
  out.height = rows;
  const ctx = out.getContext("2d");
  if (!ctx) throw new Error("2D canvas is not available");
  const image = ctx.createImageData(columns, rows);
  decodeFrame(rgb, IDENTITY_LUT, image.data);
  ctx.putImageData(image, 0, 0);
  download(await toPngBlob(out), filename(app, "-raw"));
}
