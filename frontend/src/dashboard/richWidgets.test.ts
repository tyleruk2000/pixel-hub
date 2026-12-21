import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import simulated from "./fixtures/rich-simulated.json";
import type { Options, Widget } from "./model";
import { Tile } from "./runtime/Tile";
import type { SourceMeta } from "./stream";

function tile(type: string, app: string, state: unknown, options: Options = {}, meta: SourceMeta = { health: "ok", simulated: true }) {
  const widget: Widget = { id: "w1", type, app, options, landscape: { x: 0, y: 0, w: 6, h: 4 } };
  return renderToStaticMarkup(createElement(Tile, {
    widget, source: { rev: 1, state, meta }, inherited: {}, lastSeen: null,
  }));
}

it.each([
  ["aircraft", "aircraft", simulated.aircraft, { view: "card" }, "777-300ER"],
  ["aircraft", "aircraft", simulated.aircraft, { view: "radar" }, "Aircraft radar"],
  ["aircraft", "aircraft", simulated.aircraft, { view: "list" }, "GBXYZ"],
  ["airport.board", "airport_board", simulated.airport, {}, "ZZ278"],
  ["airport.board", "airport_board", simulated.airport, { source: "live" }, "5.2 min est"],
  ["rail.departures", "uk_rail", simulated.rail, {}, "CANCELLED"],
  ["tfl.departures", "tfl", simulated.tfl, {}, "Brixton"],
  ["f1", "f1", simulated.f1, { view: "countdown" }, "Qatar Grand Prix"],
  ["f1", "f1", simulated.f1, { view: "standings", standings: "constructors" }, "Mercedes"],
  ["f1", "f1", simulated.f1, { view: "leaderboard" }, "SAFETY CAR"],
  ["satellite.passes", "satellites", simulated.satellites, {}, "71.1°"],
  ["hf.bands", "hf-conditions", simulated.hf, {}, "Band estimates"],
  ["aprs.stations", "aprs", simulated.aprs, {}, "SIM1-9"],
  ["meshtastic.nodes", "meshtastic", simulated.meshtastic, {}, "PWR"],
  ["iracing.telemetry", "iracing", simulated.iracing, {}, "km/h"],
] as const)("renders %s in the normal dashboard tile", (type, app, state, options, expected) => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-11-26T18:30:04Z"));
  try {
    const markup = tile(type, app, state, options);
    expect(markup).toContain(expected);
    expect(markup).toContain('data-tone="sim">SIM');
    expect(markup).not.toContain("could not draw");
  } finally {
    vi.useRealTimers();
  }
});

it("keeps the shared stale and SIM labels and displays missing numeric values as dashes", () => {
  const markup = tile("iracing.telemetry", "iracing", { running: true, telemetry: { gear: 0 } }, {}, {
    health: "ok", simulated: true, data: "stale",
  });
  expect(markup).toContain('data-tone="stale">STALE');
  expect(markup).toContain('data-tone="sim">SIM');
  expect(markup).toContain(">N<");
  expect(markup).toContain(">--<");
  expect(markup).not.toContain("NaN");
});

it("reports absent timetable values without guessing a platform or estimated time", () => {
  const markup = tile("rail.departures", "uk_rail", { stations: [{ services: [{ place: "Leeds" }] }] });
  expect(markup).toContain("Leeds");
  expect(markup).toContain(">--<");
  expect(markup).not.toContain("ON TIME");
});

it("plots the reported ground track and keeps its direction distinct from the observer's bearing", () => {
  const card = tile("aircraft", "aircraft", simulated.aircraft, { view: "card" });
  expect(card).toContain("Ground track 282°");
  expect(card).toContain("rotate(282.05 50 50)");
  const missing = tile("aircraft", "aircraft", { aircraft: [{ callsign: "TEST", bearing_deg: 123 }] }, { view: "card" });
  expect(missing).toContain("Track --");
  expect(missing).not.toContain("rotate(");
});

it("selects departures by default on compact boards when only departures are present", () => {
  const card = tile("airport.board", "airport_board", { live: { departures: [{ callsign: "TEST" }] } });
  expect(card).toContain('aria-pressed="true">Departures');
});
