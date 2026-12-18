import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import { zoneOffsetMinutes } from "../adapters";
import { WeatherHourly } from "./weather";
import { SunMoon } from "./misc";

vi.mock("./useSize", () => ({ useSize: () => [null, { width: 600, height: 220 }] }));

afterEach(() => { vi.useRealTimers(); });

it.each([
  ["2026-12-31T23:30Z", "Australia/Sydney", 660],
  ["2026-01-01T00:30Z", "Pacific/Honolulu", -600],
  ["2026-10-04T19:30Z", "Pacific/Kiritimati", 840],
  ["2026-01-01T19:30Z", "Asia/Kathmandu", 345],
  ["2026-03-29T00:30Z", "Europe/London", 0],
  ["2026-03-29T01:30Z", "Europe/London", 60],
] as const)("computes the offset including calendar rollover at %s in %s", (when, zone, offset) => {
  expect(zoneOffsetMinutes(Date.parse(when), zone)).toBe(offset);
});

function chart(temperatures: (number | null)[]) {
  vi.useFakeTimers();
  vi.setSystemTime(Date.parse("2026-01-01T00:30Z"));
  const hourly = temperatures.map((temperature, i) => ({
    time: new Date(Date.UTC(2026, 0, 1, i)).toISOString(), temperature, precipitation_pct: 5 * i,
  }));
  return renderToStaticMarkup(createElement(WeatherHourly, {
    widget: { id: "w1", type: "weather.hourly", options: {} }, state: { hourly }, meta: undefined,
  }));
}

it("breaks the line at unknown observations and labels the precipitation scale", () => {
  const svg = chart([0, 4, null, 7, 8, 5]);
  expect(svg.match(/class="chart-line"/g)).toHaveLength(2);
  expect(svg).toContain("Rain");
  expect(svg).toContain("°C");
});

it("never draws an empty temperature path or presents Infinity as a reading", () => {
  const svg = chart([null, null, null]);
  expect(svg).not.toMatch(/Infinity|NaN|class="chart-line"/);
  expect(svg).toContain("--");
});

it("rounds daylight duration to whole minutes before splitting hours and minutes", () => {
  const markup = renderToStaticMarkup(createElement(SunMoon, {
    widget: { id: "w1", type: "sun_moon", options: {} }, meta: undefined,
    state: { sun: { day_length_s: 8 * 3600 - 15 } },
  }));
  expect(markup).toContain("8h 00");
});
