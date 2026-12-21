import type { Page } from "@playwright/test";
import { setTimeout as delay } from "node:timers/promises";
import { expect, test } from "./helpers.ts";

async function openDesigner(page: Page, name: string): Promise<string> {
  await page.goto("/dashboards");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Dashboards", exact: true })).toBeVisible();
  const response = await page.request.post("/api/dashboards", { data: { template: "blank", name } });
  expect(response.status()).toBe(201);
  const id = ((await response.json()) as { dashboard: { id: string } }).dashboard.id;
  await page.goto(`/dashboards/${id}`);
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  return id;
}

async function holdNextDraft(page: Page, id: string) {
  const path = `/api/dashboards/${id}/draft`;
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route(path, async (route) => {
    await gate;
    await route.continue();
  }, { times: 1 });
  return {
    started: page.waitForRequest((request) => new URL(request.url()).pathname === path && request.method() === "PUT"),
    release,
    response: page.waitForResponse((response) => new URL(response.url()).pathname === path && response.request().method() === "PUT"),
  };
}

test("publishes the newest edit after an in-flight draft finishes", async ({ page, consoleErrors }) => {
  const id = await openDesigner(page, "Publish during autosave");
  const draft = await holdNextDraft(page, id);
  const addPage = page.getByRole("button", { name: "Add page", exact: true });
  await addPage.click();
  await draft.started;
  await addPage.click();
  const published = page.waitForResponse((response) => new URL(response.url()).pathname === `/api/dashboards/${id}` && response.request().method() === "PUT");
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  // Let an unsequenced publish overtake the held draft. A sequenced publish waits for its release.
  await Promise.race([published, delay(1000)]);
  draft.release();
  expect((await draft.response).ok()).toBe(true);
  expect((await published).ok()).toBe(true);
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toBeVisible();
  const detail = await page.request.get(`/api/dashboards/${id}`);
  expect(await detail.json()).toMatchObject({ draft: null, dashboard: { pages: [{ id: "p1" }, { id: "p2" }, { id: "p3" }] } });
  expect(consoleErrors).toEqual([]);
});

test("undo removes a newer draft even when its autosave is in flight", async ({ page, consoleErrors }) => {
  const id = await openDesigner(page, "Undo during autosave");
  const draft = await holdNextDraft(page, id);
  await page.getByRole("button", { name: "Add page", exact: true }).click();
  await draft.started;
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "Pages" }).getByRole("button", { name: "Page 2", exact: true })).toHaveCount(0);
  draft.release();
  expect((await draft.response).ok()).toBe(true);
  await expect.poll(async () => {
    const detail = await page.request.get(`/api/dashboards/${id}`);
    return ((await detail.json()) as { draft: unknown }).draft;
  }).toBeNull();
  await page.reload();
  await expect(page.getByRole("navigation", { name: "Pages" }).getByRole("button", { name: "Page 1", exact: true })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Pages" }).getByRole("button", { name: "Page 2", exact: true })).toHaveCount(0);
  expect(consoleErrors).toEqual([]);
});

test("leaving the designer through app navigation saves the change before its debounce", async ({ page, consoleErrors }) => {
  const id = await openDesigner(page, "Keep edits on navigation");
  // Stop time so the normal autosave cannot run before we leave the editor.
  await page.clock.install();
  await page.clock.pauseAt(new Date(Date.now() + 1000));
  await page.getByRole("button", { name: "Add page", exact: true }).click();
  await page.getByRole("link", { name: "Devices", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("navigation", { name: "Pages" }).getByRole("button", { name: "Page 2", exact: true })).toBeVisible({ timeout: 3000 });
  const detail = await page.request.get(`/api/dashboards/${id}`);
  expect(await detail.json()).toMatchObject({ draft: { pages: [{ id: "p1" }, { id: "p2" }] } });
  expect(consoleErrors).toEqual([]);
});

test("reopening the designer waits for its newest edit after a delayed draft", async ({ page, consoleErrors }) => {
  const id = await openDesigner(page, "Keep edits while already saving");
  const draft = await holdNextDraft(page, id);
  const addPage = page.getByRole("button", { name: "Add page", exact: true });
  await addPage.click();
  await draft.started;
  await addPage.click();
  await page.getByRole("link", { name: "Devices", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Devices", exact: true })).toBeVisible();
  await page.goBack();
  draft.release();
  expect((await draft.response).ok()).toBe(true);
  await expect(page.getByRole("navigation", { name: "Pages" }).getByRole("button", { name: "Page 3", exact: true })).toBeVisible();
  const detail = await page.request.get(`/api/dashboards/${id}`);
  expect(await detail.json()).toMatchObject({ draft: { pages: [{ id: "p1" }, { id: "p2" }, { id: "p3" }] } });
  expect(consoleErrors).toEqual([]);
});

test("drops a palette widget on the canvas and opens a page from the overview", async ({ page, consoleErrors }) => {
  const id = await openDesigner(page, "Desktop designer");
  await expect(page.locator(".dash-grid").first()).toBeVisible();
  await page.getByRole("searchbox", { name: "Search widgets" }).fill("Note");
  const grid = page.locator(".dash-grid").first();
  const bounds = await grid.boundingBox();
  if (!bounds) throw new Error("canvas grid has no bounds");
  const note = page.getByRole("button", { name: "Add Note", exact: true });
  await note.dragTo(grid, {
    targetPosition: { x: (bounds.width * 8.5) / 12, y: (bounds.height * 4.5) / 8 },
  });
  await expect(page.getByRole("button", { name: /^Note, column 9, row 5/ })).toBeVisible();
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Note, column/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Note, column 9, row 5/ })).toBeVisible();

  await page.getByRole("button", { name: "Add page", exact: true }).click();
  await page.getByRole("button", { name: "Page overview" }).click();
  const overview = page.getByRole("region", { name: "Page overview" });
  await expect(overview).toBeVisible();
  await expect(overview.getByRole("button", { name: /^Open Page 2/ })).toHaveAttribute("aria-current", "page");
  await overview.getByRole("button", { name: /^Open Page 1/ }).click();
  await expect(page.getByRole("button", { name: /^Note, column 9, row 5/ })).toBeVisible();
  await expect(overview).toHaveCount(0);
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Discard changes" })).toHaveCount(0);
  const published = await page.request.get(`/api/dashboards/${id}`);
  expect(published.ok()).toBe(true);
  expect(await published.json()).toMatchObject({ draft: null, dashboard: { pages: [{ id: "p1" }, { id: "p2" }] } });
  expect(consoleErrors).toEqual([]);
});

test("reorders an upright dashboard at 390px with undo, redo, draft and publish", async ({ page, consoleErrors }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const id = await openDesigner(page, "Phone designer");
  await page.getByRole("searchbox", { name: "Search widgets" }).fill("Note");
  await page.getByRole("button", { name: "Add Note", exact: true }).press("Enter");
  await expect(page.getByRole("button", { name: /^Note, column/ })).toBeVisible();
  await page.getByRole("radio", { name: "Upright" }).click();
  const widgets = page.getByRole("region", { name: "Widget order" });
  const first = widgets.getByRole("listitem").first();
  await expect(first).toContainText("Digital clock");
  await widgets.getByRole("button", { name: "Move Note up" }).click();
  await expect(first).toContainText("Note");
  await expect(page.getByRole("button", { name: /^Note, column 1, row 1/ })).toBeVisible();
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(first).toContainText("Digital clock");
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await expect(first).toContainText("Note");

  await expect(page.getByRole("status").filter({ hasText: "Draft saved" })).toBeVisible();
  await page.reload();
  await page.getByRole("radio", { name: "Upright" }).click();
  await expect(first).toContainText("Note");
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toBeVisible();
  const response = await page.request.get(`/api/dashboards/${id}`);
  expect(response.ok()).toBe(true);
  expect(await response.json()).toMatchObject({
    draft: null,
    dashboard: { pages: [{ portrait: "custom", widgets: [
      { type: "clock.digital", portrait: { x: 0, y: 5 }, landscape: { x: 0, y: 0 } },
      { type: "note", portrait: { x: 0, y: 0 }, landscape: { x: 4, y: 0 } },
    ] }] },
  });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  expect(consoleErrors).toEqual([]);
});

test("creates a dashboard and finds rotation and a separate browser screen address", async ({ page, consoleErrors }) => {
  await page.goto("/dashboards");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await page.getByRole("button", { name: "New dashboard", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Choose a starting layout" })).toBeInViewport();
  await page.getByRole("button", { name: /^Blank/ }).click();
  await expect(page.getByRole("heading", { name: "New dashboard" })).toBeVisible();
  await page.getByLabel("Name", { exact: true }).fill("Kitchen and hall");
  const dashboardId = new URL(page.url()).pathname.split("/").at(-1);
  await page.getByRole("button", { name: "Add page", exact: true }).click();
  await page.getByLabel("Page name").fill("Kitchen");
  const rotation = page.getByRole("button", { name: "Rotate pages" });
  await rotation.click();
  await expect(rotation).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toBeVisible();
  const published = await page.request.get(`/api/dashboards/${dashboardId ?? ""}`);
  expect(published.ok()).toBe(true);
  expect(await published.json()).toMatchObject({ dashboard: { display: { rotate: true } } });
  await page.getByRole("button", { name: "Screen links" }).click();
  await page.getByLabel("Start page").selectOption({ label: "Kitchen" });
  const screenLink = page.getByRole("link", { name: "Open on this screen" });
  await expect(screenLink).toHaveAttribute("href", /[?&]page=2/);
  const [screen] = await Promise.all([page.waitForEvent("popup"), screenLink.click()]);
  await expect(screen.getByRole("main", { name: "Kitchen", exact: true })).toBeVisible();
  await expect(screen.locator(".dash-head")).toHaveCount(0);
  await screen.close();
  await page.getByRole("link", { name: /All dashboards/ }).click();
  await expect(page.getByRole("button", { name: "Edit layout for Kitchen and hall" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open screen for Kitchen and hall" })).toHaveAttribute("href", /\/display\/dashboard\//);
  expect(consoleErrors).toEqual([]);
});

test("Shift-click selects two widgets and a drag moves them as a unit", async ({ page, consoleErrors }) => {
  await openDesigner(page, "Group editing");
  await page.getByRole("button", { name: "Add Note", exact: true }).click();
  const clock = page.locator(".ed-box").first();
  await clock.click({ modifiers: ["Shift"] });
  await expect(page.getByRole("tab", { name: "2 selected" })).toBeVisible({ timeout: 2000 });
  const bounds = await clock.boundingBox();
  if (!bounds) throw new Error("Missing clock");
  const point = { x: bounds.x + bounds.width / 2, y: bounds.y + bounds.height / 2 };
  await page.mouse.move(point.x, point.y);
  await page.mouse.down();
  await page.mouse.move(point.x, point.y + bounds.height, { steps: 5 });
  await page.mouse.up();
  await expect(page.locator('.ed-box[aria-pressed="true"]')).toHaveCount(2);
  await expect(clock).not.toHaveAccessibleName(/row 1,/);
  await expect(page.locator(".ed-box").last()).not.toHaveAccessibleName(/row 1,/);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.locator('.ed-box[aria-label*="row 1,"]')).toHaveCount(2);
  expect(consoleErrors).toEqual([]);
});

test("undo before autosave reports the published state", async ({ page, consoleErrors }) => {
  await openDesigner(page, "Quick undo");
  await page.getByRole("button", { name: "Add page" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Unsaved edits" })).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Published" })).toBeVisible({ timeout: 2000 });
  expect(consoleErrors).toEqual([]);
});

test("touch controls arrange and align a page, then publish the result", async ({ page, consoleErrors }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const id = await openDesigner(page, "Phone layout tools");
  await page.getByRole("button", { name: "Add Note", exact: true }).click();
  await page.getByRole("button", { name: "Multi-select" }).click();
  await page.getByRole("region", { name: "Widget order" }).getByRole("button", { name: "Digital clock", exact: true }).click();
  await expect(page.getByRole("tab", { name: "2 selected" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "Same height" }).click();
  await expect(page.locator(".ed-box").first()).toHaveAccessibleName(/4 by 2/);
  await page.getByRole("button", { name: "Arrange page" }).click();
  await page.screenshot({ path: testInfo.outputPath("phone-layouts.png"), fullPage: true });
  await page.getByRole("button", { name: "Feature left" }).click();
  await expect(page.locator(".ed-box").first()).toHaveAccessibleName(/8 by 8/);
  await expect(page.locator(".ed-box").last()).toHaveAccessibleName(/column 9, row 1, 4 by 8/);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.locator(".ed-box").first()).toHaveAccessibleName(/4 by 2/);
  await page.getByRole("button", { name: "Redo" }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.setViewportSize({ width: 1366, height: 900 });
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toBeVisible();
  const detail = await page.request.get(`/api/dashboards/${id}`);
  expect(await detail.json()).toMatchObject({ dashboard: { pages: [{ widgets: [
    { landscape: { x: 0, w: 8, h: 8 } }, { landscape: { x: 8, w: 4, h: 8 } },
  ] }] } });
  await page.getByRole("button", { name: "Arrange page" }).click();
  await page.screenshot({ path: testInfo.outputPath("desktop-layouts.png") });
  await page.getByRole("button", { name: "Rotate pages" }).click();
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toHaveCount(0);
  expect(consoleErrors).toEqual([]);
});

test("a failed autosave can be retried without editing again", async ({ page }) => {
  const id = await openDesigner(page, "Retry a draft");
  const draft = `/api/dashboards/${id}/draft`;
  await page.route(draft, async (route) => { await route.abort(); }, { times: 1 });
  await page.getByRole("button", { name: "Add page" }).click();
  await page.getByRole("button", { name: "Retry save" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Draft saved" })).toBeVisible();
  const detail = await page.request.get(`/api/dashboards/${id}`);
  expect(await detail.json()).toMatchObject({ draft: { pages: [{ id: "p1" }, { id: "p2" }] } });
});
