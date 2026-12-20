import { expect, test } from "./helpers.ts";

test.use({ viewport: { width: 360, height: 800 } });

test("phone catalogue filters work with search and survive a wider viewport", async ({ page }) => {
  await page.goto("/apps");
  const filter = page.getByRole("combobox", { name: "Filter by category" });
  await expect(filter).toBeInViewport({ ratio: 1 });
  await filter.selectOption("diagnostics");
  await expect(page.getByRole("heading", { name: "Diagnostics", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Weather", exact: true })).toBeHidden();
  await page.getByRole("searchbox", { name: "Find an app" }).fill("unmatched-name");
  await expect(page.getByText("No matching apps.")).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(page.getByRole("button", { name: /^Diagnostics/ })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(page.getByRole("heading", { name: "Weather", exact: true, level: 2 })).toBeVisible();
});

test("phone inventory filters and actions stay inside the display list", async ({ page }) => {
  await page.goto("/devices");
  const filter = page.getByRole("combobox", { name: "Display types" });
  await expect(filter).toBeInViewport({ ratio: 1 });
  await filter.selectOption("main");
  const row = page.getByRole("listitem").filter({ has: page.locator('a[href="/devices/main"]') });
  await expect(row.getByRole("link", { name: /^Schedule for/ })).toHaveAttribute("href", "/automation?screen=main");
  await expect(row.getByRole("link", { name: /^Manage/ })).toBeVisible();
  await page.getByRole("searchbox", { name: "Find a display" }).fill("unmatched-name");
  await expect(row).toHaveCount(0);
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(filter).toHaveValue("all");
  await expect(row).toBeVisible();
  await page.getByRole("link", { name: "Pair physical display" }).click();
  await expect(page.getByLabel("Code on the display")).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});
