import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

test("two browser screens can share a layout and be reassigned independently", async ({ page }) => {
  await page.goto("/devices#add-browser");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();

  const created: string[] = [];
  const names = ["Morning wall", "Evening wall"];
  for (const name of names) {
    const response = await page.request.post("/api/dashboards", { data: { template: "blank", name } });
    expect(response.status()).toBe(201);
    created.push(((await response.json()) as { dashboard: { id: string } }).dashboard.id);
  }
  await page.reload();
  const inventory = page.locator("#add-browser");
  for (const name of ["Kitchen browser", "Hall browser"]) {
    if (name === "Hall browser") {
      await inventory.getByRole("button", { name: "Add browser screen" }).click();
    }
    await inventory.getByLabel("Screen name").fill(name);
    await inventory.getByLabel("Dashboard layout").selectOption({ label: names[0] ?? "" });
    await inventory.getByRole("button", { name: "Create screen" }).click();
    await expect(inventory.getByRole("button", { name: "Select " + name })).toBeVisible();
  }
  await page.reload();
  const kitchen = inventory.getByRole("listitem").filter({ hasText: "Kitchen browser" });
  const hall = inventory.getByRole("listitem").filter({ hasText: "Hall browser" });
  const address = await kitchen.getByRole("link", { name: "Open screen" }).getAttribute("href");
  expect(address).toMatch(/^\/display\/dashboard\/br_[a-z0-9]+$/);
  await page.setViewportSize({ width: 390, height: 844 });
  const phone = await page.context().newPage();
  await phone.setViewportSize({ width: 390, height: 844 });
  await phone.goto("/dashboards");
  const label = phone.getByRole("link", { name: "Morning wall", exact: true });
  await expect(label).toBeVisible();
  expect(await label.evaluate((element) => element.clientWidth)).toBeGreaterThan(180);
  await phone.close();
  const editor = await page.context().newPage();
  await editor.goto(`/dashboards/${created[0] ?? ""}`);
  await editor.getByRole("button", { name: "Screen links" }).click();
  await editor.getByLabel("Destination", { exact: true }).selectOption({ label: "Kitchen browser" });
  const assigned = editor.getByRole("textbox", { name: "Screen address" });
  await expect(assigned).toHaveValue(new URL(`${address ?? ""}?kiosk=1`, page.url()).href);
  await expect(editor.getByLabel("Start page", { exact: true })).toHaveCount(0);
  await editor.close();
  const wall = await page.context().newPage();
  await wall.goto(address ?? "");
  await expect(wall).toHaveTitle("Morning wall · PixelHub");
  await kitchen.getByRole("button", { name: "Edit" }).click();
  await inventory.getByLabel("Dashboard layout").selectOption({ label: names[1] ?? "" });
  await inventory.getByRole("button", { name: "Save screen" }).click();
  await expect(wall).toHaveTitle("Evening wall · PixelHub");
  await expect(hall).toContainText("Morning wall");
  await expect(kitchen).toContainText("Evening wall");
  for (const item of [kitchen, hall]) {
    await item.getByRole("button", { name: "Edit" }).click();
    page.once("dialog", (dialog) => { void dialog.accept(); });
    await inventory.getByRole("button", { name: "Remove screen" }).click();
    await expect(item).toHaveCount(0);
  }
  await expect(wall.getByText("This browser screen has been removed.")).toBeVisible();
  await wall.close();
  for (const id of created) {
    const removed = await page.request.delete(`/api/dashboards/${id}`, { data: {} });
    expect(removed.status()).toBe(204);
  }
});
