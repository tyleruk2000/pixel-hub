import { describe, expect, it } from "vitest";
import { trainRule } from "../../lib/automation/form";
import { devicePlan, usesPlaylist } from "./devicePlan";

const clock = { kind: "app", app: "clock" } as const;
const mix = { kind: "playlist", playlist: "mix" } as const;
const commute = { ...trainRule(), id: "morning" };
const main = { default: clock, rules: [commute] };

describe("independent weekly plans", () => {
  it("starts with a blank week and retains the previous single assignment between rules", () => {
    expect(devicePlan(mix, main)).toEqual({ kind: "weekly", default: mix, rules: [] });
    expect(devicePlan({ kind: "main" }, main)).toEqual({ kind: "weekly", default: clock, rules: [] });
    expect(main.rules).toHaveLength(1);
  });

  it("keeps existing private rules and protects every shared playlist reference", () => {
    const own = { kind: "weekly", default: clock, rules: [{ ...commute, enabled: false, target: mix }] } as const;
    expect(devicePlan(own, main)).toEqual(own);
    expect(usesPlaylist(own, "mix")).toBe(true);
    expect(usesPlaylist({ ...own, default: mix, rules: [] }, "mix")).toBe(true);
    expect(usesPlaylist(mix, "mix")).toBe(true);
    expect(usesPlaylist(own, "another")).toBe(false);
    expect(usesPlaylist({ kind: "schedule" }, "mix")).toBe(false);
  });
});
