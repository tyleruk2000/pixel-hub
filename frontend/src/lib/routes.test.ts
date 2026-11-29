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
  });

  it("maps the display pages", () => {
    expect(matchRoute("/display")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/matrix")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/clock")).toEqual({ page: "display", app: "clock" });
  });

  it("rejects unknown or malformed paths", () => {
    expect(matchRoute("/nope")).toEqual({ page: "not-found" });
    expect(matchRoute("/settings/x")).toEqual({ page: "not-found" });
    expect(matchRoute("/apps/clock/extra")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/a/b")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/%E0%A4%A")).toEqual({ page: "not-found" });
  });

  it("builds section paths", () => {
    expect(sectionPath("overview")).toBe("/");
    expect(sectionPath("apps")).toBe("/apps");
  });
});
