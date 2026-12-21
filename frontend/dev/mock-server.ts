/**
 * Development-only stand-in for the PixelHub service.
 *
 * Speaks the `/ws/display` protocol (docs/architecture.md) with a synthetic
 * clock and test pattern, answers `GET /api/health` and `GET /api/display`,
 * and serves the production build (with SPA fallback) when it exists.
 *
 *   node dev/mock-server.ts [--port 8080] [--glitch]
 *
 * `--glitch` periodically sends a malformed binary message and a repeated
 * hello so the client's robustness can be observed.
 */

import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { parseArgs } from "node:util";
import { WebSocketServer, type WebSocket } from "ws";

const { values: args } = parseArgs({
  options: {
    port: { type: "string", default: process.env.PORT ?? "8080" },
    host: { type: "string", default: "127.0.0.1" },
    static: { type: "string", default: resolve(import.meta.dirname, "../../src/pixelhub/web/static") },
    glitch: { type: "boolean", default: false },
  },
});

const DEFAULT_APP = "clock";
const BRIGHTNESS = 100;

// ── Framebuffer drawing ──────────────────────────────────────────────────────

type Rgb = readonly [number, number, number];

class Frame {
  readonly data: Uint8Array;
  readonly width: number;
  readonly height: number;

  constructor(width: number, height: number) {
    this.width = width;
    this.height = height;
    this.data = new Uint8Array(width * height * 3);
  }

  set(x: number, y: number, [r, g, b]: Rgb): void {
    if (x < 0 || y < 0 || x >= this.width || y >= this.height) return;
    const i = (y * this.width + x) * 3;
    this.data[i] = r;
    this.data[i + 1] = g;
    this.data[i + 2] = b;
  }

  rect(x: number, y: number, w: number, h: number, colour: Rgb): void {
    for (let yy = y; yy < y + h; yy++) for (let xx = x; xx < x + w; xx++) this.set(xx, yy, colour);
  }
}

/** Classic 5×7 font, column-major, bit 0 = top row. */
const FONT: Record<string, readonly number[]> = {
  " ": [0, 0, 0, 0, 0],
  "0": [0x3e, 0x51, 0x49, 0x45, 0x3e],
  "1": [0x00, 0x42, 0x7f, 0x40, 0x00],
  "2": [0x42, 0x61, 0x51, 0x49, 0x46],
  "3": [0x21, 0x41, 0x45, 0x4b, 0x31],
  "4": [0x18, 0x14, 0x12, 0x7f, 0x10],
  "5": [0x27, 0x45, 0x45, 0x45, 0x39],
  "6": [0x3c, 0x4a, 0x49, 0x49, 0x30],
  "7": [0x01, 0x71, 0x09, 0x05, 0x03],
  "8": [0x36, 0x49, 0x49, 0x49, 0x36],
  "9": [0x06, 0x49, 0x49, 0x29, 0x1e],
  ":": [0x00, 0x36, 0x36, 0x00, 0x00],
  "-": [0x08, 0x08, 0x08, 0x08, 0x08],
  ".": [0x00, 0x60, 0x60, 0x00, 0x00],
  "/": [0x20, 0x10, 0x08, 0x04, 0x02],
  "%": [0x23, 0x13, 0x08, 0x64, 0x62],
  "°": [0x00, 0x06, 0x09, 0x09, 0x06],
  A: [0x7e, 0x11, 0x11, 0x11, 0x7e],
  B: [0x7f, 0x49, 0x49, 0x49, 0x36],
  C: [0x3e, 0x41, 0x41, 0x41, 0x22],
  D: [0x7f, 0x41, 0x41, 0x22, 0x1c],
  E: [0x7f, 0x49, 0x49, 0x49, 0x41],
  F: [0x7f, 0x09, 0x09, 0x09, 0x01],
  G: [0x3e, 0x41, 0x49, 0x49, 0x7a],
  H: [0x7f, 0x08, 0x08, 0x08, 0x7f],
  I: [0x00, 0x41, 0x7f, 0x41, 0x00],
  J: [0x20, 0x40, 0x41, 0x3f, 0x01],
  K: [0x7f, 0x08, 0x14, 0x22, 0x41],
  L: [0x7f, 0x40, 0x40, 0x40, 0x40],
  M: [0x7f, 0x02, 0x0c, 0x02, 0x7f],
  N: [0x7f, 0x04, 0x08, 0x10, 0x7f],
  O: [0x3e, 0x41, 0x41, 0x41, 0x3e],
  P: [0x7f, 0x09, 0x09, 0x09, 0x06],
  Q: [0x3e, 0x41, 0x51, 0x21, 0x5e],
  R: [0x7f, 0x09, 0x19, 0x29, 0x46],
  S: [0x46, 0x49, 0x49, 0x49, 0x31],
  T: [0x01, 0x01, 0x7f, 0x01, 0x01],
  U: [0x3f, 0x40, 0x40, 0x40, 0x3f],
  V: [0x1f, 0x20, 0x40, 0x20, 0x1f],
  W: [0x3f, 0x40, 0x38, 0x40, 0x3f],
  X: [0x63, 0x14, 0x08, 0x14, 0x63],
  Y: [0x07, 0x08, 0x70, 0x08, 0x07],
  Z: [0x61, 0x51, 0x49, 0x45, 0x43],
};

function textWidth(text: string, scale = 1): number {
  return text.length === 0 ? 0 : (text.length * 6 - 1) * scale;
}

function drawText(frame: Frame, text: string, x: number, y: number, colour: Rgb, scale = 1): void {
  const upper = text.toUpperCase();
  for (let n = 0; n < upper.length; n++) {
    const glyph = FONT[upper.charAt(n)] ?? FONT[" "] ?? [];
    for (const [col, bits] of glyph.entries()) {
      for (let row = 0; row < 7; row++) {
        if (bits & (1 << row)) frame.rect(x + (n * 6 + col) * scale, y + row * scale, scale, scale, colour);
      }
    }
  }
}

function hue(h: number): Rgb {
  const f = (n: number) => {
    const k = (n + h * 6) % 6;
    return Math.round(255 * Math.max(0, Math.min(1, Math.abs(k - 3) - 1)));
  };
  return [f(5), f(3), f(1)];
}

const DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];
const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
const pad = (n: number) => String(n).padStart(2, "0");

function drawClock(frame: Frame, now: Date): void {
  const { width, height } = frame;
  drawText(frame, "PIXELHUB", 2, 2, [255, 56, 32]);
  const mock = "MOCK";
  drawText(frame, mock, width - textWidth(mock) - 2, 2, [70, 70, 70]);

  const hhmm = `${pad(now.getHours())}:${pad(now.getMinutes())}`;
  const ss = pad(now.getSeconds());
  const big = 3;
  const total = textWidth(hhmm, big) + 4 + textWidth(ss, 2);
  const x = Math.floor((width - total) / 2);
  const y = Math.floor(height / 2) - 17;
  drawText(frame, hhmm, x, y, [245, 240, 225], big);
  drawText(frame, ss, x + textWidth(hhmm, big) + 4, y + 7, [255, 176, 0], 2);

  const date = `${DAYS[now.getDay()] ?? ""} ${pad(now.getDate())} ${MONTHS[now.getMonth()] ?? ""} ${now.getFullYear()}`;
  drawText(frame, date, Math.floor((width - textWidth(date)) / 2), y + 27, [40, 190, 255]);

  const progress = Math.round(((now.getSeconds() + 1) / 60) * (width - 4));
  frame.rect(2, height - 6, width - 4, 2, [20, 20, 20]);
  frame.rect(2, height - 6, progress, 2, [255, 176, 0]);
  for (let px = 0; px < width; px++) frame.set(px, height - 2, hue(px / width));
}

function drawTestPattern(frame: Frame): void {
  const { width, height } = frame;
  const bars: Rgb[] = [
    [255, 255, 255], [255, 255, 0], [0, 255, 255], [0, 255, 0],
    [255, 0, 255], [255, 0, 0], [0, 0, 255], [0, 0, 0],
  ];
  const barHeight = Math.floor(height * 0.4);
  for (const [i, colour] of bars.entries()) {
    const x0 = Math.floor((i * width) / bars.length);
    const x1 = Math.floor(((i + 1) * width) / bars.length);
    frame.rect(x0, 0, x1 - x0, barHeight, colour);
  }
  const ramps: Rgb[] = [[1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]];
  for (const [i, [r, g, b]] of ramps.entries()) {
    for (let x = 0; x < width; x++) {
      const v = Math.round((x / (width - 1)) * 255);
      frame.rect(x, barHeight + i * 3, 1, 3, [r * v, g * v, b * v]);
    }
  }
  const checkerTop = barHeight + 13;
  for (let y = checkerTop; y < height; y++) {
    for (let x = 0; x < 16; x++) if ((x + y) % 2 === 0) frame.set(x, y, [255, 255, 255]);
  }
  const label = `${width}X${height}`;
  drawText(frame, label, Math.floor((width - textWidth(label)) / 2), checkerTop + 2, [255, 176, 0]);
  drawText(frame, "TEST", Math.floor((width - textWidth("TEST")) / 2), checkerTop + 11, [95, 211, 138]);
  for (let x = 0; x < width; x++) {
    frame.set(x, height - 1, [255, 0, 0]);
  }
  for (let y = 0; y < height; y++) {
    frame.set(width - 1, y, [0, 0, 255]);
  }
}

function render(app: string, width: number, height: number, now: Date): Uint8Array {
  const frame = new Frame(width, height);
  if (app === "testpattern") drawTestPattern(frame);
  else drawClock(frame, now);
  return frame.data;
}

// ── WebSocket stream ─────────────────────────────────────────────────────────

function dimension(raw: string | null, fallback: number): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 8 && n <= 512 ? n : fallback;
}

function stream(socket: WebSocket, request: IncomingMessage): void {
  const query = new URL(request.url ?? "/", "http://mock").searchParams;
  const app = query.get("app") ?? DEFAULT_APP;
  const width = dimension(query.get("w"), 128);
  const height = dimension(query.get("h"), 64);
  const hello = JSON.stringify({ type: "hello", protocol: 1, width, height, app, brightness: BRIGHTNESS });
  console.log(`client connected: app=${app} ${width}x${height}`);

  socket.send(hello);
  let last = render(app, width, height, new Date());
  socket.send(last);

  // Send a frame only when the picture changes, aligned to the next second.
  let timer: NodeJS.Timeout;
  const tick = () => {
    const next = render(app, width, height, new Date());
    if (Buffer.compare(next, last) !== 0) {
      last = next;
      socket.send(next);
    }
    timer = setTimeout(tick, 1000 - (Date.now() % 1000) + 5);
  };
  timer = setTimeout(tick, 1000 - (Date.now() % 1000) + 5);

  const glitch = args.glitch
    ? setInterval(() => {
        socket.send(new Uint8Array(100));
        socket.send(hello);
        socket.send(last);
      }, 7000)
    : undefined;

  socket.on("close", () => {
    clearTimeout(timer);
    clearInterval(glitch);
    console.log("client disconnected");
  });
}

// ── HTTP ─────────────────────────────────────────────────────────────────────

const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".json": "application/json",
};

function json(res: ServerResponse, body: unknown): void {
  res.writeHead(200, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
}

async function serveStatic(res: ServerResponse, pathname: string): Promise<void> {
  const root = resolve(args.static);
  let file = join(root, normalize(decodeURIComponent(pathname)));
  if (!file.startsWith(root)) {
    res.writeHead(403).end();
    return;
  }
  const info = await stat(file).catch(() => null);
  if (!info?.isFile()) file = join(root, "index.html"); // SPA fallback
  const index = await stat(file).catch(() => null);
  if (!index?.isFile()) {
    res.writeHead(404, { "content-type": "text/plain" }).end("No frontend build found. Run `npm run build`.\n");
    return;
  }
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" });
  createReadStream(file).pipe(res);
}

const server = createServer((req, res) => {
  const { pathname } = new URL(req.url ?? "/", "http://mock");
  if (pathname === "/api/health") {
    json(res, { status: "ok" });
  } else if (pathname === "/api/display") {
    json(res, { width: 128, height: 64, brightness: BRIGHTNESS, app: DEFAULT_APP });
  } else {
    serveStatic(res, pathname).catch((error: unknown) => {
      console.error(error);
      res.writeHead(500).end();
    });
  }
});

const wss = new WebSocketServer({ noServer: true });
server.on("upgrade", (request, socket, head) => {
  const { pathname } = new URL(request.url ?? "/", "http://mock");
  if (pathname !== "/ws/display") {
    socket.destroy();
    return;
  }
  wss.handleUpgrade(request, socket, head, (ws) => {
    stream(ws, request);
  });
});

server.listen(Number(args.port), args.host, () => {
  console.log(`PixelHub mock listening on http://${args.host}:${args.port} (static: ${args.static})`);
});
