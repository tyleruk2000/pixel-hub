import { expect, test } from "./helpers.ts";

// Runs last (see playwright.config.ts). The backend's clock is frozen on a Saturday at
// 09:41 in London, so a 09:00–10:00 rule is in effect and interruptions never time
// out by themselves: the spec ends one by hand and watches the display return.

async function activeApp(page: import("@playwright/test").Page): Promise<string> {
  return ((await (await page.request.get("/api/display")).json()) as { active_app: string }).active_app;
}

test("a schedule rule, a test event, the takeover and the return", async ({ page, consoleErrors }) => {
  await page.goto("/automation");
  await expect(page.getByRole("heading", { name: "Automation" })).toBeVisible();
  const general = (await (await page.request.get("/api/settings/general")).json()) as Record<string, unknown>;
  const location = { name: "London", latitude: 51.5, longitude: -0.13 };
  expect((await page.request.put("/api/settings/general", { data: { ...general, location } })).ok()).toBe(true);
  await page.reload();
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Automation" })).toBeVisible();
  const why = page.getByRole("status", { name: "What the display shows and why" });
  // The management spec chose the clock by hand: that pin outranks the schedule.
  await expect(why).toContainText("Pinned");
  await why.getByRole("button", { name: "Resume schedule" }).click();
  await expect(why).toContainText("Default");

  // A rule: every day 09:00–10:00, show the test pattern.
  await page.getByRole("button", { name: "+ Add rule" }).click();
  await page.getByLabel("Name", { exact: true }).first().fill("Test hour");
  await page.getByLabel("Shows", { exact: true }).selectOption({ label: "Test pattern" });
  await page.getByRole("button", { name: "Every day", exact: true }).click();
  await page.getByLabel("From", { exact: true }).first().fill("09:00");
  await page.getByLabel("Until", { exact: true }).first().fill("10:00");
  await page.getByLabel("Sun condition").selectOption("night");
  await page.getByRole("button", { name: "Save and apply" }).click();
  await expect(page.getByText("Saved and applied.")).toBeVisible();
  await expect(why).toContainText("Default");
  await page.getByLabel("Sun condition").selectOption("day");
  await expect(page.getByText(/EST · Week preview/)).toBeVisible();
  await page.getByRole("button", { name: "Save and apply" }).click();
  await expect(page.getByText("Saved and applied.")).toBeVisible();
  await expect(why).toContainText("Schedule: Test hour");
  await expect.poll(() => activeApp(page)).toBe("testpattern");
  await expect(page.getByRole("img", { name: /Weekly schedule: 1 active rules/ })).toBeVisible();

  // A weather trigger starter is only a draft until it is saved.
  await page.getByRole("button", { name: "Rain starts" }).click();
  await expect(page.getByLabel("Kind", { exact: true }).first()).toHaveValue("weather.rain");
  await expect(page.getByLabel("Ends with")).toHaveValue("weather.dry");
  await page.getByRole("button", { name: "Revert", exact: true }).click();

  // A trigger that puts any event on the alert screen.
  await page.getByRole("button", { name: "+ Add trigger" }).click();
  await page.getByLabel("Then show", { exact: true }).selectOption("alert");
  await page.locator("#tr-0-sun").selectOption("day");
  await page.getByRole("button", { name: "Save and apply" }).click();
  await expect(page.getByText("Saved and applied.")).toBeVisible();

  // The test event takes over the display, and the page says why.
  await page.getByLabel("Title", { exact: true }).fill("E2E alert");
  await page.getByRole("button", { name: "Send event" }).click();
  await expect(page.getByText(/shown · On the display now/)).toBeVisible();
  await expect.poll(() => activeApp(page)).toBe("alert");
  await expect(why).toContainText("Event: E2E alert");
  await expect(why).toContainText(/returns to Test pattern/i);

  // Ending it returns to what the schedule says.
  await why.getByRole("button", { name: "End interruption" }).click();
  await expect.poll(() => activeApp(page)).toBe("testpattern");
  await expect(why).toContainText("Schedule: Test hour");

  // Calm takeovers: a push key notifies, the trigger announces it first; Stay and Go now.
  const current = ((await (await page.request.get("/api/automation")).json()) as { settings: { triggers: Record<string, unknown>[] } }).settings;
  const triggers = current.triggers.map((t) => ({ ...t, announce_s: 10, cooldown_s: 0, debounce_s: 0 }));
  expect((await page.request.put("/api/automation", { data: { ...current, triggers } })).ok()).toBe(true);
  const existing = ((await (await page.request.get("/api/integrations/sources")).json()) as { sources: { sources: Record<string, unknown>[] } }).sources.sources;
  const saved = await page.request.put("/api/integrations/sources", {
    data: { sources: [...existing, { kind: "push", id: "e2e-ci", name: "E2E CI", allow_notify: true }] },
  });
  const token = ((await saved.json()) as { new_tokens: Record<string, string> }).new_tokens["e2e-ci"] ?? "";
  const notify = (title: string) =>
    page.request.post("/api/notify", { data: { title }, headers: { "x-pixelhub-token": token, cookie: "" } });
  expect(((await (await notify("Build failed")).json()) as { outcome: string }).outcome).toBe("announced");
  await page.reload();
  await expect(why).toContainText("stay or go now");
  await why.getByRole("button", { name: "Stay" }).click();
  await expect(why).not.toContainText("stay or go now");
  expect(await activeApp(page)).toBe("testpattern");
  expect(((await (await notify("Deploy done")).json()) as { outcome: string }).outcome).toBe("announced");
  await page.reload();
  await why.getByRole("button", { name: "Go now" }).click();
  await expect.poll(() => activeApp(page)).toBe("alert");
  await why.getByRole("button", { name: "End interruption" }).click();
  await expect.poll(() => activeApp(page)).toBe("testpattern");

  // Leave the instance as we found it.
  const settings = ((await (await page.request.get("/api/automation")).json()) as { settings: Record<string, unknown> }).settings;
  const reset = await page.request.put("/api/automation", { data: { ...settings, rules: [], triggers: [] } });
  expect(reset.ok()).toBe(true);
  expect((await page.request.put("/api/integrations/sources", { data: { sources: existing } })).ok()).toBe(true);
  await expect.poll(() => activeApp(page)).toBe("clock");
  expect((await page.request.put("/api/settings/general", { data: general })).ok()).toBe(true);
  expect(consoleErrors).toEqual([]);
});
