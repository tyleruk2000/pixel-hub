import { describe, expect, it } from "vitest";
import { matchRoute } from "./routes";

describe("matchRoute", () => {
  it("maps the documented paths", () => {
    expect(matchRoute("/")).toEqual({ page: "landing" });
    expect(matchRoute("/display")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/matrix")).toEqual({ page: "display", app: undefined });
    expect(matchRoute("/display/clock")).toEqual({ page: "display", app: "clock" });
    expect(matchRoute("/display/testpattern")).toEqual({ page: "display", app: "testpattern" });
  });

  it("rejects unknown or malformed paths", () => {
    expect(matchRoute("/settings")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/a/b")).toEqual({ page: "not-found" });
    expect(matchRoute("/display/%E0%A4%A")).toEqual({ page: "not-found" });
  });
});
