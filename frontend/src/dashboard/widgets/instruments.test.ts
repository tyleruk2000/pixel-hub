import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import css from "../dashboard.css?raw";
import type { Theme } from "../model";
import { DEFAULT_ENV, WidgetEnvContext } from "./context";
import { MoonDisc } from "./icons";

function phase(theme: Theme, illumination: number, waxing = true) {
  return renderToStaticMarkup(
    createElement(WidgetEnvContext, { value: { ...DEFAULT_ENV, theme } },
      createElement(MoonDisc, { illumination, waxing })),
  );
}

describe("moon phase", () => {
  it("keeps the illuminated side light on Paper and dark themes", () => {
    expect(phase("paper", 1)).toMatch(/<path[^>]*fill="var\(--panel\)"/);
    expect(phase("paper", 0)).toMatch(/<circle[^>]*fill="var\(--ink\)"/);
    expect(phase("instrument", 1)).toMatch(/<path[^>]*fill="var\(--ink\)"/);
  });

  it("projects the stated lit fraction into a crescent or gibbous disc", () => {
    // The ellipse width determines the area of light removed from or added to a half disc.
    expect(phase("paper", 0.25)).toContain("A20 20 0 0 1 24 44 A10 20 0 0 0");
    expect(phase("paper", 0.75)).toContain("A20 20 0 0 1 24 44 A10 20 0 0 1");
    expect(phase("paper", 0.25, false)).toContain("A20 20 0 0 0 24 44 A10 20 0 0 1");
  });
});

it("groups tile labels next to their values instead of pinning them to opposite edges", () => {
  const cell = /\.tiles-cell \{([^}]+)\}/.exec(css)?.[1] ?? "";
  expect(cell).toContain("grid-template-rows:");
  expect(cell).not.toContain("space-between");
});
