import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { chromium, defineConfig, devices } from "@playwright/test";
import { FIXED_TIME } from "./e2e/constants.ts";

/**
 * End-to-end tests against the real backend (`uv run pixelhub run`) serving the
 * production build in src/pixelhub/web/static. Build it first: `npm run build`.
 *
 * Every run starts from an empty data directory, so the `first-run` project
 * sets the location and clock before other specs open their own management sessions.
 *
 * Environment:
 *   PIXELHUB_E2E_PORT       port for the backend (default: a free port)
 *   PIXELHUB_E2E_DATA_DIR   data directory for the backend (default: a new temp dir)
 *   PIXELHUB_E2E_CHROMIUM   Chromium executable to use instead of Playwright's own
 *   CI                      set by CI services: retries, no server reuse
 */

const repoRoot = resolve(import.meta.dirname, "..");

// The config is evaluated by the runner and again by each worker. Values chosen
// here are stored in the environment, which workers inherit, so all agree.
function freePort(): string {
  const script =
    "const s=require('node:net').createServer();" +
    "s.listen(0,'127.0.0.1',()=>{process.stdout.write(String(s.address().port));s.close()})";
  return execFileSync(process.execPath, ["-e", script], { encoding: "utf8" }).trim();
}
process.env.PIXELHUB_E2E_PORT ??= freePort();
process.env.PIXELHUB_E2E_DATA_DIR ??= mkdtempSync(join(tmpdir(), "pixelhub-e2e-"));
const port = process.env.PIXELHUB_E2E_PORT;
const baseURL = `http://127.0.0.1:${port}`;

/**
 * Playwright normally runs the browser build it was released with
 * (`npx playwright install chromium`, as CI does). When that build is missing
 * but a Chromium is provided elsewhere, e.g. a preinstalled container image,
 * use it instead.
 */
function chromiumExecutable(): string | undefined {
  const override = process.env.PIXELHUB_E2E_CHROMIUM;
  if (override) return override;
  if (existsSync(chromium.executablePath())) return undefined;
  const preinstalled = "/opt/pw-browsers/chromium";
  return existsSync(preinstalled) ? preinstalled : undefined;
}
const executablePath = chromiumExecutable();

const isCI = Boolean(process.env.CI);

const browserUse = {
  ...devices["Desktop Chrome"],
  viewport: { width: 1280, height: 720 },
  deviceScaleFactor: 1,
  ...(executablePath ? { launchOptions: { executablePath } } : {}),
};

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  fullyParallel: true,
  forbidOnly: isCI,
  retries: isCI ? 1 : 0,
  reporter: isCI ? [["list"], ["html", { open: "never" }]] : "list",
  timeout: 30_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL,
    trace: "off",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "first-run",
      testMatch: /management\.spec\.ts/,
      use: browserUse,
    },
    {
      // Record fresh management health before the shared server receives test integrations.
      name: "landing",
      testMatch: /landing\.spec\.ts/,
      dependencies: ["first-run"],
      use: browserUse,
    },
    {
      name: "chromium",
      testIgnore: /(management|landing|automation)\.spec\.ts/,
      dependencies: ["landing"],
      use: browserUse,
    },
    {
      // Changes what the main display shows, so it runs after the specs that expect the clock.
      name: "automation",
      testMatch: /automation\.spec\.ts/,
      dependencies: ["chromium"],
      use: browserUse,
    },
  ],
  webServer: {
    command: `uv run pixelhub --log-level warning run --port ${port}`,
    cwd: repoRoot,
    url: `${baseURL}/api/health`,
    reuseExistingServer: false,
    timeout: 60_000,
    stdout: "pipe",
    stderr: "pipe",
    env: {
      PIXELHUB_FIXED_TIME: FIXED_TIME,
      PIXELHUB_DATA_DIR: process.env.PIXELHUB_E2E_DATA_DIR,
    },
  },
});
