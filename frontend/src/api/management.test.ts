import { describe, expect, it } from "vitest";
import { dashboardApi } from "../dashboard/api";
import type { BrowserScreen, DashboardBody } from "../dashboard/model";
import { ApiClient } from "./client";
import { endpoints } from "./endpoints";

function recordRequests() {
  const calls: unknown[][] = [];
  const client = new ApiClient({ fetch: (path, init) => {
    expect(init.credentials).toBe("same-origin");
    expect(init.cache).toBe("no-store");
    const call = [init.method, path];
    calls.push(typeof init.body === "string" ? [...call, JSON.parse(init.body) as unknown] : call);
    return Promise.resolve(new Response("{}"));
  } });
  return { calls, api: endpoints(client), dashboards: dashboardApi(client) };
}

describe("per-screen management", () => {
  it("keeps overrides, actions and stale assignment protection scoped to one screen", async () => {
    const { calls, api } = recordRequests();
    const id = "desk/left";
    const app = "uk#rail";
    const path = "/api/targets/desk%2Fleft";
    const scoped = path + "/apps/uk%23rail";
    const update = { assignment: { kind: "app", app }, expected_assignment: { kind: "main" } } as const;
    await api.target(id);
    await api.putTarget(id, update);
    await api.targetAppConfig(id, app);
    await api.putTargetAppConfig(id, app, { station: "WNT" });
    await api.targetActions(id, app);
    await api.runTargetAction(id, app, "page/next", "r2", false);
    await api.resetTargetAppConfig(id, app);
    expect(calls).toEqual([
      ["GET", path], ["PUT", path, update],
      ["GET", scoped + "/config"], ["PUT", scoped + "/config", { config: { station: "WNT" } }],
      ["GET", scoped + "/actions"], ["POST", scoped + "/actions/page%2Fnext", { revision: "r2", inherited: false }],
      ["DELETE", scoped + "/config", {}],
    ]);
  });

  it("addresses the virtual screen for diagnostics, brightness and input", async () => {
    const { calls, api } = recordRequests();
    const events = [{ kind: "swipe", direction: "right" }] as const;
    const path = "/api/targets/v1";
    await api.profiles();
    await api.addVirtual("matrix", "Desk");
    await api.targets();
    await api.targetCommand("v1", "set_brightness", { value: 15 });
    await api.targetCommand("v1", "identify");
    await api.targetTestPattern("v1", 8);
    await api.targetInput("v1", events);
    await api.targetDiagnostics("v1");
    await api.deleteTarget("v1");
    expect(calls).toEqual([
      ["GET", "/api/targets/profiles"], ["POST", "/api/targets/virtual", { profile: "matrix", name: "Desk" }],
      ["GET", "/api/targets"], ["POST", path + "/commands", { command: "set_brightness", value: 15 }],
      ["POST", path + "/commands", { command: "identify" }], ["POST", path + "/test-pattern", { duration_s: 8 }],
      ["POST", path + "/input", { events }], ["GET", path + "/diagnostics"], ["DELETE", path],
    ]);
  });

  it("sends pairing codes and replacement keys only in request bodies", async () => {
    const { calls, api } = recordRequests();
    await api.pendingDevices();
    await api.approveDevice("012345", "Desk", "Home", "old");
    await api.rejectDevice("other/2");
    await api.revokeTarget("old");
    await api.secrets();
    await api.putSecret("rail/key", "test value");
    await api.deleteSecret("rail/key");
    expect(calls).toEqual([
      ["GET", "/api/devices/pending"],
      ["POST", "/api/devices/approve", { code: "012345", name: "Desk", group: "Home", replace: "old" }],
      ["DELETE", "/api/devices/pending/other%2F2"], ["POST", "/api/targets/old/revoke", {}],
      ["GET", "/api/settings/secrets"], ["PUT", "/api/settings/secrets/rail%2Fkey", { value: "test value" }],
      ["DELETE", "/api/settings/secrets/rail%2Fkey"],
    ]);
  });

  it("keeps temporary content, takeover decisions and resuming the main schedule distinct", async () => {
    const { calls, api } = recordRequests();
    const event = { source: "test", kind: "bell", title: "Door", detail: null, priority: 1, hold_s: 30 };
    await api.automation();
    await api.selectApp("clock");
    await api.sendEvent(event);
    await api.pendingEvent("stay");
    await api.pendingEvent("go");
    await api.dismissEvent();
    await api.resumeSchedule();
    expect(calls).toEqual([
      ["GET", "/api/automation"], ["POST", "/api/display/active", { app: "clock" }],
      ["POST", "/api/events", event], ["POST", "/api/events/pending/stay", {}],
      ["POST", "/api/events/pending/go", {}], ["DELETE", "/api/events/active"], ["DELETE", "/api/display/active"],
    ]);
  });
});

describe("browser screens and marketplace", () => {
  it("preserves a pinned page and sends the last revision when editing and removing a screen", async () => {
    const { calls, dashboards } = recordRequests();
    const assignment = { name: "Hall", group: "Home", dashboard_id: "morning", page_id: null };
    const screen: BrowserScreen = { ...assignment, id: "1/2", kind: "browser", revision: 3, dashboard_name: "Morning", page_name: "" };
    await dashboards.screens();
    await dashboards.addScreen(assignment);
    await dashboards.editScreen(screen, { ...assignment, page_id: "trains" });
    await dashboards.removeScreen(screen);
    const path = "/api/dashboards/screens";
    expect(calls).toEqual([
      ["GET", path], ["POST", path, assignment],
      ["PUT", path + "/1%2F2", { ...assignment, page_id: "trains", revision: 3 }],
      ["DELETE", path + "/1%2F2", { revision: 3 }],
    ]);
  });

  it("keeps online browsing opt-in and reviews layouts without creating a dashboard", async () => {
    const { calls, dashboards } = recordRequests();
    const url = "https://example.org/layouts.json";
    const preset = { format: "pixelhub-layout", version: 1 };
    const market = "/api/dashboards/marketplace";
    await dashboards.gallery();
    await dashboards.catalogueAddress();
    await dashboards.browseCatalogue(null, false);
    await dashboards.browseCatalogue(url, true);
    await dashboards.review(preset);
    await dashboards.forgetCatalogue();
    expect(calls).toEqual([
      ["GET", market], ["GET", market + "/catalogue"], ["POST", market + "/catalogue", { url: null, remember: false }],
      ["POST", market + "/catalogue", { url, remember: true }], ["POST", market + "/review", preset],
      ["DELETE", market + "/catalogue", {}],
    ]);
  });

  it("separates importing, draft changes, publishing, layout export and sharing", async () => {
    const { calls, dashboards } = recordRequests();
    const body: DashboardBody = {
      name: "Morning", theme: "paper", appearance: {}, access: "private", public_control: false,
      display: { rotate: false, dwell_s: 30, header: true, burn_in: { shift: true, dim_after_min: 0, night_screen: false } },
      pages: [{ id: "a", name: "One", rows: 6, portrait: "auto", widgets: [] }],
    };
    const id = "hall #1";
    const path = "/api/dashboards/hall%20%231";
    await dashboards.importBody(body);
    await dashboards.get(id);
    await dashboards.saveDraft(id, body);
    await dashboards.discardDraft(id);
    await dashboards.publish(id, body);
    await dashboards.preset(id);
    await dashboards.createLink(id, false);
    await dashboards.revokeLink(id);
    expect(calls).toEqual([
      ["POST", "/api/dashboards", { dashboard: body }], ["GET", path], ["PUT", path + "/draft", body],
      ["DELETE", path + "/draft"], ["PUT", path, body], ["GET", path + "/preset"],
      ["POST", path + "/link", { control: false }], ["DELETE", path + "/link"],
    ]);
  });
});
