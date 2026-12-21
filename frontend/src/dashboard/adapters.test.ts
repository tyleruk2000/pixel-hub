import { describe, expect, it } from "vitest";
import { clockParts, clockWords, duration, frameRenderSize, scalarPaths, skyFor, sunMoonView, timerRemaining, timerView, valueAt, weatherView, worldCities } from "./adapters";
import clock from "./fixtures/clock.json";
import sunMoon from "./fixtures/sun_moon.json";
import timers from "./fixtures/timers.json";
import weather from "./fixtures/weather.json";
import worldClocks from "./fixtures/world_clocks.json";

describe("weather adapter (recorded state)", () => {
  const view = weatherView(weather);
  it("reads now, hours and days", () => {
    expect(view?.unit).toBe("°C");
    expect(view?.location).toBe("London");
    expect(view?.now?.condition).toBe("Rain showers");
    expect(view?.now?.sky).toBe("rain");
    expect(view?.now?.wind).toBe("28 km/h");
    expect(view?.hourly).toHaveLength(24);
    expect(view?.daily.length).toBeGreaterThanOrEqual(5);
  });
  it("survives missing or foreign data", () => {
    expect(weatherView(null)).toBeNull();
    expect(weatherView({ current: null, hourly: "x" })?.hourly).toEqual([]);
  });
  it("maps WMO codes to skies", () => {
    expect([0, 2, 3, 45, 53, 63, 71, 95].map(skyFor)).toEqual(["clear", "partly", "cloud", "fog", "drizzle", "rain", "snow", "storm"]);
  });
});

describe("clocks", () => {
  it("formats a time in a zone", () => {
    const p = clockParts(Date.parse("2026-11-28T09:41:27Z"), "America/New_York");
    expect([p.hours, p.minutes, p.seconds]).toEqual([4, 41, 27]);
    expect(p.weekday).toBe("Saturday");
  });
  it("reads world cities from the app or the widget's zones", () => {
    expect(worldCities(worldClocks, [], null).map((c) => c.label)).toEqual(["London", "New York", "Tokyo", "Sydney"]);
    expect(worldCities(null, ["UTC", "local"], "Europe/London").map((c) => c.label)).toEqual(["UTC", "London"]);
  });
  it("lights the right words", () => {
    expect(clockWords(9, 41)).toEqual(["it", "is", "twenty", "to", "h-ten"]);
    expect(clockWords(11, 58)).toEqual(["it", "is", "h-twelve", "oclock"]);
    expect(clockWords(15, 30)).toEqual(["it", "is", "half", "past", "h-three"]);
  });
  it("has a clock state with an ISO time", () => {
    expect(typeof valueAt(clock, "iso")).toBe("string");
  });
});

describe("sun, moon and timers (recorded state)", () => {
  it("reads the sun and moon", () => {
    const view = sunMoonView(sunMoon);
    expect(view?.sunrise).toMatch(/^2026-11-29T07:/);
    expect(view?.phase).toBe("Waning gibbous");
  });
  it("counts a running timer down locally", () => {
    const view = timerView(timers);
    expect(view?.remainingS).toBe(600);
    if (!view) throw new Error("no timer");
    const running = { ...view, status: "running", endsAt: "2026-11-28T10:00:00Z" };
    expect(timerRemaining(running, Date.parse("2026-11-28T09:59:00Z"))).toBe(60);
    expect(duration(3725)).toBe("1:02:05");
  });
});

describe("generic helpers", () => {
  it("lists scalar paths for the value picker", () => {
    expect(scalarPaths(weather)).toContain("current.temperature");
  });
  it("renders app frames at a bounded size", () => {
    expect(frameRenderSize(1600, 1000)).toEqual({ w: 640, h: 400 });
    expect(frameRenderSize(300, 200)).toEqual({ w: 304, h: 208 });
    expect(frameRenderSize(40, 40)).toEqual({ w: 128, h: 64 });
  });
});
