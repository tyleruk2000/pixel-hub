import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

test("edit a smart stack, undo child changes and publish its draft", async ({ page }) => {
  await page.goto("/dashboards");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await page.getByRole("button", { name: /^Blank/ }).click();
  await page.getByRole("tab", { name: "Add widget" }).click();
  await page.getByRole("button", { name: "Add Smart stack" }).click();
  await page.getByLabel("Seconds per widget").fill("6");

  const picker = page.getByLabel("Child widget type");
  const addChild = page.getByRole("button", { name: "Add child widget" });
  await picker.selectOption("note");
  await addChild.click();
  await page.getByLabel("Child title").fill("Reminder");
  await page.getByLabel("Text", { exact: true }).fill("Water the plants");
  await picker.selectOption("clock.digital");
  await addChild.click();

  const children = page.getByRole("list", { name: "Stack widgets" });
  await expect(children).toContainText("Reminder");
  await expect(children).toContainText("Digital clock");
  await children.getByRole("button", { name: "Move Digital clock earlier" }).click();
  await expect(children.getByRole("listitem").first()).toContainText("Digital clock");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(children.getByRole("listitem").first()).toContainText("Reminder");
  await page.getByRole("button", { name: "Redo" }).click();
  await expect(children.getByRole("listitem").first()).toContainText("Digital clock");
  await children.getByRole("button", { name: "Remove Digital clock" }).click();
  await expect(children.getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(children.getByRole("listitem")).toHaveCount(2);

  await expect(page.getByRole("status").filter({ hasText: "Draft saved" })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: /^Smart stack, column/ }).click();
  await expect(children.getByRole("listitem").first()).toContainText("Digital clock");
  await children.getByRole("button", { name: "Edit Reminder" }).click();
  await expect(page.getByLabel("Text", { exact: true })).toHaveValue("Water the plants");
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toBeVisible();
});

test("a mobile smart stack pauses during touch and offers manual selection", async ({ page, browser }) => {
  await page.goto("/dashboards");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Dashboards", exact: true })).toBeVisible();
  const created = await page.request.post("/api/dashboards", { data: { dashboard: {
    name: "Stack rotation", pages: [{ id: "p1", name: "Today", widgets: [{
      id: "w1", type: "stack", options: { interval_s: 3 }, landscape: { x: 0, y: 0, w: 6, h: 4 },
      children: [
        { id: "w1", type: "note", title: "First note", options: { text: "Hello from slide one" } },
        { id: "w2", type: "note", title: "Second note", options: { text: "Hello from slide two" } },
      ],
    }] }],
  } } });
  expect(created.status()).toBe(201);
  const { dashboard: { id } } = await created.json() as { dashboard: { id: string } };
  await page.clock.install();
  await page.goto(`/display/dashboard/${id}?kiosk=1`);
  const desktop = page.locator(".w-stack");
  await desktop.hover();
  await page.clock.runFor(3300);
  await expect(desktop.getByText("Hello from slide one")).toBeVisible();
  await page.mouse.move(1000, 700);
  await page.clock.runFor(3300);
  await expect(desktop.getByText("Hello from slide two")).toBeVisible();

  const phone = await browser.newContext({
    viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, hasTouch: true, isMobile: true,
    storageState: await page.context().storageState(),
  });
  try {
    const mobile = await phone.newPage();
    await mobile.clock.install();
    await mobile.goto(`/display/dashboard/${id}?kiosk=1`);
    const stack = mobile.getByRole("region", { name: "Smart stack" }).locator(".w-stack");
    const first = stack.getByText("Hello from slide one");
    const second = stack.getByText("Hello from slide two");
    await expect(first).toBeVisible();
    await stack.dispatchEvent("pointerdown", { pointerType: "touch", pointerId: 1, bubbles: true });
    await mobile.clock.runFor(3300);
    await expect(first).toBeVisible();
    await stack.dispatchEvent("pointerup", { pointerType: "touch", pointerId: 1, bubbles: true });
    await mobile.clock.runFor(3300);
    await expect(second).toBeVisible();
    await stack.getByRole("button", { name: "Pause stack rotation" }).tap();
    await stack.getByRole("button", { name: "Show First note (1 of 2)" }).tap();
    await mobile.clock.runFor(3300);
    await expect(first).toBeVisible();
    await expect(stack.getByRole("button", { name: "Show First note (1 of 2)" })).toHaveAttribute("aria-pressed", "true");
    expect(await mobile.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  } finally {
    await phone.close();
  }
});

test("generic data widgets show their readings and gaps on wall and phone layouts", async ({ page }, testInfo) => {
  const options = { path: "rows", label_path: "name", value_path: "reading", status_path: "status", unit: "kW" };
  const dashboard = {
    id: "db_fixture",
    name: "Energy telemetry",
    theme: "instrument",
    appearance: {},
    display: { header: true, rotate: false, dwell_s: 30, burn_in: { shift: false, dim_after_min: 0, night_screen: false } },
    pages: [{ id: "p1", name: "Overview", rows: 5, portrait: "auto", widgets: [
      { id: "w1", type: "gauge", app: "energy", options: { path: "load", label: "Output", unit: "kW" }, landscape: { x: 0, y: 0, w: 5, h: 3 } },
      { id: "w2", type: "progress", app: "energy", options: { path: "charge", label: "Battery", unit: "%" }, landscape: { x: 0, y: 3, w: 5, h: 2 } },
      { id: "w3", type: "data.chart", app: "energy", options: { path: "history", view: "area", unit: "kW", label: "Power history" }, landscape: { x: 5, y: 0, w: 7, h: 3 } },
      { id: "w4", type: "data.list", app: "energy", options, landscape: { x: 5, y: 3, w: 7, h: 2 } },
    ] }],
  };
  await page.routeWebSocket(/\/ws\/dashboard(?:\?|$)/, (socket) => {
    socket.send(JSON.stringify({
      type: "hello", dashboard, access: { via: "public", control: false, signed_in: false },
      server_time: "2026-11-28T09:41:27Z", timezone: null, hour_format: 24, units: "metric",
    }));
    socket.send(JSON.stringify({ type: "state", source: "energy", rev: 1, meta: { health: "ok", simulated: true },
      state: { load: 72.6, charge: 43, history: [12, 16, 29, null, 32, 58, 42, 72.6],
        rows: [{ name: "Array", reading: 72.6, status: "online" }, { name: "Battery", status: "offline" }] },
    }));
  });
  await page.goto("/display/dashboard/db_fixture");
  await expect(page.getByRole("meter", { name: "Output" })).toHaveAttribute("aria-valuetext", "72.6 kW");
  await expect(page.getByRole("progressbar", { name: "Battery" })).toHaveAttribute("aria-valuetext", "43 %");
  await expect(page.getByRole("img", { name: /Power history, 7 readings/ })).toBeVisible();
  await expect(page.getByRole("row", { name: "Battery -- offline" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("generic-wall.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".dash-stage")).toHaveAttribute("data-orientation", "portrait");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.screenshot({ path: testInfo.outputPath("generic-phone.png"), fullPage: true });
});
