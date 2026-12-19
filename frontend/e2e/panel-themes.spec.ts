import { expect, test } from "./helpers.ts";

test("a virtual display saves and releases its own colour palette", async ({ page }) => {
  await page.goto("/devices");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  const create = await page.request.post("/api/targets/virtual", { data: { profile: "led-128x64", name: "Theme desk" } });
  expect(create.status()).toBe(201);
  const { id } = await create.json() as { id: string };
  try {
    await page.goto(`/devices/${id}`);
    const palette = page.getByLabel("Display theme", { exact: true });
    await expect(palette).toHaveValue("");
    for (const theme of ["amber", ""]) {
      await palette.selectOption(theme);
      await page.getByRole("button", { name: "Save settings" }).click();
      await expect(page.getByText("Saved and applied.")).toBeVisible();
      await page.reload();
      await expect(palette).toHaveValue(theme);
    }
    await page.goto("/displays");
    await expect(palette).toHaveValue("instrument");
  } finally {
    await page.request.delete(`/api/targets/${id}`);
  }
});
