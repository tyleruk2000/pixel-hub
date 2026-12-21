import { describe, expect, it } from "vitest";
import css from "./dashboard.css?raw";
import { THEMES, THEME_TOKENS } from "./themes";

function block(selector: string): string {
  const start = css.indexOf(`${selector} {`);
  if (start < 0) throw new Error(`no ${selector} block`);
  return css.slice(start, css.indexOf("}", start));
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * (r ?? 0) + 0.7152 * (g ?? 0) + 0.0722 * (b ?? 0);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return ((hi ?? 0) + 0.05) / ((lo ?? 0) + 0.05);
}

function token(text: string, name: string): string {
  const match = new RegExp(`${name}:\\s*(#[0-9a-f]{6})`, "i").exec(text);
  if (!match?.[1]) throw new Error(`${name} missing`);
  return match[1];
}

describe("dashboard themes", () => {
  it("loads the stylesheet", () => {
    expect(css.length).toBeGreaterThan(1000);
  });
  for (const theme of THEMES) {
    const text = theme.id === "instrument" ? block(".dash") : block(`.dash[data-theme="${theme.id}"]`);
    it(`${theme.id} defines every colour token`, () => {
      for (const name of THEME_TOKENS) expect(text, name).toMatch(new RegExp(`${name}:`));
    });
    it(`${theme.id} text meets WCAG AA on its panels`, () => {
      const panel = token(text, "--panel");
      for (const name of ["--ink", "--dim", "--faint", "--accent-amber", "--good", "--bad"]) {
        expect(contrast(token(text, name), panel), name).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
});
