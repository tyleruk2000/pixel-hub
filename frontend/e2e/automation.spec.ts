import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

// Runs last (see playwright.config.ts). The backend's clock is frozen on a Saturday at
// 09:41 in London, so a 09:00–10:00 rule is in effect and interruptions never time
// out by themselves: the spec ends one by hand and watches the display return.

async function activeApp(page: import("@playwright/test").Page): Promise<string> {
  return ((await (await page.request.get("/api/display")).json()) as { active_app: string }).active_app;
}

test("a schedule rule, a test event, the takeover and the return", async ({ page }) => {
  await page.goto("/automation");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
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
  await page.getByRole("button", { name: "Save and apply" }).click();
  await expect(page.getByText("Saved and applied.")).toBeVisible();
  await expect(why).toContainText("Schedule: Test hour");
  await expect.poll(() => activeApp(page)).toBe("testpattern");
  await expect(page.getByRole("img", { name: /Weekly schedule: 1 active rules/ })).toBeVisible();

  // A trigger that puts any event on the alert screen.
  await page.getByRole("button", { name: "+ Add trigger" }).click();
  await page.getByLabel("Then show", { exact: true }).selectOption("alert");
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

  // Leave the instance as we found it.
  const settings = ((await (await page.request.get("/api/automation")).json()) as { settings: Record<string, unknown> }).settings;
  const reset = await page.request.put("/api/automation", { data: { ...settings, rules: [], triggers: [] } });
  expect(reset.ok()).toBe(true);
  await expect.poll(() => activeApp(page)).toBe("clock");
});
