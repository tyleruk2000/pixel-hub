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
  await page.getByRole("link", { name: "Try a display" }).click();
  await expect(page.getByRole("img", { name: /simulated sample/i })).toHaveJSProperty("naturalWidth", 800);
  await expect(page.getByRole("link", { name: "Open live app" })).toHaveCount(0);
  await page.getByRole("link", { name: "Back to setup" }).click();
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

test("guided setup saves a daily plan from the chosen apps", async ({ page, consoleErrors }) => {
  // Replay the first-run gate after the plain Finish path on the same disposable hub.
  await page.route("**/api/session", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { authenticated: true, setup_required: true } });
  });
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/");
  await page.getByRole("button", { name: /choose starter apps/i }).click();
  const morning = page.getByLabel("Morning app");
  await expect(morning).toBeVisible();
  await expect(morning.locator('option[value="sun_moon"]')).toHaveCount(0);
  await morning.selectOption("word_clock");
  const before = (await (await page.request.get("/api/automation")).json() as { settings: unknown }).settings;
  try {
    await page.getByRole("button", { name: "Apply schedule" }).click();
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
    const plan = page.getByRole("region", { name: "Main display schedule" });
    await expect(plan).toContainText("Word clock");
    const updated = (await (await page.request.get("/api/automation")).json()) as { settings: { rules: unknown[] } };
    expect(updated.settings.rules).toMatchObject([
      { start: "06:00", end: "10:00", target: { kind: "app", app: "word_clock" } },
      { start: "18:00", end: "22:00" },
    ]);
    // A second setup session must not replace an existing schedule.
    await page.reload();
    await page.getByRole("button", { name: /choose starter apps/i }).click();
    await expect(page.getByText(/already a schedule/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Apply schedule" })).toHaveCount(0);
    await page.getByRole("button", { name: "Skip schedule" }).click();
    await expect(plan).toContainText("Word clock");
    expect(consoleErrors).toEqual([]);
  } finally {
    expect((await page.request.put("/api/automation", { data: before })).ok()).toBe(true);
  }
});

test("main quick brightness changes only the level", async ({ page, consoleErrors }) => {
  await page.goto("/");
  const controls = page.getByRole("region", { name: "Quick controls" });
  await expect(controls).toBeVisible();
  const read = async () => (await page.request.get("/api/display/settings")).json() as Promise<Record<string, unknown>>;
  const before = await read();
  try {
    await controls.getByRole("button", { name: "75%" }).click();
    await expect.poll(read).toEqual({ ...before, brightness: 75 });
    await expect(controls.getByRole("button", { name: "75%" })).toHaveAttribute("aria-pressed", "true");
    expect(consoleErrors).toEqual([]);
  } finally {
    expect((await page.request.put("/api/display/settings", { data: before })).ok()).toBe(true);
  }
});
