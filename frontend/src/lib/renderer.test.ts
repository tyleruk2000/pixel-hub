import { afterEach, expect, it, vi } from "vitest";

import { computeLayout } from "./layout";
import { MatrixRenderer, type RenderInput } from "./renderer";

function panel() {
  const ctx = {
    createImageData: vi.fn((width: number, height: number) => ({
      width, height, data: new Uint8ClampedArray(width * height * 4),
    })),
    putImageData: vi.fn(),
    drawImage: vi.fn(),
    imageSmoothingEnabled: true,
    createPattern: vi.fn(() => ({})),
    createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    beginPath: vi.fn(), arc: vi.fn(), rect: vi.fn(), fill: vi.fn(), fillRect: vi.fn(),
  };
  return { ctx, canvas: { width: 0, height: 0, getContext: () => ctx } as unknown as HTMLCanvasElement };
}

function setup() {
  const led = panel();
  const glow = panel();
  const bitmap = panel();
  const createElement = vi.fn(() => panel().canvas).mockReturnValueOnce(bitmap.canvas);
  vi.stubGlobal("document", { createElement });
  return { led, glow, bitmap, renderer: new MatrixRenderer(led.canvas, glow.canvas) };
}

function input(columns = 1, rows = 1, zoom = 2): RenderInput {
  const layout = computeLayout({ columns, rows, zoom, devicePixelRatio: 1, viewportWidth: 800, viewportHeight: 480 });
  return { columns, rows, layout, brightness: 0.5, led: "square", gap: false, grid: false, rgb: null };
}

afterEach(() => vi.unstubAllGlobals());

it("keeps the visible panel and glow in sync and clears stale or malformed frames", () => {
  const { led, glow, bitmap, renderer } = setup();
  const frame = { ...input(), rgb: new Uint8Array([255, 0, 40]) };
  renderer.render(frame);
  const [image] = bitmap.ctx.createImageData.mock.results.map(result => result.value as ImageData);
  if (!image) throw new Error("No bitmap was allocated");
  expect(Array.from(image.data)).toEqual([128, 0, 20, 255]);
  expect(glow.ctx.putImageData).toHaveBeenCalledWith(image, 0, 0);
  expect(led.ctx.drawImage).toHaveBeenCalledWith(bitmap.canvas, 0, 0, 2, 2);
  expect(led.ctx.imageSmoothingEnabled).toBe(false);
  expect(led.ctx.createPattern).not.toHaveBeenCalled();
  for (const rgb of [null, new Uint8Array([255])]) {
    renderer.render({ ...frame, brightness: 1 });
    expect(Array.from(image.data)).toEqual([255, 0, 40, 255]);
    renderer.render({ ...frame, rgb });
    expect(Array.from(image.data)).toEqual([0, 0, 0, 255]);
  }
  expect(bitmap.ctx.createImageData).toHaveBeenCalledTimes(1);
  renderer.render(input(64, 32));
  expect(bitmap.ctx.createImageData).toHaveBeenCalledWith(64, 32);
  expect(glow.canvas).toMatchObject({ width: 64, height: 32 });
  expect(led.canvas).toMatchObject({ width: 128, height: 64 });
});

it("reuses lens patterns until geometry changes and draws only internal panel seams", () => {
  const { led, renderer } = setup();
  const frame = { ...input(128, 128, 10), grid: true, gap: true, led: "round" as const };
  renderer.render(frame);
  expect(led.ctx.fillRect).toHaveBeenCalledWith(639, 0, 2, 1280);
  expect(led.ctx.fillRect).toHaveBeenCalledWith(0, 639, 1280, 2);
  expect(led.ctx.fillRect).toHaveBeenCalledTimes(4);
  renderer.render(frame);
  expect(led.ctx.createPattern).toHaveBeenCalledTimes(2);
  renderer.render({ ...frame, led: "square" });
  expect(led.ctx.createPattern).toHaveBeenCalledTimes(4);
});

it("reports an unavailable drawing surface", () => {
  vi.stubGlobal("document", { createElement: () => ({ getContext: () => null }) });
  expect(() => new MatrixRenderer(panel().canvas, panel().canvas)).toThrow("2D canvas is not available");
});
