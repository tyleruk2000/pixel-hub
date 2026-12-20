import { expect, test } from "./helpers.ts";

for (const touch of [false, true]) {
  const profile = touch ? "lcd-800x480" : "oled-128x64";
  test(`display input mapping on ${profile}`, async ({ page, consoleErrors }) => {
    if (touch) await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/devices");
    await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();
    const response = await page.request.post("/api/targets/virtual", { data: { profile, name: profile } });
    expect(response.status()).toBe(201);
    const { id } = await response.json() as { id: string };
    try {
      await page.goto(`/devices/${id}`);
      const details = page.getByText("Touch and buttons", { exact: true });
      await details.click();
      const control = page.getByLabel(touch ? "Swipe up" : "Confirm button", { exact: true });
      await control.selectOption("home");
      await page.getByRole("button", { name: "Save settings", exact: true }).click();
      await expect(page.getByText("Saved and applied.")).toBeVisible();
      await page.reload();
      await details.click();
      await expect(control).toHaveValue("home");
      if (touch) {
        const preview = page.getByRole("img", { name: /lcd-800x480: .*800 by 480 pixels/ });
        await expect(preview).toBeVisible();
        await preview.scrollIntoViewIfNeeded();
        const area = await preview.boundingBox();
        if (!area) throw new Error("No display preview");
        await page.mouse.move(area.x + 40, area.y + area.height * 0.8);
        await page.mouse.down();
        await page.mouse.move(area.x + 40, area.y + area.height * 0.2);
        await page.mouse.up();
      } else {
        await page.getByRole("button", { name: "Press confirm" }).click();
      }
      await expect(page.locator("figure [role=status]")).toContainText("home");
      await page.getByRole("button", { name: "Restore input defaults" }).click();
      await expect(control).toHaveValue("");
      await page.getByRole("button", { name: "Save settings", exact: true }).click();
      await expect(page.getByText("Saved and applied.")).toBeVisible();
      expect(consoleErrors).toEqual([]);
    } finally {
      await page.request.delete(`/api/targets/${id}`);
    }
  });
}
