import { expect, test } from "./helpers.ts";

// The landing page is being replaced by the management UI (Phase 2), so this
// only checks that `/` is served by the built frontend and renders without
// console errors, and that the backend it talks to reports healthy.
test("landing page loads without errors and the service is healthy", async ({ page, request }) => {
  const response = await page.goto("/");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveTitle(/PixelHub/);
  await expect(page.locator("#root")).not.toBeEmpty();

  const health = await request.get("/api/health");
  expect(health.ok()).toBe(true);
  expect((await health.json()) as unknown).toMatchObject({ status: "ok" });
});
