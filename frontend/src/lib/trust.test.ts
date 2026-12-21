import { describe, expect, it } from "vitest";
import { guessPlatform, TRUST_GUIDES } from "./trust";

describe("certificate trust guides", () => {
  it("covers every platform with steps", () => {
    expect(TRUST_GUIDES.map((g) => g.id)).toEqual(["macos", "windows", "linux", "firefox", "ios", "android", "chromeos"]);
    for (const guide of TRUST_GUIDES) expect(guide.steps.length).toBeGreaterThanOrEqual(3);
  });

  it("opens the guide for the browser in use", () => {
    expect(guessPlatform("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari")).toBe("ios");
    expect(guessPlatform("Mozilla/5.0 (Linux; Android 15) Chrome/140")).toBe("android");
    expect(guessPlatform("Mozilla/5.0 (X11; CrOS x86_64 16000.0.0) Chrome/140")).toBe("chromeos");
    expect(guessPlatform("Mozilla/5.0 (Windows NT 10.0; rv:140.0) Gecko Firefox/140.0")).toBe("firefox");
    expect(guessPlatform("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140")).toBe("windows");
    expect(guessPlatform("Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0) Safari/605")).toBe("macos");
    expect(guessPlatform("Mozilla/5.0 (X11; Linux x86_64) Chrome/140")).toBe("linux");
  });
});
