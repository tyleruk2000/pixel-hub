import { expect, test } from "./helpers.ts";

test("place displays, recall a room preset and inspect actual rendering", async ({ page, consoleErrors }, testInfo) => {
  await page.goto("/devices");
  await expect(page).toHaveTitle(/Devices/);
  const create = async (name: string) => {
    const result = await page.request.post("/api/targets/virtual", { data: { profile: "led-128x64", name } });
    expect(result.status()).toBe(201);
    return ((await result.json()) as { id: string }).id;
  };
  const den = await create("Den wall");
  const second = await create("Den shelf");
  const spare = await create("Spare room");
  const state = async (id: string) => (await page.request.get(`/api/targets/${id}`)).json() as Promise<unknown>;
  const initial = await (await page.request.get("/api/fleet/settings")).json() as { revision: number };
  try {
    expect((await page.request.put(`/api/targets/${second}`, { data: { group: "Games den" } })).ok()).toBe(true);
    await page.reload();
    const plan = page.getByRole("region", { name: "Floor plan" });
    await page.getByRole("button", { name: "Floor plan" }).click();
    await plan.getByLabel("Place display").selectOption(den);
    await plan.getByLabel("Room", { exact: true }).selectOption("1");
    const marker = plan.getByRole("button", { name: "Move Den wall" });
    await marker.press("ArrowRight");
    await marker.dragTo(plan.getByRole("group", { name: "Home layout" }), { targetPosition: { x: 75, y: 105 } });
    await expect(plan.getByLabel("Room", { exact: true })).toHaveValue("0");
    await plan.getByText("Edit room names").click();
    await plan.getByLabel("Room 1 name").fill("Games den");
    await plan.getByRole("button", { name: "Save floor plan" }).click();
    await expect(plan.getByText("Floor plan saved.")).toBeVisible();
    await plan.screenshot({ path: testInfo.outputPath("plan.png") });
    await page.reload();
    await page.getByRole("button", { name: "Floor plan" }).click();
    await expect(marker).toBeVisible();
    await expect(plan.getByText("Games den", { exact: true }).first()).toBeVisible();
    await page.getByRole("button", { name: "Display groups" }).click();
    const panel = page.getByRole("region", { name: "Display groups" });
    await panel.getByLabel("Edit membership").selectOption(den);
    await panel.getByLabel("Group name").fill("Games den");
    await panel.getByRole("button", { name: "Save membership" }).click();
    await expect(panel.getByText("Den wall joined Games den.")).toBeVisible();
    await panel.getByLabel("Group content").selectOption("app/living_city");
    await panel.getByLabel("Group brightness").selectOption("fixed");
    await panel.getByLabel("Preset name").fill("After dark");
    await panel.getByRole("button", { name: "Save preset" }).click();
    await expect(panel.getByText("Preset saved. No displays changed.")).toBeVisible();
    await panel.screenshot({ path: testInfo.outputPath("groups.png") });
    await page.reload();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("button", { name: "Display groups" }).click();
    await panel.getByLabel("Load preset").selectOption("After dark");
    await panel.getByRole("button", { name: "Review group changes" }).click();
    await expect(panel.getByText("Den wall", { exact: false })).toBeVisible();
    await expect(panel.getByText("Spare room", { exact: false })).toHaveCount(0);
    await panel.screenshot({ path: testInfo.outputPath("review-phone.png") });
    await panel.getByRole("button", { name: "Apply to 2 displays" }).click();
    await expect(panel.getByText("Group settings applied to 2 displays.")).toBeVisible();
    for (const id of [den, second]) {
      expect(await state(id)).toMatchObject({ settings: { brightness: 50 }, assignment: { app: "living_city" } });
    }
    expect(await state(spare)).toMatchObject({ assignment: { kind: "main" } });
    await page.getByRole("button", { name: "Screen Doctor" }).click();
    const doctor = page.getByRole("region", { name: "Screen Doctor" });
    await doctor.getByLabel("Inspect display").selectOption(den);
    await expect(doctor.getByText(/Virtual display\. Open Preview/)).toBeVisible();
    await doctor.getByText(/Performance history/).click();
    await expect(doctor.getByRole("table")).toContainText("Virtual");
    await doctor.screenshot({ path: testInfo.outputPath("doctor-phone.png") });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await page.getByRole("button", { name: "Floor plan" }).click();
    await expect(marker).toBeVisible();
    await plan.screenshot({ path: testInfo.outputPath("plan-phone.png") });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    expect(consoleErrors).toEqual([]);
  } finally {
    const current = await (await page.request.get("/api/fleet/settings")).json() as { revision: number };
    await page.request.put("/api/fleet/settings", { data: { ...initial, revision: current.revision } });
    for (const id of [den, second, spare]) await page.request.delete(`/api/targets/${id}`, { data: {} });
  }
});
