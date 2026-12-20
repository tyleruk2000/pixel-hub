import { expect, test } from "./helpers.ts";

test("personal morning sequence joins the schedule draft and can be reverted", async ({ page, consoleErrors }) => {
  await page.goto("/automation");
  const panel = page.getByRole("region", { name: "Morning briefing" });
  await panel.getByRole("button", { name: "Build briefing" }).click();
  const choice = (name: string) => panel.getByRole("combobox", { name, exact: true });
  await expect(choice("Front page")).toHaveValue("newspaper");
  await choice("Weather").selectOption("weather");
  await choice("Commute").selectOption("uk_rail");
  await choice("Calendar").selectOption("agenda");
  await choice("News").selectOption("feed");
  await choice("Reminders").selectOption("countdown");
  await choice("Repeat").selectOption("daily");
  await panel.getByLabel("Briefing starts").fill("10:00");
  const add = panel.getByRole("button", { name: "Add briefing to draft (6)" });
  await expect(add).toBeDisabled();
  await panel.getByLabel("Briefing starts").fill("06:15");
  await add.click();
  const rules = page.getByRole("list", { name: /Schedule rules/ });
  await expect(rules).toContainText("06:15");
  const playlist = page.getByRole("tab", { name: /Morning briefing.*6/ });
  await playlist.click();
  await expect(page.getByRole("region", { name: "Playlists" }).getByText("Daily newspaper", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Revert", exact: true }).click();
  await expect(playlist).toHaveCount(0);
  expect(consoleErrors).toEqual([]);
});
