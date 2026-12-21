import { expect, test } from "./helpers.ts";

test("screen selection follows navigation and never transfers a draft or a weekly plan", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  const create = async (name: string) => {
    const response = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name } });
    expect(response.status()).toBe(201);
    return (await response.json() as { id: string }).id;
  };
  const a = await create("Dining room");
  const b = await create("Study");
  const picker = page.getByRole("combobox", { name: "Selected screen", exact: true });
  await page.goto(`/devices/${a}`);
  await expect(picker).toHaveValue(a);
  await page.locator("#t-name").fill("Draft name");
  page.once("dialog", (dialog) => dialog.dismiss());
  await picker.selectOption(b);
  await expect(picker).toHaveValue(a);
  await expect(page.locator("#t-name")).toHaveValue("Draft name");
  page.once("dialog", (dialog) => dialog.accept());
  await picker.selectOption(b);
  await expect(page.locator("#t-name")).toHaveValue("Study");
  await page.getByRole("link", { name: "Automation", exact: true }).first().click();
  await page.getByRole("button", { name: /Morning trains/ }).click();
  await page.getByRole("button", { name: /Weekend rule/ }).click();
  await page.getByRole("button", { name: /Save and apply/ }).click();
  const assignment = async (id: string) => (await (await page.request.get(`/api/targets/${id}`)).json() as { assignment: unknown }).assignment;
  await expect.poll(() => assignment(b)).toMatchObject({ kind: "weekly", rules: [
    { start: "09:00", end: "10:00", target: { app: "uk_rail" } }, { days: ["sat", "sun"] },
  ] });
  await page.reload();
  await expect(picker).toHaveValue(b);
  await expect(page.getByText("Weekend", { exact: true }).first()).toBeVisible();
  await page.goto("/apps/clock");
  await expect(page.getByRole("button", { name: "Save for this display" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Show now" })).toBeHidden();
  await picker.selectOption(a);
  await expect(picker).toHaveValue(a);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Dining room", exact: true })).toBeVisible();
  expect(await assignment(a)).toEqual({ kind: "main" });
  expect(await assignment("main")).toEqual({ kind: "schedule" });
  expect((await page.request.delete(`/api/targets/${a}`, { data: {} })).status()).toBe(204);
  await page.reload();
  await expect(page.getByText(/screen is no longer available/)).toBeVisible();
  await picker.selectOption("main");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
});

test("declining shared controls and starting a private timer leave the other screen alone", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  const ids: string[] = [];
  for (const name of ["Bench timer", "Wall timer"]) {
    const response = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name } });
    ids.push((await response.json() as { id: string }).id);
  }
  await page.goto(`/apps/timers?screen=${ids[0]}`);
  const controls = page.getByRole("group", { name: "Timers controls for Bench timer" });
  let confirmed = false;
  page.once("dialog", async (dialog) => {
    confirmed = dialog.message().includes("shared");
    await dialog.dismiss();
  });
  await controls.getByRole("button", { name: /Start/ }).click();
  expect(confirmed).toBe(true);
  await page.getByRole("button", { name: "Save for this display" }).click();
  await expect(controls.getByText(/Only Bench timer/)).toBeVisible();
  await controls.getByRole("button", { name: /Start/ }).click();
  await expect(controls.getByRole("button", { name: /Pause/ })).toBeVisible();
  const picker = page.getByRole("combobox", { name: "Selected screen" });
  await picker.selectOption(ids[1] ?? "");
  const other = page.getByRole("group", { name: "Timers controls for Wall timer" });
  await expect(other.getByText(/Shared controls/)).toBeVisible();
  await expect(other.getByRole("button", { name: /Start/ })).toBeVisible();
  await picker.selectOption(ids[0] ?? "");
  await expect(controls.getByRole("button", { name: /Pause/ })).toBeVisible();
});

test("a SimBrief alias enables import only for its own screen and never fetches automatically", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  const response = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name: "Flight deck" } });
  const { id } = await response.json() as { id: string };
  const actions: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().includes("/actions/")) actions.push(request.url());
  });
  await page.goto(`/apps/flightsim?screen=${id}`);
  await page.getByLabel("Default page", { exact: true }).selectOption("map");
  await page.getByLabel("VATSIM callsign", { exact: true }).fill("PIX214");
  await page.getByLabel("SimBrief username", { exact: true }).fill("fixture-pilot");
  await page.getByRole("button", { name: "Save for this display" }).click();
  await expect(page.getByRole("button", { name: /Import SimBrief/ })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Default page", { exact: true }).locator("option:checked")).toHaveText("map");
  await page.getByRole("combobox", { name: "Selected screen" }).selectOption("main");
  await expect(page.getByLabel("SimBrief username", { exact: true })).toHaveValue("");
  await expect(page.getByRole("button", { name: /Import SimBrief/ })).toHaveCount(0);
  expect(actions).toEqual([]);
});

test("a selected display stays identifiable while finding apps and opening layout previews", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  const response = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name: "Station" } });
  const { id } = await response.json() as { id: string };
  await page.goto(`/devices?screen=${id}`);
  const card = page.getByRole("listitem").filter({ has: page.getByRole("link", { name: "Manage Station" }) });
  await expect(card.getByText("Selected", { exact: true })).toBeVisible();
  await page.goto("/apps");
  const search = page.getByRole("searchbox", { name: "Find an app" });
  await search.fill(" UK_RaIL ");
  await expect(page.locator('a[href="/apps/uk_rail"]')).toBeVisible();
  await expect(page.locator('a[href="/apps/clock"]')).toHaveCount(0);
  await search.fill("no-such-app");
  await expect(page.getByText("No matching apps.")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(page.locator('a[href="/apps/clock"]')).toBeVisible();
  await page.goto("/dashboards");
  await expect(page.getByRole("button", { name: /^Aviation/ }).locator("svg path").first()).toBeVisible();
});

test("transit feed controls follow source and display selection", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.request.put("/api/settings/data", { data: { simulate: true } });
  await page.goto("/apps/gtfs");
  const source = page.getByLabel("Source", { exact: true });
  const stop = page.getByLabel("Stop ID", { exact: true });
  const url = page.getByLabel("Custom TripUpdates URL", { exact: true });
  await expect(source.locator("option:checked")).toHaveText("Demo");
  await expect(stop).toHaveCount(0);
  await source.selectOption({ label: "Custom" });
  await url.fill("https://example.invalid/trips.pb");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved and applied.")).toBeVisible();
  const response = await page.request.post("/api/targets/virtual", { data: { profile: "eink-792x272", name: "Bus stop" } });
  const id = (await response.json() as { id: string }).id;
  await page.goto(`/apps/gtfs?screen=${id}`);
  await expect(page.getByRole("combobox", { name: "Selected screen" })).toHaveValue(id);
  await expect(url).toHaveValue("https://example.invalid/trips.pb");
  await source.selectOption({ label: "MassDOT" });
  await expect(url).toHaveCount(0);
  await stop.fill("5848");
  await page.getByRole("button", { name: "Save for this display" }).click();
  await expect(page.getByText("Saved for this display only.")).toBeVisible();
  await page.reload();
  await expect(stop).toHaveValue("5848");
  await source.selectOption({ label: "Custom" });
  await expect(url).toHaveValue("https://example.invalid/trips.pb");
  const shared = await page.request.get("/api/apps/gtfs");
  expect(await shared.json()).toMatchObject({ config: { source: "Custom", stop_id: "70076" } });
});
