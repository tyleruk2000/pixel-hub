import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

test("start a timer with its action button and see it running", async ({ page }) => {
  await page.goto("/apps/timers");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Timers" })).toBeVisible();
  // The old settings-form workaround is gone: the controls are buttons.
  await expect(page.getByLabel("Command")).toHaveCount(0);

  const controls = page.getByRole("group", { name: "Timers controls" });
  await controls.getByRole("button", { name: /Start/ }).click();
  await expect(controls.getByRole("button", { name: /Pause/ })).toBeVisible();
  await expect(controls.getByRole("button", { name: /Start/ })).toHaveCount(0);
  const state = async () => ((await (await page.request.get("/api/apps/timers/state")).json()) as { state: { status: string } }).state.status;
  await expect.poll(state).toBe("running");

  // Leave it as the other specs expect it.
  await controls.getByRole("button", { name: /Reset/ }).click();
  await expect(controls.getByRole("button", { name: /Start/ })).toBeVisible();
  await expect.poll(state).toBe("stopped");
});
