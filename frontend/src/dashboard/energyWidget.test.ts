import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Tile } from "./runtime/Tile";
import { widgetSpec } from "./widgets/catalogue";

function render(state: unknown, simulated = false) {
  return renderToStaticMarkup(createElement(Tile, {
    widget: { id: "w1", type: "energy.flow", app: "energy", options: {} },
    source: { rev: 1, state, meta: { health: "ok", simulated } },
    inherited: {}, lastSeen: null,
  }));
}

it("binds to Energy flow and shows signed directions and a single SIM label", () => {
  expect(widgetSpec("energy.flow")?.binding).toEqual({ kind: "fixed", app: "energy" });
  const state = { simulated: true, solar_w: 3210, battery_w: 1320, load_w: 1470, grid_w: -420, battery_percent: 78 };
  for (const meta of [false, true]) {
    const markup = render(state, meta);
    expect(markup.match(/>SIM</g)).toHaveLength(1);
    expect(markup).toContain("3.21 kW");
    expect(markup).toContain("Export");
    expect(markup).toContain("Charging");
    expect(markup).toContain("78%");
    expect(markup.match(/data-direction="supply"/g)).toHaveLength(1);
  }
  const reversed = render({ grid_w: 30, battery_w: -12 });
  expect(reversed).toContain("Import");
  expect(reversed).toContain("Discharging");
  expect(reversed.match(/data-direction="supply"/g)).toHaveLength(2);
});

it("does not draw invented readings, directions or charge", () => {
  const zero = render({ grid_w: 0, battery_w: 0, battery_percent: 0, solar_w: -1, load_w: true });
  expect(zero).toContain("0 W");
  expect(zero).toContain("0%");
  expect(zero).not.toContain("data-direction=");
  const absent = render({ solar_w: "30", battery_percent: 101, load_w: Infinity, grid_w: NaN });
  expect(absent).not.toContain("data-direction=");
  expect(absent).not.toContain("101%");
  expect(absent.match(/>--</g)).toHaveLength(4);
  expect(render(undefined)).toContain("Waiting");
});
