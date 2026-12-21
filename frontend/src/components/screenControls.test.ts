import { createElement as h } from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AppInfo, Assignment, Automation, DisplayTarget, TargetStatus } from "../api/types";
import { InstallHelp } from "./InstallHelp";
import { QuickBrightness, TargetQuickControls } from "./QuickControls";

vi.mock("../hooks/useApi", () => ({ useApi: () => ({ api: {} }) }));
vi.mock("../hooks/useScreens", () => ({ useScreens: () => ({ targets: { resource: { error: null } } }) }));

function target(assignment: Assignment, status: TargetStatus = "online", brightness: number | null = null) {
  return {
    id: "hall", assignment, status,
    settings: { brightness }, effective: { brightness: brightness ?? 40 },
    capabilities: { brightness_control: true },
  } as DisplayTarget;
}

describe("brightness", () => {
  it("distinguishes a local setting from an inherited value at the same level", () => {
    const show = (level: number | null) => render(h(QuickBrightness, { target: target({ kind: "main" }, "online", level), automation: null }));
    expect(show(null)).toContain("Following main · 40%");
    expect(show(null)).toMatch(/aria-pressed="true"[^>]*>Auto</);
    expect(show(40)).not.toContain("Following main");
    expect(show(40)).toMatch(/aria-pressed="true"[^>]*>40%</);
  });

  it("hides unsupported controls and shows an unknown reading during loading", () => {
    const screen = target({ kind: "main" });
    expect(render(h(QuickBrightness, { target: { ...screen, capabilities: { ...screen.capabilities, brightness_control: false } }, automation: null }))).toBe("");
    const pending = render(h(QuickBrightness, { automation: null }));
    expect(pending).toContain(">--<");
    expect(pending).not.toContain(">Auto<");
  });

  it("sends users to Automation only when a schedule owns the main level", () => {
    const controls = (enabled: boolean, night: boolean, level: number | null) => render(h(QuickBrightness, {
      automation: { status: { night, brightness: 15 }, settings: { brightness: { enabled }, night: { brightness: level } } } as Automation,
    }));
    for (const html of [controls(true, false, null), controls(false, true, 15)]) {
      expect(html).toContain('href="/automation"');
      expect(html).not.toContain("<button");
    }
    expect(controls(false, true, null)).toContain("<button");
    expect(controls(false, false, 15)).toContain("<button");
  });
});

describe("content picker", () => {
  const apps = [
    { id: "clock", manifest: { name: "Clock" }, enabled: true, renderable: true },
    { id: "rail", manifest: { name: "Trains" }, enabled: true, renderable: false },
    { id: "city", manifest: { name: "City" }, enabled: false, renderable: true },
  ] as AppInfo[];
  const show = (screen: DisplayTarget) => render(h(TargetQuickControls, { target: screen, apps, automation: null }));
  it("prefers the device's supported apps and keeps an unavailable assignment visible", () => {
    const screen = target({ kind: "app", app: "rail" });
    const local = show({ ...screen, available_apps: ["rail", "city"] });
    expect(local).toContain("Trains");
    expect(local).not.toMatch(/>Clock<|>City</);
    expect(show(screen)).toContain("Clock");
    expect(show(screen)).toMatch(/<option disabled=""[^>]*>rail</);
    expect(show(target({ kind: "main" }))).toContain("Follow main");
  });
  it("links to the appropriate editor without replacing schedules or playlists", () => {
    const weekly = show(target({ kind: "weekly", default: { kind: "app", app: "clock" }, rules: [] }));
    const playlist = show(target({ kind: "playlist", playlist: "day" }));
    expect(weekly).toContain('href="/automation"');
    expect(playlist).toContain('href="/devices/hall"');
    expect(weekly + playlist).not.toContain("Display content");
  });
  it("distinguishes delayed changes from a device that cannot be controlled", () => {
    for (const status of ["offline", "sleeping"] as const) {
      expect(show(target({ kind: "main" }, status))).toContain("when this screen reconnects");
    }
    for (const status of ["pending", "revoked"] as const) {
      const html = show(target({ kind: "main" }, status));
      expect(html).toContain("This screen is unavailable");
      expect(html).not.toContain("<fieldset");
    }
  });
});

describe("mobile installation", () => {
  afterEach(() => { vi.unstubAllGlobals(); });
  function help(secure: boolean, installed: boolean) {
    vi.stubGlobal("window", { isSecureContext: secure, matchMedia: (query: string) => ({ matches: installed && query === "(display-mode: standalone)" }) });
    return render(h(InstallHelp));
  }
  it("directs insecure browsers to TLS setup and explains the connection requirement", () => {
    expect(help(false, false)).toContain('href="/settings#https"');
    expect(help(true, false)).not.toContain("Set up HTTPS");
    expect(help(true, false)).toContain("Controls need a live connection");
  });
  it("hides the install guide on an already installed screen", () => {
    expect(help(true, true)).toBe("");
  });
});
