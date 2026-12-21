import { readFile } from "node:fs/promises";
import { expect, test } from "./helpers.ts";

test("share and review local creations on one display", async ({ page, consoleErrors }, testInfo) => {
  await page.goto("/dashboards");
  await page.getByRole("button", { name: "Marketplace", exact: true }).click();
  const target = await page.request.post("/api/targets/virtual", { data: { profile: "lcd-800x480", name: "Creations test" } });
  const { id } = await target.json() as { id: string };
  const path = `/api/targets/${id}`;
  try {
    await page.reload();
    await page.getByRole("button", { name: "Marketplace", exact: true }).click();
    await page.getByRole("button", { name: "Creations", exact: true }).click();
    const panel = page.getByRole("region", { name: "Community creations" });
    await panel.getByLabel("Display for creations").selectOption(id);
    await expect(panel.getByRole("button", { name: "Medieval Kingdom" })).toBeVisible();
    await panel.screenshot({ path: testInfo.outputPath("creations.png") });
    await panel.getByRole("button", { name: "Medieval Kingdom" }).click();
    await expect(panel.getByRole("button", { name: "Save scene" })).toBeVisible();
    const config = async () => (await (await page.request.get(path + "/apps/living_city/config")).json()) as { inherited: boolean; config: Record<string, unknown> };
    expect((await config()).inherited).toBe(true);
    const download = page.waitForEvent("download");
    await panel.getByRole("button", { name: "Download scene" }).click();
    const file = await download;
    const buffer = await readFile(await file.path());
    expect(buffer.toString()).not.toMatch(/aircraft|panels|weather|Creations test/);
    await panel.getByRole("button", { name: "Back to creations" }).click();
    const input = panel.getByLabel("Choose a creation file");
    await input.setInputFiles({ name: "invalid.json", mimeType: "application/json", buffer: Buffer.from('{"token":"private"}') });
    await expect(panel.getByText(/unsupported settings/)).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await input.setInputFiles({ name: file.suggestedFilename(), mimeType: "application/json", buffer });
    await expect(panel.getByRole("button", { name: "Save scene" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await panel.screenshot({ path: testInfo.outputPath("creations-mobile.png") });
    await panel.getByRole("button", { name: "Save scene" }).click();
    await expect(panel.getByText(/Scene saved/)).toBeVisible();
    expect(await config()).toMatchObject({ inherited: false, config: { scene: "kingdom", layer: "fireflies" } });
    await panel.getByRole("button", { name: "Green phosphor" }).click();
    await panel.getByRole("button", { name: "Apply theme" }).click();
    await expect(panel.getByText("Display theme applied.")).toBeVisible();
    expect(await (await page.request.get(path)).json()).toMatchObject({ settings: { theme: "mint" } });
    await panel.getByRole("button", { name: /Weekly schedule/ }).click();
    await expect(panel.getByRole("button", { name: "Save as shared presets" })).toBeVisible();
    expect(consoleErrors).toEqual([]);
  } finally {
    await page.request.delete(path);
  }
});
