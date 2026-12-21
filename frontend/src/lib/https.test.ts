import { describe, expect, it } from "vitest";
import type { HttpsStatus } from "../api/types";
import { daysUntil, httpsAddress, httpsSummary, secureForFlashing } from "./https";

const status = (state: HttpsStatus["state"]): HttpsStatus => ({
  settings: { enabled: true, port: 8443, mode: "generated" },
  installed: true,
  state,
  message: null,
  certificate: null,
  ca: null,
  imported: null,
  warnings: [],
});

describe("https", () => {
  it("summarises the listener state", () => {
    expect(httpsSummary(status("serving"))).toEqual({ tone: "ok", label: "Serving on 8443" });
    expect(httpsSummary(status("not_running")).label).toBe("Restart required");
    expect(httpsSummary(status("off")).tone).toBe("off");
    expect(httpsSummary(status("not_installed")).tone).toBe("failed");
  });

  it("builds addresses for this host", () => {
    expect(httpsAddress("pixelhub.local", 8443)).toBe("https://pixelhub.local:8443/");
    expect(httpsAddress("::1", 8443)).toBe("https://[::1]:8443/");
    expect(httpsAddress("display.lan", 443)).toBe("https://display.lan/");
  });

  it("counts days to expiry", () => {
    expect(daysUntil("2026-12-31T00:00:00Z", new Date("2026-12-01T00:00:00Z"))).toBe(30);
    expect(daysUntil("2026-11-30T00:00:00Z", new Date("2026-12-01T00:00:00Z"))).toBe(-1);
  });

  it("knows where Web Serial works", () => {
    expect(secureForFlashing("https:", "pixelhub.local")).toBe(true);
    expect(secureForFlashing("http:", "localhost")).toBe(true);
    expect(secureForFlashing("http:", "192.168.1.9")).toBe(false);
  });
});
