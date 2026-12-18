import { expect, test } from "./helpers.ts";

test("a new browser opens management directly", async ({ page, request, consoleErrors }) => {
  const response = await page.goto("/");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveTitle(/PixelHub/);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  expect(consoleErrors).toEqual([]);

  const health = await request.get("/api/health");
  expect(health.ok()).toBe(true);
  expect((await health.json()) as unknown).toMatchObject({ status: "ok" });
});
