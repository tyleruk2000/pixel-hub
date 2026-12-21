import { expect, test } from "./helpers.ts";

test.use({ viewport: { width: 360, height: 800 } });

test("the home screen app launches Overview with usable installation icons", async ({ page, consoleErrors }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Install help" }).click();
  await expect(page.getByRole("dialog")).toContainText("Add to Home Screen");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const link = page.locator("link[rel=manifest]");
  await expect(link).toHaveCount(1);
  const manifest = await page.evaluate(async () => {
    const url = document.querySelector<HTMLLinkElement>("link[rel=manifest]")?.href;
    if (!url) throw new Error("Missing manifest URL");
    const data = await (await fetch(url)).json() as {
      start_url: string; name: string; display: string; scope: string; icons: { src: string; sizes: string }[];
    };
    const sizes = await Promise.all(data.icons.map(async (icon) => {
      const image = new Image();
      image.src = new URL(icon.src, url).href;
      await image.decode();
      return `${image.naturalWidth}x${image.naturalHeight}` === icon.sizes ? icon.sizes : null;
    }));
    return { ...data, sizes };
  });
  expect(manifest).toMatchObject({ name: "PixelHub", display: "standalone", scope: "/", start_url: "/" });
  expect(manifest.sizes).toEqual(expect.arrayContaining(["192x192", "512x512"]));
  expect(consoleErrors).toEqual([]);
});

test("quick controls respect the selected screen, brightness support and saved weekly plans", async ({ page, consoleErrors }) => {
  await page.goto("/");
  const picker = page.getByLabel("Selected screen");
  const live = page.getByText("● Connected");
  await expect(live).toBeVisible();
  const quick = page.getByRole("region", { name: "Quick controls" });
  await expect(quick).toBeVisible();
  await expect(quick.getByRole("button", { name: "Clock", exact: true })).toBeVisible();
  const create = async (profile: string) => {
    const response = await page.request.post("/api/targets/virtual", { data: { profile, name: "Quick " + profile } });
    expect(response.ok()).toBe(true);
    return (await response.json() as { id: string }).id;
  };
  const desk = await create("led-128x64");
  const paper = await create("eink-792x272");
  const read = async () => (await page.request.get("/api/targets/" + desk)).json() as Promise<{
    settings: { brightness: number | null }; assignment: { kind: string; app?: string };
  }>;
  try {
    await page.goto("/?screen=" + desk);
    await expect(picker).toHaveValue(desk);
    await quick.getByRole("button", { name: "40%" }).click();
    await expect.poll(async () => (await read()).settings.brightness).toBe(40);
    await quick.getByRole("button", { name: "Auto" }).click();
    await expect.poll(async () => (await read()).settings.brightness).toBeNull();
    await quick.getByLabel("Display content").selectOption("word_clock");
    await quick.getByRole("button", { name: "Apply" }).click();
    await expect.poll(async () => (await read()).assignment).toEqual({ kind: "app", app: "word_clock" });
    await expect(live).toBeVisible();
    await picker.selectOption(paper);
    await expect(quick.getByLabel("Display content")).toHaveValue("");
    await expect(live).toBeVisible();
    await expect(quick.getByRole("button", { name: "40%" })).toHaveCount(0);
    const saved = await page.request.put("/api/targets/" + desk, { data: {
      assignment: { kind: "weekly", default: { kind: "app", app: "clock" }, rules: [] },
    } });
    expect(saved.ok()).toBe(true);
    await page.goto("/?screen=" + desk);
    await expect(quick.getByRole("link", { name: /Edit weekly schedule/ })).toBeVisible();
    await expect(quick.getByLabel("Display content")).toHaveCount(0);
    // The weekly preview is debounced. Verify the response before removing its target.
    await expect(page.locator("#overview-schedule")).toContainText("Between rules");
    await expect(live).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    expect(consoleErrors).toEqual([]);
  } finally {
    await page.request.delete("/api/targets/" + desk, { data: {} });
    await page.request.delete("/api/targets/" + paper, { data: {} });
  }
});
