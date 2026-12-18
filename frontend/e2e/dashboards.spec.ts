import type { Page } from "@playwright/test";
import { FIXED_CLOCK_TEXT } from "./constants.ts";
import { expect, test } from "./helpers.ts";

async function openManagement(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
}

/** Where a widget sits, from its handle's accessible name ("column 3, row 1, 3 by 2"). */
async function place(page: Page, name: string): Promise<{ x: number; y: number; w: number; h: number }> {
  const label = (await page.getByRole("button", { name: new RegExp(`^${name}, column`) }).getAttribute("aria-label")) ?? "";
  const match = /column (\d+), row (\d+), (\d+) by (\d+)/.exec(label);
  if (!match) throw new Error(`no place in ${label}`);
  const [, x, y, w, h] = match.map(Number);
  return { x: x ?? 0, y: y ?? 0, w: w ?? 0, h: h ?? 0 };
}

test("design a dashboard: template, add, drag, resize, undo, publish", async ({ page }) => {
  await openManagement(page, "/dashboards");
  await expect(page.getByRole("heading", { name: "Dashboards", exact: true })).toBeVisible();
  await page.getByRole("button", { name: /^Blank/ }).click();
  await expect(page.getByRole("heading", { name: "New dashboard" })).toBeVisible();
  // Live data in the canvas: the server's (frozen) clock.
  await expect(page.getByRole("timer").first()).toHaveAttribute("aria-label", new RegExp(`^${FIXED_CLOCK_TEXT}`));

  await page.getByRole("tab", { name: "Add widget" }).click();
  await page.getByRole("button", { name: "Add Note" }).click();
  await page.getByLabel("Text").fill("Bins go out tonight");
  await expect(page.locator(".note")).toHaveText("Bins go out tonight");
  const before = await place(page, "Note");

  // Drag two columns to the right and one row down.
  const grid = await page.locator(".dash-grid").boundingBox();
  const box = await page.getByRole("button", { name: /^Note, column/ }).boundingBox();
  if (!grid || !box) throw new Error("canvas not laid out");
  const cellW = grid.width / 12;
  const cellH = grid.height / 8;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + cellW * 2, box.y + box.height / 2 + cellH, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => place(page, "Note")).toEqual({ ...before, x: before.x + 2, y: before.y + 1 });

  // Resize one column wider with the corner handle.
  const moved = await page.getByRole("button", { name: /^Note, column/ }).boundingBox();
  if (!moved) throw new Error("widget gone");
  await page.mouse.move(moved.x + moved.width - 4, moved.y + moved.height - 4);
  await page.mouse.down();
  await page.mouse.move(moved.x + moved.width - 4 + cellW, moved.y + moved.height - 4, { steps: 6 });
  await page.mouse.up();
  await expect.poll(() => place(page, "Note")).toEqual({ x: before.x + 2, y: before.y + 1, w: before.w + 1, h: before.h });

  // Undo the resize, redo it; keyboard nudge moves one cell.
  await page.getByRole("button", { name: "Undo" }).click();
  await expect.poll(async () => (await place(page, "Note")).w).toBe(before.w);
  await page.getByRole("button", { name: "Redo" }).click();
  await expect.poll(async () => (await place(page, "Note")).w).toBe(before.w + 1);
  await page.getByRole("button", { name: /^Note, column/ }).press("ArrowDown");
  await expect.poll(async () => (await place(page, "Note")).y).toBe(before.y + 2);

  await expect(page.getByRole("status").filter({ hasText: /Draft saved|Unsaved edits|Saving/ })).toBeVisible();
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Published. Screens showing this dashboard have it now.")).toBeVisible();
});

test("a display link opens the dashboard without a management session, until it is revoked", async ({ page, browser }) => {
  await openManagement(page, "/dashboards");
  await expect(page.getByRole("heading", { name: "Dashboards", exact: true })).toBeVisible();
  const created = await page.request.post("/api/dashboards", { data: { template: "blank", name: "Hall tablet" } });
  expect(created.status()).toBe(201);
  const id = ((await created.json()) as { dashboard: { id: string } }).dashboard.id;

  const anonymous = await browser.newContext();
  const wall = await anonymous.newPage();
  // Private by default: no session, no link, no dashboard.
  await wall.goto(`/display/dashboard/${id}`);
  await expect(wall.getByRole("heading", { name: "This screen cannot show the dashboard" })).toBeVisible();

  const link = await page.request.post(`/api/dashboards/${id}/link`, { data: { control: false } });
  const { path } = (await link.json()) as { path: string };
  await wall.goto(`${path}&kiosk=1`);
  await expect(wall.getByRole("timer").first()).toHaveAttribute("aria-label", new RegExp(`^${FIXED_CLOCK_TEXT}`));
  await expect(wall.locator(".dash-head")).toHaveCount(0);

  // A second viewer can join independently and must lose access even after a disconnect.
  const tablet = await browser.newContext();
  const portrait = await tablet.newPage();
  await portrait.setViewportSize({ width: 390, height: 844 });
  await portrait.goto(path);
  await expect(portrait.getByRole("timer").first()).toBeVisible();
  await tablet.setOffline(true);
  const revoked = await page.request.delete(`/api/dashboards/${id}/link`, { headers: { "Content-Type": "application/json" } });
  expect(revoked.status()).toBe(204);
  await expect(wall.getByText("This screen lost access to the dashboard.")).toBeVisible();
  await expect(wall.getByRole("timer")).toHaveCount(0);
  await wall.reload();
  await expect(wall.getByRole("heading", { name: "This screen cannot show the dashboard" })).toBeVisible();
  await tablet.setOffline(false);
  await portrait.reload();
  await expect(portrait.getByRole("timer")).toHaveCount(0);
  await expect(portrait.getByRole("heading", { name: "This screen cannot show the dashboard" })).toBeVisible();
  await tablet.close();
  await anonymous.close();
});
