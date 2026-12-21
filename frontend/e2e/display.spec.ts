import { FIXED_CLOCK_TEXT } from "./constants.ts";
import { compareCanvas, expect, litChannels, pngFrame, socketFrame, test } from "./helpers.ts";

const WIDTH = 128;
const HEIGHT = 64;

test.describe("virtual matrix", () => {
  test("/display/matrix shows the frozen clock, LED for LED", async ({ page, consoleErrors, request }) => {
    await page.goto("/display/matrix");
    await expect(page.getByRole("img", { name: /LED matrix, 128 by 64 pixels, showing clock/ })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "Connected" })).toBeAttached();

    const frame = await socketFrame(page);
    expect(frame).toMatchObject({ width: WIDTH, height: HEIGHT, app: "clock" });
    expect(frame.rgb).toHaveLength(WIDTH * HEIGHT * 3);
    expect(litChannels(frame)).toBeGreaterThan(100);

    // The app is running for this viewer, so its state reflects the frozen time.
    // App state is part of the management API: open a management session first.
    expect((await request.post("/api/session", { data: {} })).ok()).toBe(true);
    const state = await request.get("/api/apps/clock/state");
    expect(state.ok()).toBe(true);
    expect((await state.json()) as unknown).toMatchObject({ state: { time: FIXED_CLOCK_TEXT } });

    // REST and WebSocket serve the same framebuffer.
    const png = await pngFrame(page);
    expect(png.width).toBe(WIDTH);
    expect(png.height).toBe(HEIGHT);
    expect(png.rgb).toEqual(frame.rgb);

    // Default view: round LEDs with gaps; every LED centre carries the exact server colour.
    await expect
      .poll(async () => (await compareCanvas(page, frame, "centre")).mismatches, { message: "LED centres differ" })
      .toBe(0);
    expect(consoleErrors).toEqual([]);
  });

  test("plain square view matches the framebuffer pixel for pixel", async ({ page }) => {
    // 4 CSS px per LED at DPR 1, square, no gap: too small for a lens, so each LED is a solid block.
    await page.goto("/display/matrix?zoom=4&led=square&gap=0&controls=0");
    // The independent reference socket can deliver a frame before React mounts the canvas.
    await expect(page.getByRole("img", { name: /LED matrix, 128 by 64 pixels/ })).toBeVisible();
    const frame = await socketFrame(page);
    await expect
      .poll(async () => compareCanvas(page, frame, "plain"), { message: "canvas differs from framebuffer" })
      .toMatchObject({ cell: 4, mismatches: 0 });
  });

  test("/display/testpattern subscribes to the test pattern app", async ({ page }) => {
    const socketUrl = page.waitForEvent("websocket", (ws) => ws.url().includes("/ws/display"));
    await page.goto("/display/testpattern");
    expect(new URL((await socketUrl).url()).searchParams.get("app")).toBe("testpattern");

    await expect(page.getByRole("img", { name: /showing testpattern/ })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "Connected" })).toContainText("testpattern");

    const frame = await socketFrame(page, "testpattern");
    expect(frame.app).toBe("testpattern");
    const clock = await socketFrame(page, "clock");
    expect(frame.rgb).not.toEqual(clock.rgb);
    await expect.poll(async () => (await compareCanvas(page, frame, "centre")).mismatches).toBe(0);
  });

  test("kiosk mode (?controls=0) hides the control bar", async ({ page }) => {
    await page.goto("/display/matrix");
    await expect(page.getByRole("toolbar", { name: "Display controls" })).toHaveCount(1);

    await page.goto("/display/matrix?controls=0");
    const matrix = page.getByRole("img", { name: /LED matrix/ });
    await expect(matrix).toBeVisible();
    await page.mouse.move(640, 360);
    await page.mouse.move(700, 400);
    await page.keyboard.press("g");
    await expect(page.getByRole("toolbar", { name: "Display controls" })).toHaveCount(0);
    // The display still runs.
    const frame = await socketFrame(page);
    await expect.poll(async () => (await compareCanvas(page, frame, "centre")).mismatches).toBe(0);
  });
});
