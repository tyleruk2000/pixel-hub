import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

const repoRoot = resolve(import.meta.dirname, "..", "..");

/** Distinct colours on the first device screen canvas (paper preview: only ink and page). */
async function screenColours(page: import("@playwright/test").Page): Promise<string[]> {
  return page.evaluate(() => {
    const canvas = document.querySelector<HTMLCanvasElement>('figure canvas[role="img"]');
    if (!canvas) throw new Error("no device screen");
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("no 2D context");
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    const colours = new Set<string>();
    for (let i = 0; i < data.length; i += 4) colours.add(`${data[i]},${data[i + 1]},${data[i + 2]}`);
    return [...colours].sort();
  });
}

async function logIn(page: import("@playwright/test").Page, path: string): Promise<void> {
  await page.goto(path);
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
}

test("a virtual e-paper display previews in black and white", async ({ page }) => {
  await logIn(page, "/devices");
  await expect(page.getByRole("heading", { name: "Devices" })).toBeVisible();
  await page.getByLabel("Profile").selectOption("eink-792x272");
  await page.getByLabel("Name").last().fill("E2E paper");
  await page.getByRole("button", { name: "Add virtual display" }).last().click();
  await expect(page.getByRole("heading", { name: "E2E paper" })).toBeVisible();
  await expect(page.getByText("● Live")).toBeVisible();
  await expect(page.getByRole("img", { name: /E2E paper: clock, 792 by 272 pixels/ })).toBeVisible();
  // Two tones only: the page and the ink of a 1-bit display.
  await expect.poll(() => screenColours(page)).toEqual(["232,228,216", "32,33,36"]);
});

test("the Python virtual device pairs by code and receives a frame", async ({ page }) => {
  test.setTimeout(90_000);
  const work = mkdtempSync(join(tmpdir(), "pixelhub-device-"));
  const baseURL = test.info().project.use.baseURL ?? "";
  const device = spawn(
    "uv",
    ["run", "pixelhub", "virtual-device", "--server", baseURL, "--profile", "eink-792x272", "--state", join(work, "token.json"), "--out", work, "--frames", "1"],
    { cwd: repoRoot, stdio: ["ignore", "pipe", "pipe"] },
  );
  let output = "";
  device.stdout.on("data", (chunk: Buffer) => {
    output += chunk.toString();
  });
  device.stderr.on("data", (chunk: Buffer) => {
    output += chunk.toString();
  });
  const exited = new Promise<number | null>((done) => {
    device.on("exit", done);
  });
  try {
    await expect.poll(() => /Pairing code: (\S+)/.exec(output)?.[1] ?? null, { timeout: 30_000 }).not.toBeNull();
    const code = /Pairing code: (\S+)/.exec(output)?.[1] ?? "";

    await logIn(page, "/devices");
    await expect(page.getByText("virtual-epaper", { exact: true })).toBeVisible(); // waiting to pair, code not shown
    await expect(page.getByText(code)).toHaveCount(0);
    await page.getByLabel("Code on the display").fill(code.toLowerCase());
    await page.getByLabel("Name", { exact: true }).first().fill("E2E device");
    await page.getByRole("button", { name: "Pair display" }).click();
    await expect(page.getByRole("heading", { name: "E2E device" })).toBeVisible();

    expect(await exited, output).toBe(0);
    expect(output).toContain("Frame 1 received");
    expect(readdirSync(work).some((name) => name.startsWith("frame-") && name.endsWith(".png"))).toBe(true);
    expect(existsSync(join(work, "token.json"))).toBe(true);
    await page.reload();
    await expect(page.getByText("Frames sent")).toBeVisible();
  } finally {
    device.kill();
  }
});
