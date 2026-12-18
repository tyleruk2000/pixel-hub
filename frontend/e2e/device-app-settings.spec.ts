import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

test("app settings belong to the selected display and can return to shared defaults", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/devices");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();
  const first = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name: "Tokyo clock" } });
  expect(first.status()).toBe(201);
  const target = await first.json() as { id: string };
  const second = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name: "Shared clock" } });
  const other = await second.json() as { id: string };
  const original = await (await page.request.get("/api/apps/clock")).json() as { config: Record<string, unknown> };
  await page.goto(`/devices/${target.id}`);
  const panel = page.getByRole("region", { name: "App settings for this display", exact: true });
  await expect(panel.getByText("Using shared settings", { exact: true })).toBeVisible();
  await panel.getByLabel("Timezone", { exact: true }).selectOption("Asia/Tokyo");
  await panel.getByRole("button", { name: "Save for this display", exact: true }).click();
  await expect(panel.getByText("Custom settings for Tokyo clock", { exact: true })).toBeVisible();
  await expect(panel.getByText("Saved for this display only.", { exact: true })).toBeVisible();
  const shared = await (await page.request.get("/api/apps/clock")).json() as { config: Record<string, unknown> };
  expect(shared.config).toEqual(original.config);
  const unaffected = await (await page.request.get(`/api/targets/${other.id}/apps/clock/config`)).json() as { config: Record<string, unknown>; inherited: boolean };
  expect(unaffected).toEqual({ config: original.config, inherited: true });
  await page.reload();
  await expect(panel.getByLabel("Timezone", { exact: true })).toHaveValue("Asia/Tokyo");
  page.once("dialog", (dialog) => dialog.accept());
  await panel.getByRole("button", { name: "Use shared settings", exact: true }).click();
  await expect(panel.getByText("Using shared settings", { exact: true })).toBeVisible();
  await expect(panel.getByLabel("Timezone", { exact: true })).toHaveValue(typeof original.config.timezone === "string" ? original.config.timezone : "");
});

test("a disabled saved app is labelled truthfully in a display assignment", async ({ page }) => {
  await page.goto("/devices");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();
  const response = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name: "Disabled app display" } });
  const target = await response.json() as { id: string };
  const assigned = await page.request.put(`/api/targets/${target.id}`, { data: { name: "Disabled app display", assignment: { kind: "app", app: "message" } } });
  expect(assigned.ok()).toBe(true);
  const original = await (await page.request.get("/api/apps/message")).json() as { enabled: boolean };
  try {
    await page.request.put("/api/apps/message/enabled", { data: { enabled: false } });
    await page.goto(`/devices/${target.id}`);
    const selected = page.getByRole("combobox", { name: "App", exact: true });
    await expect(selected).toHaveValue("message");
    await expect(selected.locator("option:checked")).toContainText("disabled");
  } finally {
    await page.request.put("/api/apps/message/enabled", { data: { enabled: original.enabled } });
  }
});
