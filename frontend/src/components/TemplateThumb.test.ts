import { createElement as h } from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import catalogue from "../../../community/layouts.json?raw";
import type { LayoutPreset } from "../dashboard/model";
import { TemplateThumb } from "./TemplateThumb";

const { entries } = JSON.parse(catalogue) as { entries: { name: string; preset: LayoutPreset }[] };

describe("marketplace thumbnails", () => {
  it.each(entries)("draws the first page of $name without remote content or readings", ({ preset }) => {
    const page = preset.pages[0];
    if (!page) throw new Error("Catalogue entry has no pages");
    const html = render(h(TemplateThumb, { body: preset }));
    expect(html).toContain('viewBox="0 0 120 ' + String(page.rows * 10) + '"');
    expect(html.match(/<g transform="translate\(\d+\.9 /g)).toHaveLength(page.widgets.length);
    expect(html).not.toMatch(/<text|<image|href=|NaN|undefined/);
  });

  it("ignores unknown widget names and subsequent pages without interpolating input into the SVG", () => {
    const landscape = { x: 0, y: 0, w: 4, h: 3 };
    const preview = (type: string) => render(h(TemplateThumb, { body: { theme: "paper", pages: [
      { rows: 6, widgets: [{ type, landscape }] },
      { rows: 7, widgets: [{ type: "clock.analog", landscape }] },
    ] } }));
    expect(preview("<script>")).toBe(preview("unknown"));
    expect(preview("unknown")).not.toContain("<circle");
    expect(render(h(TemplateThumb, { body: { theme: "paper", pages: [] } }))).toBe("");
  });
});
