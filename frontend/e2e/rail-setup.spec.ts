import { expect, test } from "./helpers.ts";

test("rail setup opens a named credential preset without exposing its value", async ({ page }) => {
  await page.goto("/apps/uk_rail");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await page.getByRole("link", { name: "Set up rail API key", exact: true }).click();
  const panel = page.getByRole("region", { name: "API credentials", exact: true });
  await expect(panel).toBeInViewport();
  await expect(panel.getByLabel("Name", { exact: true })).toHaveValue("rdm_ldb_api_key");
  await panel.getByLabel("Value", { exact: true }).fill("fixture-rail-key-not-real");
  await panel.getByRole("button", { name: "Store", exact: true }).click();
  await expect(panel.getByText("rdm_ldb_api_key stored.", { exact: true })).toBeVisible();
  await expect(panel.getByLabel("Value", { exact: true })).toHaveValue("");
  const records = await (await page.request.get("/api/settings/secrets")).json() as { name: string; updated_at: string }[];
  expect(records.some((record) => record.name === "rdm_ldb_api_key")).toBe(true);
  expect(JSON.stringify(records)).not.toContain("fixture-rail-key-not-real");
  await page.request.delete("/api/settings/secrets/rdm_ldb_api_key", { data: {} });
});

test("rail setup distinguishes screen stations from the shared key on both display editors", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  const added = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name: "Hall trains" } });
  const { id } = await added.json() as { id: string };
  const setup = page.getByRole("link", { name: "Set up rail API key" });
  await page.goto(`/apps/uk_rail?screen=${id}`);
  await expect(page.getByText(/WNT for Wandsworth Town/)).toBeVisible();
  await expect(page.getByText(/API key and data mode are shared/)).toBeVisible();
  await setup.click();
  await expect(page.getByRole("region", { name: "API credentials" }).getByLabel("Name", { exact: true })).toHaveValue("rdm_ldb_api_key");
  await page.goto(`/devices/${id}`);
  await page.getByLabel("Application to configure").selectOption("uk_rail");
  await expect(setup).toHaveAttribute("href", "/settings?credential=rdm_ldb_api_key#credentials");
  await expect(page.getByText(/WNT for Wandsworth Town/)).toBeVisible();
});
