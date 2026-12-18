import { describe, expect, it } from "vitest";
import { matchRoute, sectionPath } from "./routes";

describe("matchRoute", () => {
  it("maps the management sections", () => {
    expect(matchRoute("/")).toEqual({ page: "manage", section: "overview" });
    expect(matchRoute("/apps")).toEqual({ page: "manage", section: "apps" });
    expect(matchRoute("/apps/clock")).toEqual({ page: "manage", section: "apps", app: "clock" });
    expect(matchRoute("/displays/")).toEqual({ page: "manage", section: "displays" });
    expect(matchRoute("/automation")).toEqual({ page: "manage", section: "automation" });
    expect(matchRoute("/settings")).toEqual({ page: "manage", section: "settings" });
    expect(matchRoute("/devices")).toEqual({ page: "manage", section: "devices" });
    expect(matchRoute("/devices/virt_0123456789ab")).toEqual({ page: "manage", section: "devices", target: "virt_0123456789ab" });
    expect(matchRoute("/devices/main")).toEqual({ page: "manage", section: "devices", target: "main" });
  });

  it("maps the display pages", () => {
    expect(matchRoute("/display")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/matrix")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/clock")).toEqual({ page: "display", app: "clock" });
    expect(matchRoute("/display/device/dev_0123456789ab")).toEqual({ page: "device", target: "dev_0123456789ab" });
  });

  it("rejects unknown or malformed paths", () => {
    expect(matchRoute("/nope")).toEqual({ page: "not-found" });
    expect(matchRoute("/settings/x")).toEqual({ page: "not-found" });
    expect(matchRoute("/apps/clock/extra")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/a/b")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/device")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/device/../x")).toEqual({ page: "not-found" });
    expect(matchRoute("/devices/x")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/%E0%A4%A")).toEqual({ page: "not-found" });
  });

  it("maps dashboards: the display and the editor", () => {
    expect(matchRoute("/display/dashboard")).toEqual({ page: "dashboard", id: undefined });
    expect(matchRoute("/display/dashboard/db_ab12cd34")).toEqual({ page: "dashboard", id: "db_ab12cd34" });
    expect(matchRoute("/display/dashboard/br_ab12cd34")).toEqual({ page: "dashboard", id: "br_ab12cd34" });
    expect(matchRoute("/dashboards/br_ab12cd34")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/dashboard/nope")).toEqual({ page: "not-found" });
    expect(matchRoute("/dashboards")).toEqual({ page: "manage", section: "dashboards" });
    expect(matchRoute("/dashboards/db_ab12cd34")).toEqual({ page: "manage", section: "dashboards", dashboard: "db_ab12cd34" });
  });

  it("builds section paths", () => {
    expect(sectionPath("overview")).toBe("/");
    expect(sectionPath("apps")).toBe("/apps");
  });
});
