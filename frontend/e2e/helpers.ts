import { expect, test as base, type Page } from "@playwright/test";

/** A server framebuffer: RGB888, row-major. Plain arrays so it crosses `page.evaluate`. */
export interface ServerFrame {
  readonly width: number;
  readonly height: number;
  readonly app: string;
  readonly rgb: number[];
}

/**
 * The test fixture fails any test whose page logs a console error or throws.
 * Tests that expect an error can clear `consoleErrors` before finishing.
 */
export const test = base.extend<{ consoleErrors: string[] }>({
  consoleErrors: async ({ page }, use) => {
    const errors: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    page.on("pageerror", (error) => {
      errors.push(error.message);
    });
    await use(errors);
    expect(errors, "console errors on the page").toEqual([]);
  },
});

export { expect };

/** Opens `/ws/display` from inside the page and returns the hello and the first frame. */
export async function socketFrame(page: Page, app?: string): Promise<ServerFrame> {
  return page.evaluate(async (appId) => {
    const query = appId ? `?app=${encodeURIComponent(appId)}` : "";
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${scheme}://${location.host}/ws/display${query}`);
    socket.binaryType = "arraybuffer";
    try {
      return await new Promise<ServerFrame>((resolve, reject) => {
        let hello: { width: number; height: number; app: string } | null = null;
        socket.onerror = () => {
          reject(new Error("display socket failed"));
        };
        socket.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
          if (typeof event.data === "string") {
            const message = JSON.parse(event.data) as { type: string; width: number; height: number; app: string };
            if (message.type === "hello") hello = message;
            return;
          }
          if (!hello) {
            reject(new Error("binary frame before hello"));
            return;
          }
          resolve({ ...hello, rgb: Array.from(new Uint8Array(event.data)) });
        };
      });
    } finally {
      socket.close();
    }
  }, app);
}

/** Fetches `/api/display/frame.png` and decodes it to RGB without colour management. */
export async function pngFrame(page: Page, app?: string): Promise<{ width: number; height: number; rgb: number[] }> {
  return page.evaluate(async (appId) => {
    const query = appId ? `?app=${encodeURIComponent(appId)}` : "";
    const response = await fetch(`/api/display/frame.png${query}`);
    if (!response.ok) throw new Error(`frame.png: HTTP ${response.status}`);
    const bitmap = await createImageBitmap(await response.blob(), {
      colorSpaceConversion: "none",
      premultiplyAlpha: "none",
    });
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("no 2D context");
    ctx.drawImage(bitmap, 0, 0);
    const rgba = ctx.getImageData(0, 0, bitmap.width, bitmap.height).data;
    const rgb: number[] = [];
    for (let i = 0; i < rgba.length; i += 4) rgb.push(rgba[i] ?? 0, rgba[i + 1] ?? 0, rgba[i + 2] ?? 0);
    return { width: bitmap.width, height: bitmap.height, rgb };
  }, app);
}

/**
 * Compares the emulator canvas with a server frame and returns the number of
 * mismatching channels (0 means exact) plus the first few differences.
 *
 * `mode: "centre"` samples the centre device pixel of every LED cell, where
 * the LED body is unshaded: the expected value per channel is
 * `max(frame, offLed)`, because unlit LEDs are drawn as faint bodies with a
 * "lighten" blend. `mode: "plain"` (for views where each LED fills its cell
 * with no gap, shape or lens) expects every device pixel to equal the frame.
 */
export async function compareCanvas(
  page: Page,
  frame: ServerFrame,
  mode: "centre" | "plain",
  offLed = 0x16,
): Promise<{ cell: number; mismatches: number; examples: string[] }> {
  return page.evaluate(
    ({ frame, mode, offLed }) => {
      const canvas = document.querySelector<HTMLCanvasElement>('canvas[role="img"]');
      if (!canvas) throw new Error("matrix canvas not found");
      const cell = canvas.width / frame.width;
      if (!Number.isInteger(cell) || canvas.height !== frame.height * cell) {
        return { cell, mismatches: -1, examples: [`canvas ${canvas.width}x${canvas.height} is not a whole-cell multiple`] };
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("no 2D context");
      const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      let mismatches = 0;
      const examples: string[] = [];
      const check = (x: number, y: number, dx: number, dy: number) => {
        const i = ((y * cell + dy) * canvas.width + x * cell + dx) * 4;
        const j = (y * frame.width + x) * 3;
        for (let k = 0; k < 3; k++) {
          const server = frame.rgb[j + k] ?? -1;
          const expected = mode === "centre" ? Math.max(server, offLed) : server;
          const actual = pixels[i + k];
          if (actual !== expected) {
            mismatches++;
            if (examples.length < 5) examples.push(`led (${x},${y}) channel ${k}: canvas ${actual} expected ${expected}`);
          }
        }
      };
      for (let y = 0; y < frame.height; y++) {
        for (let x = 0; x < frame.width; x++) {
          if (mode === "centre") {
            check(x, y, Math.floor(cell / 2), Math.floor(cell / 2));
          } else {
            for (let dy = 0; dy < cell; dy++) for (let dx = 0; dx < cell; dx++) check(x, y, dx, dy);
          }
        }
      }
      return { cell, mismatches, examples };
    },
    { frame, mode, offLed },
  );
}

/** Number of channels in `frame` brighter than `threshold`; guards against comparing two black screens. */
export function litChannels(frame: { rgb: readonly number[] }, threshold = 0x16): number {
  return frame.rgb.filter((value) => value > threshold).length;
}
