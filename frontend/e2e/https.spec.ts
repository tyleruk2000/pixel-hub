import { createServer } from "node:net";
import { readFileSync } from "node:fs";
import { ADMIN_PASSWORD } from "./constants.ts";
import { expect, test } from "./helpers.ts";

async function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => {
        if (address && typeof address === "object") resolve(address.port);
        else reject(new Error("no port"));
      });
    });
  });
}

test("turn on generated HTTPS and download the CA certificate", async ({ page }) => {
  const port = await freePort();
  await page.goto("/settings");
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  const panel = page.locator("section", { has: page.getByRole("heading", { name: "Security · HTTPS" }) });
  await expect(panel).toBeVisible();

  await panel.getByRole("switch", { name: "Serve HTTPS" }).click();
  await panel.getByLabel("Port").fill(String(port));
  await panel.getByRole("button", { name: "Apply" }).click();
  await expect(panel.getByText(`Serving on ${port}`)).toBeVisible();
  await expect(panel.getByRole("heading", { name: "Local certificate authority: trust this" })).toBeVisible();
  await expect(panel.getByRole("tab", { name: "iPhone & iPad" })).toBeVisible();

  const [download] = await Promise.all([page.waitForEvent("download"), panel.getByRole("link", { name: "Download CA certificate" }).click()]);
  expect(download.suggestedFilename()).toBe("pixelhub-local-ca.crt");
  const path = await download.path();
  expect(readFileSync(path, "utf8")).toContain("-----BEGIN CERTIFICATE-----");

  // Off again; HTTP carries on.
  await panel.getByRole("switch", { name: "Serve HTTPS" }).click();
  await panel.getByRole("button", { name: "Apply" }).click();
  await expect(panel.getByText("Off", { exact: true }).first()).toBeVisible();
});
