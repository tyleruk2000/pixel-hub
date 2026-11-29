import { chromium } from "@playwright/test";
import { readFileSync, existsSync } from "node:fs";
const SP = process.argv[2];
const base = "http://127.0.0.1:38777";
const out = `${SP}/platform`;
const exe = existsSync("/opt/pw-browsers/chromium") ? "/opt/pw-browsers/chromium" : undefined;
const browser = await chromium.launch(exe ? { executablePath: exe } : {});
const setup = async (page) => {
  const code = readFileSync(`${SP}/shotdata/setup-code`, "utf8").trim();
  const r = await page.request.post(`${base}/api/setup`, { data: { code, password: "correct horse battery" } });
  if (!r.ok()) throw new Error(await r.text());
};
const login = async (page) => {
  const r = await page.request.post(`${base}/api/session`, { data: { password: "correct horse battery" } });
  if (!r.ok()) throw new Error(await r.text());
};
let first = true;
for (const [w, h, tag] of [[1400, 900, "desktop"], [390, 844, "phone"]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1, userAgent: tag === "phone" ? "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1" : undefined });
  const page = await ctx.newPage();
  if (first) { await setup(page); first = false; } else { await login(page); }
  await page.request.put(`${base}/api/settings/general`, { data: { timezone: "Europe/London", location: { name: "London", latitude: 51.5, longitude: -0.12 }, units: "metric", hour_format: 24 } });
  // HTTPS on
  await page.request.put(`${base}/api/settings/https`, { data: { enabled: true, port: 38778, mode: "generated" } });
  await page.goto(`${base}/settings`);
  const https = page.locator("section", { has: page.getByRole("heading", { name: "Security · HTTPS" }) });
  await https.scrollIntoViewIfNeeded();
  await page.waitForTimeout(400);
  await https.screenshot({ path: `${out}/https-settings-${tag}.png` });
  await page.screenshot({ path: `${out}/settings-page-${tag}.png`, fullPage: false });
  // backup dialog
  await page.getByRole("button", { name: "Download backup…" }).click();
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/backup-dialog-${tag}.png` });
  await page.keyboard.press("Escape");
  // timers app with actions
  await page.request.post(`${base}/api/apps/timers/actions/start`, { data: {} });
  await page.goto(`${base}/apps/timers`);
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${out}/app-actions-${tag}.png`, fullPage: tag === "desktop" ? false : true });
  // f1 app
  await page.goto(`${base}/apps/f1`);
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${out}/app-actions-f1-${tag}.png` });
  // overview with timers showing
  await page.request.post(`${base}/api/display/active`, { data: { app: "timers" } });
  await page.goto(`${base}/`);
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${out}/overview-actions-${tag}.png` });
  await page.request.delete(`${base}/api/display/active`, { headers: { "Content-Type": "application/json" } });
  await page.request.post(`${base}/api/apps/timers/actions/reset`, { data: {} });
  // devices flasher card
  await page.goto(`${base}/devices`);
  await page.waitForTimeout(600);
  await page.screenshot({ path: `${out}/devices-${tag}.png`, fullPage: true });
  await ctx.close();
}
await browser.close();
