import { expect, test } from "./helpers.ts";

// `/` is the management UI: after first-run setup an anonymous visitor gets the
// login screen, without console errors, and the service reports healthy.
test("management UI asks anonymous visitors to log in", async ({ page, request, consoleErrors }) => {
  const response = await page.goto("/");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveTitle(/PixelHub/);
  await expect(page.getByRole("heading", { name: "Log in" })).toBeVisible();
  expect(consoleErrors).toEqual([]);

  const health = await request.get("/api/health");
  expect(health.ok()).toBe(true);
  expect((await health.json()) as unknown).toMatchObject({ status: "ok" });
});
