import { readFile } from "node:fs/promises";
import { expect, test } from "./helpers.ts";

test("reviews community layouts without activating them and imports a private copy", async ({ page, consoleErrors }, testInfo) => {
  await page.goto("/dashboards");
  await page.getByRole("button", { name: "Marketplace", exact: true }).click();
  const panel = page.getByRole("region", { name: "Layout marketplace" });
  await expect(panel.getByRole("button", { name: /Clock studio/ })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("desktop-gallery.png") });
  await panel.getByRole("button", { name: /Clock studio/ }).click();
  const name = panel.getByLabel("New dashboard name");
  await expect(name).toHaveValue("Clock studio");
  await name.fill("Hidden studio name");
  const list = async () => (await (await page.request.get("/api/dashboards")).json()) as { id: string; name: string }[];
  expect((await list()).some((item) => item.name === "Hidden studio name")).toBe(false);
  await panel.getByRole("button", { name: "Create private copy" }).click();
  await expect(page.getByRole("heading", { name: "Hidden studio name" })).toBeVisible();
  await page.getByRole("link", { name: /All dashboards/ }).click();
  await page.getByRole("button", { name: "Marketplace", exact: true }).click();
  await panel.getByLabel("Published dashboard").selectOption({ label: "Hidden studio name" });
  const download = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Download layout" }).click();
  const saved = await download;
  const buffer = await readFile(await saved.path());
  expect(buffer.toString()).not.toContain("Hidden studio name");
  const input = panel.getByLabel("Choose a layout file");
  await page.setViewportSize({ width: 390, height: 844 });
  await input.setInputFiles({ name: "wrong.json", mimeType: "application/json", buffer: Buffer.from('{"access":"public"}') });
  await expect(panel.getByText(/Choose a PixelHub layout/)).toBeVisible();
  await input.setInputFiles({ name: saved.suggestedFilename(), mimeType: "application/json", buffer });
  await expect(name).toHaveValue("Shared layout");
  await page.screenshot({ path: testInfo.outputPath("mobile-review.png") });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await name.fill("Anonymous studio");
  await panel.getByRole("button", { name: "Create private copy" }).click();
  await expect(page.getByRole("heading", { name: "Anonymous studio" })).toBeVisible();
  const result = await page.request.get(`/api${new URL(page.url()).pathname}`);
  expect(await result.json()).toMatchObject({ dashboard: { access: "private", public_control: false }, link: null });
  expect(consoleErrors).toEqual([]);
});

test("a dashboard backup cannot silently enable public access", async ({ page, consoleErrors }) => {
  await page.goto("/dashboards");
  const payload = { name: "Imported backup", access: "public", public_control: true, pages: [{ id: "p1", name: "Test" }] };
  await page.getByLabel("Import a dashboard file").setInputFiles({
    name: "backup.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(payload)),
  });
  await expect(page.getByRole("heading", { name: payload.name })).toBeVisible();
  const result = await page.request.get(`/api${new URL(page.url()).pathname}`);
  expect(await result.json()).toMatchObject({ dashboard: { access: "private", public_control: false } });
  expect(consoleErrors).toEqual([]);
});

test("online gallery loads only on request and never assigns a screen", async ({ page, consoleErrors }, testInfo) => {
  await page.goto("/dashboards");
  await page.getByRole("button", { name: "Marketplace", exact: true }).waitFor();
  const response = await page.request.get("/api/dashboards/marketplace");
  expect(response.ok()).toBe(true);
  const entries = (await response.json()) as unknown[];
  let requests = 0;
  await page.route("**/api/dashboards/marketplace/catalogue", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    requests++;
    if (requests === 1) return route.fulfill({ status: 422, json: { detail: "Catalogue unavailable" } });
    return route.fulfill({ json: entries });
  });
  await page.getByRole("button", { name: "Marketplace", exact: true }).click();
  const panel = page.getByRole("region", { name: "Layout marketplace" });
  const online = panel.getByRole("button", { name: "Online", exact: true });
  await online.click();
  const load = panel.getByRole("button", { name: "Load catalogue" });
  await expect(load).toBeEnabled();
  expect(requests).toBe(0);
  await load.click();
  await expect(panel.getByText(/Catalogue unavailable/)).toBeVisible();
  expect(consoleErrors.every((error) => error.includes("422"))).toBe(true);
  consoleErrors.length = 0;
  await load.click();
  await expect(panel.getByText("4 layouts")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("online.png") });
  await page.setViewportSize({ width: 360, height: 800 });
  await panel.getByRole("button", { name: /Clock studio/ }).click();
  await expect(panel.getByLabel("New dashboard name")).toHaveValue("Clock studio");
  await panel.getByRole("button", { name: "Back to gallery" }).click();
  await expect(panel.getByText("4 layouts")).toBeVisible();
  await panel.getByLabel("Catalogue source").selectOption("custom");
  await expect(panel.getByLabel("Public HTTPS link")).toBeVisible();
  await expect(load).toBeDisabled();
  await page.screenshot({ path: testInfo.outputPath("custom.png") });
  await expect(panel.getByText("4 layouts")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
  expect(requests).toBe(2);
  expect(consoleErrors).toEqual([]);
});
