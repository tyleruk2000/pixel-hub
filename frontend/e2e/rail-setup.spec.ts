import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

test("rail setup opens a named credential preset without exposing its value", async ({ page }) => {
  await page.goto("/apps/uk_rail");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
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
