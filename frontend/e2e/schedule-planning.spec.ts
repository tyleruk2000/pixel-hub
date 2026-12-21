import type { Automation } from "../src/api/types.ts";
import { expect, test } from "./helpers.ts";

test("plan weekday trains and a weekend rotation from Overview", async ({ page, consoleErrors }) => {
  await page.goto("/");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

  const readAutomation = async () => ((await (await page.request.get("/api/automation")).json()) as Automation).settings;
  const before = await readAutomation();
  const overviewSchedule = page.getByRole("region", { name: "Main display schedule" });
  await expect(overviewSchedule).toContainText("No scheduled rules");
  await overviewSchedule.getByRole("link", { name: "Manage schedule" }).click();
  await expect(page).toHaveURL(/\/automation$/);

  const schedule = page.getByRole("region", { name: "Main display schedule" });
  const days = schedule.getByRole("group", { name: "Day to inspect" });
  await expect(schedule).toContainText("Europe/London");
  await expect(schedule).toContainText("devices set to Follow main");
  await schedule.getByRole("button", { name: /Morning trains/ }).click();
  await expect(schedule.getByLabel("Name", { exact: true })).toHaveValue("Morning trains");
  await expect(schedule.getByLabel("Shows", { exact: true })).toHaveValue("app:uk_rail");
  await expect(schedule.getByLabel("From", { exact: true })).toHaveValue("09:00");
  await expect(schedule.getByLabel("Until", { exact: true })).toHaveValue("10:00");
  await expect(page.getByText("Unsaved changes")).toBeVisible();
  expect(await readAutomation()).toEqual(before);
  const monday = schedule.getByRole("list", { name: "Monday schedule" });
  await expect(monday).toContainText("09:00–10:00");
  await expect(monday).toContainText("UK rail departures");
  await expect(monday).toContainText("Default");

  let saveAttempted = false;
  try {
    await schedule.getByRole("link", { name: "Edit playlists" }).click();
    const playlists = page.getByRole("region", { name: "Playlists" });
    await playlists.getByRole("button", { name: "+ New", exact: true }).click();
    await playlists.getByLabel("Name", { exact: true }).fill("Weekend rotation");
    await playlists.getByLabel("Add app", { exact: true }).selectOption("clock");
    await playlists.getByRole("button", { name: "Add", exact: true }).click();
    await playlists.getByLabel("Add app", { exact: true }).selectOption("testpattern");
    await playlists.getByRole("button", { name: "Add", exact: true }).click();
    await playlists.getByRole("textbox", { name: "Seconds for Clock", exact: true }).fill("45");

    await playlists.getByRole("link", { name: "Back to schedule" }).click();
    await schedule.getByRole("button", { name: "Weekend rule" }).click();
    await schedule.getByLabel("Name", { exact: true }).fill("Weekend mornings");
    await schedule.getByLabel("Shows", { exact: true }).selectOption({ label: "▸ Weekend rotation" });
    await expect(schedule.getByRole("button", { name: "Weekend", exact: true })).toHaveAttribute("aria-pressed", "true");

    await schedule.getByLabel("First date (optional)").fill("2026-11-28");
    await schedule.getByLabel("Last date (optional)").fill("2026-11-29");
    await schedule.getByRole("button", { name: "Save as preset" }).click();
    await page.setViewportSize({ width: 390, height: 844 });
    await days.getByRole("button", { name: "Saturday", exact: true }).click();
    const saturday = schedule.getByRole("list", { name: "Saturday schedule" });
    await expect(saturday).toContainText("10:00–12:00");
    await expect(saturday).toContainText("Weekend rotation");
    await expect(saturday).not.toContainText("Morning trains");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);

    await schedule.getByRole("button", { name: "Previous week" }).click();
    await expect(saturday).toContainText("Default");
    await expect(saturday).not.toContainText("Weekend rotation");
    await schedule.getByRole("button", { name: "Today" }).click();
    await expect(saturday).toContainText("Weekend rotation");
    await schedule.getByRole("button", { name: "Next week" }).click();
    await expect(saturday).toContainText("Default");
    await expect(saturday).not.toContainText("Weekend rotation");

    // The instance is frozen at 09:41 Saturday. Neither rule changes what other specs see.
    saveAttempted = true;
    await page.getByRole("button", { name: "Save and apply" }).click();
    await expect(page.getByText("Saved and applied.")).toBeVisible();
    const saved = await readAutomation();
    const weekend = saved.playlists.find((p) => p.name === "Weekend rotation");
    expect(weekend?.items).toEqual([{ app: "clock", duration_s: 45 }, { app: "testpattern", duration_s: null }]);
    expect(saved.presets).toMatchObject([{ name: "Weekend mornings", start_date: "2026-11-28", end_date: "2026-11-29" }]);
    expect(saved.rules).toMatchObject([
      { name: "Morning trains", days: ["mon", "tue", "wed", "thu", "fri"], start: "09:00", end: "10:00", target: { kind: "app", app: "uk_rail" } },
      { name: "Weekend mornings", days: ["sat", "sun"], start: "10:00", end: "12:00", target: { kind: "playlist", playlist: weekend?.id } },
    ]);

    await page.reload();
    await days.getByRole("button", { name: "Monday", exact: true }).click();
    await expect(monday).toContainText("Morning trains");
    await days.getByRole("button", { name: "Saturday", exact: true }).click();
    await expect(saturday).toContainText("Weekend mornings");
    await schedule.getByRole("button", { name: "Use preset" }).click();
    await expect(schedule.getByLabel("First date (optional)")).toHaveValue("2026-11-28");
    await expect(schedule).toContainText("Other content covers this rule all week.");
    await page.getByRole("button", { name: "Revert", exact: true }).click();
    await page.getByRole("link", { name: "Overview", exact: true }).first().click();
    await expect(overviewSchedule).toContainText("Morning trains");
    await expect(overviewSchedule).toContainText("Weekend mornings");
    expect(consoleErrors).toEqual([]);
  } finally {
    if (saveAttempted) expect((await page.request.put("/api/automation", { data: before })).ok()).toBe(true);
  }
});
