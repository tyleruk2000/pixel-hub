import { expect, test } from "./helpers.ts";

test("choose saved headlines independently for the main display and one other screen", async ({ page, consoleErrors }) => {
  // Keep the shared source registry untouched while other tests save their own integrations.
  let reads = 0;
  await page.route("**/api/integrations/sources", async (route) => {
    reads++;
    const sources = [
      { id: "morning", name: "Morning edition", kind: "rss", url: "https://private.example/morning" },
      { id: "sport", name: "Sports round-up", kind: "rss", url: "https://private.example/sport" },
      { id: "stats", name: "Meter readings", kind: "http", url: "https://private.example/meter" },
    ];
    await route.fulfill({ json: { sources: { sources }, states: [], new_tokens: {} } });
  });
  await page.goto("/apps/clock");
  await expect(page.getByRole("region", { name: "Configuration" })).toBeVisible();
  expect(reads).toBe(0);
  const initial = await (await page.request.get("/api/apps/feed")).json() as { config: Record<string, unknown> };
  const target = await page.request.post("/api/targets/virtual", { data: { profile: "led-64x32", name: "News desk" } });
  const { id } = await target.json() as { id: string };
  const picker = page.getByRole("combobox", { name: "Saved RSS or Atom feed" });
  const source = page.getByLabel("Source", { exact: true });
  try {
    await page.goto("/apps/feed");
    await expect(picker).toBeEnabled();
    await expect(picker).toContainText("Morning edition");
    await expect(picker).not.toContainText("Meter readings");
    await expect(page.locator("body")).not.toContainText("private.example");
    await source.fill("stats");
    const expression = page.getByLabel("Expression", { exact: true });
    await expression.fill("message");
    await expect(picker).toHaveValue("");
    const hackerNews = page.getByRole("switch", { name: "Hacker News" });
    await hackerNews.click();
    await picker.selectOption("morning");
    await expect(hackerNews).not.toBeChecked();
    await expect(source).toHaveValue("morning");
    await expect(expression).toHaveValue("message");
    const useHeadlines = page.getByRole("button", { name: "Use headlines" });
    await expect(useHeadlines).toBeVisible();
    await useHeadlines.click();
    await expect(expression).toHaveValue("");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText("Saved and applied.")).toBeVisible();

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/apps/feed?screen=${id}`);
    await expect(picker).toHaveValue("morning");
    await picker.selectOption("sport");
    await expression.fill("message");
    await useHeadlines.click();
    await page.getByRole("button", { name: "Save for this display" }).click();
    await expect(page.getByText("Saved for this display only.")).toBeVisible();
    await page.reload();
    await expect(picker).toHaveValue("sport");
    await expect(source).toHaveValue("sport");
    const shared = await page.request.get("/api/apps/feed");
    expect(await shared.json()).toMatchObject({ config: { source: "morning" } });
    await page.unroute("**/api/integrations/sources");
    await page.getByRole("link", { name: "Manage feeds" }).click();
    const sources = page.getByRole("region", { name: "Custom sources" });
    await expect(sources.getByLabel("New source")).toBeVisible();
    await expect(sources.getByRole("heading", { name: "Custom sources" })).toBeInViewport();
    expect(consoleErrors).toEqual([]);
  } finally {
    await page.request.put("/api/apps/feed/config", { data: { config: initial.config } });
    await page.request.delete(`/api/targets/${id}`);
  }
});
