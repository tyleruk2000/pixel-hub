import { expect, test } from "./helpers.ts";

test("reviews a city panorama in display order before saving only those panels", async ({ page, consoleErrors }, testInfo) => {
  await page.goto("/devices");
  await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();
  const create = async (name: string, profile = "led-128x64") => {
    const result = await page.request.post("/api/targets/virtual", { data: { profile, name } });
    expect(result.status()).toBe(201);
    return ((await result.json()) as { id: string }).id;
  };
  const east = await create("City east");
  const west = await create("City west");
  const spare = await create("City spare");
  const small = await create("City small", "led-64x32");
  const paper = await create("City paper", "eink-792x272");
  const saved = await page.request.put(`/api/targets/${east}`, { data: { assignment: { kind: "app", app: "clock" } } });
  expect(saved.ok()).toBe(true);
  await page.reload();
  await page.getByRole("button", { name: "Build panorama" }).click();
  const panel = page.getByRole("region", { name: "Living city panorama" });
  const add = panel.getByLabel("Add display");
  const review = panel.getByRole("button", { name: "Review changes" });
  await expect(add.locator(`option[value="${paper}"]`)).toHaveCount(0);
  await expect(add.locator('option[value="main"]')).toHaveCount(0);
  await add.selectOption(east);
  await expect(review).toBeDisabled();
  await expect(add.locator(`option[value="${small}"]`)).toBeDisabled();
  await expect(add.locator(`option[value="${east}"]`)).toHaveCount(0);
  await add.selectOption(west);
  await panel.getByRole("button", { name: "Move City west left" }).click();
  const scene = panel.getByLabel("Scene", { exact: true });
  await scene.selectOption("london");
  await expect(panel.getByRole("img", { name: "London illustration across 2 displays" })).toBeVisible();
  await panel.screenshot({ path: testInfo.outputPath("london.png") });
  await scene.selectOption("tokyo");
  await expect(panel.getByRole("img", { name: "Tokyo illustration across 2 displays" })).toBeVisible();
  await panel.getByRole("switch", { name: "Weather" }).click();
  await expect(panel.getByText(/does not send your location/)).toBeVisible();
  await panel.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("arrange.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await review.click();
  await expect(panel.getByText("Follows main", { exact: true })).toBeVisible();
  await expect(panel.getByText("Clock", { exact: true }).first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.screenshot({ path: testInfo.outputPath("review.png") });
  const state = async (id: string) => (await page.request.get(`/api/targets/${id}`)).json() as Promise<unknown>;
  expect(await state(east)).toMatchObject({ assignment: { kind: "app", app: "clock" } });
  await panel.getByRole("button", { name: "Back to editing" }).click();
  await review.click();
  const response = page.waitForResponse((result) => result.url().endsWith("/api/targets/panorama"));
  await panel.getByRole("button", { name: "Apply to 2 displays" }).click();
  const updated = await response;
  expect(updated.ok(), await updated.text()).toBe(true);
  await expect(panel.getByText(/Panorama saved/)).toBeVisible();
  for (const [index, id] of [west, east].entries()) {
    expect(await state(id)).toMatchObject({ assignment: { kind: "app", app: "living_city" } });
    const config = await page.request.get(`/api/targets/${id}/apps/living_city/config`);
    expect(await config.json()).toMatchObject({ inherited: false, config: {
      panel: index + 1, panels: 2, scene: "tokyo", weather: false, aircraft: false, clock: true,
    } });
  }
  expect(await state(spare)).toMatchObject({ assignment: { kind: "main" } });
  await expect(panel.getByRole("link", { name: "Settings for City west" })).toHaveAttribute("href", `/apps/living_city?screen=${west}`);
  await panel.getByRole("button", { name: "Show live preview" }).click();
  await expect(panel.getByRole("img", { name: /living_city, 128 by 64/ })).toHaveCount(2);
  const [left, right] = await panel.locator("canvas").evaluateAll((canvases) => canvases.map((canvas) => {
    const { x, width } = canvas.getBoundingClientRect();
    return { x, width };
  }));
  if (!left || !right) throw new Error("Both panel previews should be visible");
  expect(Math.abs(left.x + left.width - right.x)).toBeLessThan(1);
  await page.screenshot({ path: testInfo.outputPath("saved.png") });
  await panel.getByRole("button", { name: "Close" }).click();
  for (const id of [east, west, spare, small, paper]) {
    expect((await page.request.delete(`/api/targets/${id}`, { data: {} })).ok()).toBe(true);
  }
  expect(consoleErrors).toEqual([]);
});

test("limits the panorama to four panels and stops on a conflicting assignment", async ({ page }, testInfo) => {
  await page.goto("/devices");
  await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();
  const ids: string[] = [];
  for (const name of ["Wall A", "Wall B", "Wall C", "Wall D"]) {
    const response = await page.request.post("/api/targets/virtual", { data: { profile: "led-64x32", name } });
    expect(response.status()).toBe(201);
    ids.push(((await response.json()) as { id: string }).id);
  }
  await page.reload();
  await page.getByRole("button", { name: "Build panorama" }).click();
  const panel = page.getByRole("region", { name: "Living city panorama" });
  const add = panel.getByLabel("Add display");
  for (const id of ids) await add.selectOption(id);
  await expect(add).toBeDisabled();
  await panel.getByRole("button", { name: "Remove Wall B" }).click();
  await add.selectOption(ids[1] ?? "");
  await expect(panel.getByLabel("Scene", { exact: true })).toHaveValue("skyline");
  await panel.getByRole("switch", { name: "Aircraft" }).click();
  await expect(panel.getByText(/Open-Meteo and adsb.lol/)).toBeVisible();
  await panel.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath("four.png") });
  await panel.getByRole("button", { name: "Review changes" }).click();
  // Reproduce a race after review without actually enabling any external data sources.
  await page.route("/api/targets/panorama", (route) => route.fulfill({ status: 409, json: { detail: "Assignment conflict. Review again." } }));
  await panel.getByRole("button", { name: "Apply to 4 displays" }).click();
  await expect(panel.getByRole("alert")).toHaveText("Assignment conflict. Review again.");
  await expect(panel.getByText(/Panorama saved/)).toHaveCount(0);
  await panel.getByRole("button", { name: "Back to editing" }).click();
  await expect(panel.getByRole("listitem").last()).toContainText("Wall B");
  await panel.getByRole("button", { name: "Close" }).click();
  for (const id of ids) {
    expect((await page.request.delete(`/api/targets/${id}`, { data: {} })).ok()).toBe(true);
  }
});
