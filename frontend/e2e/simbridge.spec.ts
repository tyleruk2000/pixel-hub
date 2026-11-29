import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

test("a bridge token sends telemetry, shows as connected and can be revoked", async ({ page }) => {
  await page.goto("/settings");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();

  const panel = page.locator("section", { has: page.locator("#sim-bridge-title") });
  await panel.getByLabel("New bridge").fill("E2E rig");
  await panel.getByRole("button", { name: "New bridge token" }).click();
  const token = await panel.getByRole("textbox", { name: "Bridge token" }).inputValue();
  expect(token).toMatch(/^phsb1_/);
  await expect(panel.getByText("Never connected")).toBeVisible();

  // The bridge posts with its token only (no session); the panel then shows it running.
  const message = (kind: string, seq: number, data: object) => ({ v: 1, sim: "iracing", kind, seq, t: seq, data });
  const sent = await page.request.post("/api/bridge/v1/messages", {
    headers: { Authorization: `Bearer ${token}`, cookie: "" },
    data: { messages: [message("status", 0, { connected: true, bridge_version: "0.1.0" }), message("telemetry", 1, { speed_mps: 50, gear: 4, rpm: 7000 })] },
  });
  expect(await sent.json()).toMatchObject({ accepted: 2, invalid: 0 });
  await expect(panel.getByText("Reading iRacing")).toBeVisible({ timeout: 10_000 });

  page.once("dialog", (dialog) => void dialog.accept());
  await panel.getByRole("button", { name: "Revoke" }).click();
  await expect(panel.getByText("No bridge tokens yet.")).toBeVisible();
  const refused = await page.request.post("/api/bridge/v1/messages", {
    headers: { Authorization: `Bearer ${token}`, cookie: "" },
    data: { messages: [message("status", 2, { connected: true })] },
  });
  expect(refused.status()).toBe(401);
});
