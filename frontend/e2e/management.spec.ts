import { FIXED_CLOCK_TEXT } from "./constants.ts";
import { expect, test } from "./helpers.ts";

// One server, one story: these run in order against a fresh data directory.
test.describe.configure({ mode: "serial" });

const MANAGEMENT_ENDPOINTS = ["/api/apps", "/api/system", "/api/events", "/api/settings/general", "/api/settings/backup"];

test("anonymous callers cannot reach the management API", async ({ request }) => {
  for (const path of MANAGEMENT_ENDPOINTS) {
    expect((await request.get(path)).status(), path).toBe(401);
  }
  const write = await request.put("/api/display/settings", { data: { width: 64, height: 64, brightness: 10, rotation: 0 } });
  expect(write.status()).toBe(401);
  const crossSite = await request.post("/api/session", { data: {}, headers: { Origin: "https://untrusted.invalid" } });
  expect(crossSite.status()).toBe(403);
  // Display endpoints stay public and read-only; health is trimmed.
  expect((await (await request.get("/api/health")).json()) as unknown).toEqual({ status: "ok", version: expect.any(String) as unknown });
  expect((await (await request.get("/api/display")).json()) as unknown).toMatchObject({ active_app: "clock" });
});

test("first run offers optional location and time without a password", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Where is this display?" })).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Skip for now" })).toBeVisible();
  await page.getByLabel("Time zone").selectOption("Europe/London");
  await page.getByLabel("Place name").fill("London");
  await page.getByRole("button", { name: "Finish" }).click();

  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.getByRole("img", { name: /Main display: clock/ })).toBeVisible();
  const state = await page.request.get("/api/apps/clock/state");
  expect((await state.json()) as unknown).toMatchObject({ state: { time: FIXED_CLOCK_TEXT } });
});

test("open management directly, configure an app and switch the display", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

  // Change the test pattern's config through the generated form; it applies live.
  await page.getByRole("link", { name: "Applications" }).first().click();
  await page.getByRole("link", { name: /Test pattern/ }).click();
  await expect(page.getByRole("heading", { name: "Test pattern" })).toBeVisible();
  const before = await (await page.request.get("/api/display/frame.png?app=testpattern")).body();
  await page.getByLabel("Pattern", { exact: true }).selectOption({ label: "grid" });
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved and applied.")).toBeVisible();
  const after = await (await page.request.get("/api/display/frame.png?app=testpattern")).body();
  expect(after.equals(before)).toBe(false);

  // Server-side validation errors appear next to the field.
  await page.getByLabel("Cycle seconds").fill("0.2");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Must be at least 1.")).toBeVisible();
  await page.getByRole("button", { name: "Revert" }).click();

  // Show it now, then hand the display back to the clock for the other specs.
  await page.getByRole("button", { name: "Show now" }).click();
  await expect.poll(async () => ((await (await page.request.get("/api/display")).json()) as { active_app: string }).active_app).toBe("testpattern");
  await page.getByRole("link", { name: "Overview" }).first().click();
  await page.getByRole("button", { name: "Clock", exact: true }).click();
  await expect.poll(async () => ((await (await page.request.get("/api/display")).json()) as { active_app: string }).active_app).toBe("clock");
  await page.request.put("/api/apps/testpattern/config", { data: { config: {} } });

  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeVisible();
  await expect(page.getByText("Admin password", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Log out" })).toHaveCount(0);
});

test("catalogue groups apps, and simulated data is labelled everywhere", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

  // Simulated data only: the end-to-end run must not depend on the network.
  await page.goto("/settings");
  await page.getByRole("switch", { name: "Use simulated data" }).click();
  await expect(page.getByRole("switch", { name: "Use simulated data" })).toHaveAttribute("aria-checked", "true");

  await page.goto("/apps");
  await expect(page.getByRole("heading", { name: "Weather", exact: true, level: 2 })).toBeVisible();
  await page.getByRole("button", { name: /Radio & space/ }).click();
  await expect(page.getByRole("heading", { name: "HF conditions" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Clock" })).toBeHidden();

  // HF conditions needs no location: previewing it fetches (simulated) data, shown with a SIM badge.
  await page.getByRole("link", { name: /HF conditions/ }).click();
  await expect(page.getByText("Space weather data: NOAA Space Weather Prediction Center").first()).toBeVisible();
  await expect.poll(async () => {
    const app = (await (await page.request.get("/api/apps/hf-conditions")).json()) as { providers: { source: string }[] };
    return app.providers.map((p) => p.source);
  }).toEqual(["simulated"]);
  await page.reload();
  await expect(page.getByTitle(/Simulated data/).first()).toBeVisible();

  // This server is disposable. Leave SIM on for the parallel previews and fixture credentials.
});
