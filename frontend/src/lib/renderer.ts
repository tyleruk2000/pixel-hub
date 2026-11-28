/**
 * Canvas renderer for the virtual matrix.
 *
 * Per draw it decodes the frame once into a tiny `columns × rows` bitmap,
 * scales it up with smoothing disabled (so each framebuffer pixel becomes one
 * solid `cell × cell` block), then fills two pre-rendered one-cell patterns
 * over the whole canvas: faint "off" LED bodies, and the dark pitch mask with
 * lens shading. The cost is a handful of draw calls regardless of resolution.
 */

import { brightnessLut, decodeFrame } from "./frame";
import type { Layout } from "./layout";
import { isPlainBitmap, ledGeometry, panelBoundaries, type LedGeometry } from "./led";
import type { LedShape } from "./options";

/** Pixels per physical HUB75 panel edge; grid lines mark these boundaries. */
export const PANEL_SIZE = 64;

const GAP_COLOUR = "#040404";
const OFF_LED_COLOUR = "#161616";
const GRID_COLOUR = "rgba(255, 168, 38, 0.5)";

export interface RenderInput {
  /** RGB888 frame of `columns * rows * 3` bytes, or `null` for a dark panel. */
  readonly rgb: Uint8Array | null;
  readonly columns: number;
  readonly rows: number;
  readonly layout: Layout;
  readonly led: LedShape;
  readonly gap: boolean;
  readonly grid: boolean;
  /** Combined brightness factor, 0–1. */
  readonly brightness: number;
}

interface Patterns {
  readonly key: string;
  readonly off: CanvasPattern | null;
  readonly mask: CanvasPattern | null;
}

function context2d(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
  const ctx = canvas.getContext("2d", { alpha: false });
  if (!ctx) throw new Error("2D canvas is not available");
  return ctx;
}

function tileCanvas(size: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const tile = document.createElement("canvas");
  tile.width = size;
  tile.height = size;
  const ctx = tile.getContext("2d");
  if (!ctx) throw new Error("2D canvas is not available");
  return [tile, ctx];
}

function ledPath(ctx: CanvasRenderingContext2D, g: LedGeometry): void {
  ctx.beginPath();
  if (g.round) {
    const r = g.size / 2;
    ctx.arc(g.inset + r, g.inset + r, r, 0, Math.PI * 2);
  } else {
    ctx.rect(g.inset, g.inset, g.size, g.size);
  }
}

function buildPatterns(target: CanvasRenderingContext2D, g: LedGeometry, key: string): Patterns {
  if (isPlainBitmap(g)) return { key, off: null, mask: null };

  const [offTile, off] = tileCanvas(g.cell);
  off.fillStyle = OFF_LED_COLOUR;
  ledPath(off, g);
  off.fill();

  const [maskTile, mask] = tileCanvas(g.cell);
  mask.fillStyle = GAP_COLOUR;
  mask.fillRect(0, 0, g.cell, g.cell);
  mask.globalCompositeOperation = "destination-out";
  ledPath(mask, g);
  mask.fill();
  if (g.lens) {
    // Darken the LED rim slightly so each lit LED reads as a small lens.
    mask.globalCompositeOperation = "source-over";
    const c = g.inset + g.size / 2;
    const shade = mask.createRadialGradient(c, c, g.size * 0.18, c, c, g.size * (g.round ? 0.5 : 0.72));
    shade.addColorStop(0, "rgba(0, 0, 0, 0)");
    shade.addColorStop(1, "rgba(0, 0, 0, 0.38)");
    mask.fillStyle = shade;
    ledPath(mask, g);
    mask.fill();
  }

  return {
    key,
    off: target.createPattern(offTile, "repeat"),
    mask: target.createPattern(maskTile, "repeat"),
  };
}

export class MatrixRenderer {
  private readonly canvas: HTMLCanvasElement;
  private readonly glow: HTMLCanvasElement;
  private readonly ctx: CanvasRenderingContext2D;
  private readonly glowCtx: CanvasRenderingContext2D;
  private readonly bitmap = document.createElement("canvas");
  private readonly bitmapCtx = context2d(this.bitmap);
  private image: ImageData | null = null;
  private lut: { factor: number; table: Uint8Array } | null = null;
  private patterns: Patterns | null = null;

  /**
   * @param canvas the visible LED canvas
   * @param glow a canvas that receives the plain bitmap; CSS scales and blurs it
   */
  constructor(canvas: HTMLCanvasElement, glow: HTMLCanvasElement) {
    this.canvas = canvas;
    this.glow = glow;
    this.ctx = context2d(canvas);
    this.glowCtx = context2d(glow);
  }

  render(input: RenderInput): void {
    const { columns, rows, layout } = input;
    const image = this.prepareBitmap(input);

    if (this.canvas.width !== layout.width || this.canvas.height !== layout.height) {
      this.canvas.width = layout.width;
      this.canvas.height = layout.height;
    }
    const ctx = this.ctx;
    ctx.globalCompositeOperation = "source-over";
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(this.bitmap, 0, 0, layout.width, layout.height);

    const g = ledGeometry(layout.cell, input.led, input.gap);
    const patterns = this.patternsFor(g, `${g.cell}:${input.led}:${input.gap}`);
    if (patterns.off) {
      // "lighten" keeps lit colours exact and lets unlit LEDs show as dark bodies.
      ctx.globalCompositeOperation = "lighten";
      ctx.fillStyle = patterns.off;
      ctx.fillRect(0, 0, layout.width, layout.height);
      ctx.globalCompositeOperation = "source-over";
    }
    if (patterns.mask) {
      ctx.fillStyle = patterns.mask;
      ctx.fillRect(0, 0, layout.width, layout.height);
    }
    if (input.grid) this.drawGrid(columns, rows, g, layout);

    if (this.glow.width !== columns || this.glow.height !== rows) {
      this.glow.width = columns;
      this.glow.height = rows;
    }
    this.glowCtx.putImageData(image, 0, 0);
  }

  private prepareBitmap(input: RenderInput): ImageData {
    const { columns, rows } = input;
    if (this.bitmap.width !== columns || this.bitmap.height !== rows) {
      this.bitmap.width = columns;
      this.bitmap.height = rows;
    }
    if (this.image?.width !== columns || this.image.height !== rows) {
      this.image = this.bitmapCtx.createImageData(columns, rows);
    }
    const image = this.image;
    if (input.rgb && input.rgb.length === columns * rows * 3) {
      if (this.lut?.factor !== input.brightness) {
        this.lut = { factor: input.brightness, table: brightnessLut(input.brightness) };
      }
      decodeFrame(input.rgb, this.lut.table, image.data);
    } else {
      image.data.fill(0);
      for (let a = 3; a < image.data.length; a += 4) image.data[a] = 255;
    }
    this.bitmapCtx.putImageData(image, 0, 0);
    return image;
  }

  private patternsFor(g: LedGeometry, key: string): Patterns {
    if (this.patterns?.key !== key) this.patterns = buildPatterns(this.ctx, g, key);
    return this.patterns;
  }

  private drawGrid(columns: number, rows: number, g: LedGeometry, layout: Layout): void {
    const ctx = this.ctx;
    ctx.fillStyle = GRID_COLOUR;
    for (const [start, end] of panelBoundaries(columns, PANEL_SIZE, g)) {
      ctx.fillRect(start, 0, end - start, layout.height);
    }
    for (const [start, end] of panelBoundaries(rows, PANEL_SIZE, g)) {
      ctx.fillRect(0, start, layout.width, end - start);
    }
  }
}
