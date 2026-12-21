import { expect, test } from "./helpers.ts";

test("a webhook source feeds a dashboard tile", async ({ page }) => {
  await page.goto("/settings");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();

  // Create a webhook source; its URL (with the token) is shown once.
  const sources = page.locator("section", { has: page.locator("#sources-title") });
  await sources.getByLabel("New source").selectOption("webhook");
  await sources.getByLabel("Name", { exact: true }).last().fill("E2E meter");
  await sources.getByRole("button", { name: "Add" }).click();
  const remember = sources.getByRole("switch", { name: "Keep last reading after restart" });
  await expect(remember).not.toBeChecked();
  await remember.click();
  await sources.getByRole("button", { name: "Save sources" }).click();
  await expect(sources.getByText("Saved and applied.")).toBeVisible();
  const url = await sources.getByRole("textbox", { name: "E2E meter webhook URL" }).inputValue();
  expect(url).toMatch(/\/api\/hooks\/e2e-meter\?token=/);

  // Another system posts to it: no session, only the token.
  const delivered = await page.request.post(url, { data: { power: 1234.6 }, headers: { cookie: "" } });
  expect(delivered.status()).toBe(202);
  const refused = await page.request.post(url.replace(/token=.*/, "token=wrong"), { data: {} });
  expect(refused.status()).toBe(403);

  await page.reload();
  await expect(remember).toBeChecked();

  // A tile bound to it shows the value in the editor's live preview.
  await page.goto("/apps/tiles");
  await expect(page.getByRole("heading", { name: "Dashboard tiles" })).toBeVisible();
  await page.getByRole("button", { name: "+ Page" }).click();
  await page.getByRole("button", { name: "+ Tile" }).click();
  const tile = page.getByRole("region", { name: "Tile 1" });
  await tile.getByLabel("Label").fill("Power");
  await tile.getByRole("radio", { name: "Custom source" }).click();
  await tile.getByLabel("Source", { exact: true }).selectOption("e2e-meter");
  await tile.getByLabel("Value").fill("power | round");
  await tile.getByLabel("Unit").fill("W");
  await expect(tile.getByTestId("tile-preview")).toHaveText("1235W");
  await expect(page.getByTestId("tile-value").first()).toContainText("1235");
  await tile.getByLabel("Shows as").selectOption({ label: "Progress ring" });
  await tile.getByLabel("Min", { exact: true }).fill("1000");
  await tile.getByLabel("Max", { exact: true }).fill("1500");
  await expect(tile.getByRole("img", { name: "47% of range" })).toBeVisible();
  await expect(tile.getByTestId("tile-preview")).toHaveText("1235W");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved and applied.")).toBeVisible();
});
