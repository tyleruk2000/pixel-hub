import { expect, test } from "./helpers.ts";

for (const width of [360, 1280]) {
  test(`settings jumps preserve drafts and support keyboard navigation at ${width}px`, async ({ page, consoleErrors }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/settings#sources");
    const nav = page.getByRole("navigation", { name: "Settings sections" });
    const menu = nav.getByText("Jump to section");
    const jump = async (name: string) => {
      await expect(menu).toBeInViewport();
      await menu.click();
      await nav.getByRole("link", { name, exact: true }).click();
      const target = page.getByRole("region", { name, exact: true });
      await expect(target).toBeFocused();
      await expect(target.getByRole("heading", { name, exact: true })).toBeInViewport();
      expect((await target.boundingBox())?.y).toBeGreaterThanOrEqual(110);
    };

    await expect(page.getByRole("heading", { name: "Custom sources" })).toBeInViewport();
    await jump("API credentials");
    const field = page.locator("#secret-name");
    await field.fill("local_draft");
    await jump("Sim bridge");
    await expect(page).toHaveURL(/#sim-bridge$/);
    await page.goBack();
    await expect(page).toHaveURL(/#credentials$/);
    await expect(field).toHaveValue("local_draft");
    await jump("Location, time & units");
    await page.getByLabel("Place name").fill("Unsaved place");
    await jump("API credentials");
    await expect(field).toHaveValue("local_draft");
    await nav.getByRole("link", { name: "Top" }).click();
    await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeInViewport();
    await expect(page.getByLabel("Place name")).toHaveValue("Unsaved place");
    await menu.focus();
    await page.keyboard.press("Enter");
    await page.keyboard.press("Tab");
    await expect(nav.getByRole("link", { name: "Location, time & units" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(menu).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(consoleErrors).toEqual([]);
  });
}
