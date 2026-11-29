import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

// Runs after first-run setup (the "chromium" project depends on "first-run").
// There is no LED panel here: the driver never starts, so turning the output on
// must report that a restart is needed, and the rest of PixelHub carries on.
test("LED panel settings: preset, enable, restart required", async ({ page }) => {
  await page.goto("/displays");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Main display", exact: true })).toBeVisible();

  const panel = page.getByRole("region", { name: "LED panel · HUB75" });
  await expect(panel.getByText("Drive a HUB75 panel from this machine")).toBeVisible();
  await panel.getByRole("button", { name: /Adafruit Bonnet \+ 1× 64×32/ }).click();
  await expect(panel.getByText("64×32", { exact: true })).toBeVisible();
  await panel.getByRole("button", { name: /Adafruit Bonnet \+ 2× 64×64 P2\.5/ }).click();
  await panel.getByRole("switch", { name: "LED panel output" }).click();
  await panel.getByRole("button", { name: "Save LED panel" }).click();

  await expect(panel.getByText(/Restart required to apply: output switched on/)).toBeVisible();
  await expect(page.getByText(/size follows its layout: 128×64/)).toBeVisible();

  // Back off again so other specs see the default display.
  await panel.getByRole("switch", { name: "LED panel output" }).click();
  await panel.getByRole("button", { name: "Save LED panel" }).click();
  await expect(panel.getByText(/Restart required/)).toBeHidden();
});
