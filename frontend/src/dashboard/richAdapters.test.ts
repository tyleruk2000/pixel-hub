import { describe, expect, it } from "vitest";
import simulated from "./fixtures/rich-simulated.json";
import {
  aircraftView,
  airportView,
  aprsView,
  countdownParts,
  f1View,
  hfView,
  iracingView,
  meshtasticView,
  polarPoint,
  railView,
  satelliteView,
  tflView,
} from "./richAdapters";

const NOON = Date.parse("2026-11-29T12:00:00Z");

describe("aircraft", () => {
  it("reads the nearest sighting, route and surveillance range from the app", () => {
    const view = aircraftView(simulated.aircraft);
    expect(view?.rangeKm).toBe(25);
    expect(view?.aircraft[0]).toMatchObject({
      label: "BAW117", airline: "British Airways", type: "777-300ER",
      altitudeFt: 36_000, speedKt: 470, bearing: 72.1, distanceKm: 5.02,
      route: { from: "LHR", to: "JFK", progress: 0.268 },
    });
  });

  it("converts the configured nautical-mile range to kilometres for the scope", () => {
    expect(aircraftView({ radius: "10.5NM" })?.rangeKm).toBeCloseTo(19.446);
    expect(aircraftView({ radius: "25" })?.rangeKm).toBeNull();
    expect(polarPoint(90, 1)).toEqual([92, 50]);
    expect(polarPoint(0, 0.5)).toEqual([50, 29]);
  });

  it("bounds large collections and keeps invalid position and altitude values absent", () => {
    const sighting = { callsign: "TEST", bearing_deg: Infinity, distance_km: -4, altitude_ft: "10" };
    const view = aircraftView({ aircraft: [null, [], ...Array.from({ length: 1000 }, () => sighting)] });
    expect(view?.aircraft).toHaveLength(32);
    expect(view?.aircraft[0]).toMatchObject({ label: "TEST", altitudeFt: null, bearing: null, distanceKm: null });
  });
});

describe("departure boards", () => {
  it("keeps the airport schedule and observed estimates separate", () => {
    const scheduled = airportView(simulated.airport, "auto");
    expect(scheduled?.code).toBe("LHR");
    expect(scheduled?.kind).toBe("scheduled");
    expect(scheduled?.arrivals[0]).toMatchObject({
      label: "ZZ278", place: "MAD", tone: "bad",
      scheduled: "2026-11-29T11:46:00+00:00", revised: null, etaMinutes: null,
    });
    const live = airportView(simulated.airport, "live");
    expect(live?.kind).toBe("live");
    expect(live?.arrivals[0]).toMatchObject({
      label: "HLE71", place: null, status: "APPROACH", etaMinutes: 5.2, scheduled: null,
    });
    expect(airportView({ ...simulated.airport, scheduled: null }, "auto")?.kind).toBe("live");
    expect(airportView({ ...simulated.airport, scheduled: null }, "scheduled")?.kind).toBeNull();
  });

  it("preserves railway schedule times, platform zero, and disrupted services", () => {
    const view = railView(simulated.rail, 0);
    expect(view?.station).toBe("KGX (simulated)");
    expect(view?.services[0]).toMatchObject({ scheduled: "12:06", place: "Peterborough", platform: "9", status: "ON TIME", tone: "good" });
    expect(view?.services[3]).toMatchObject({ place: "Leeds", status: "CANCELLED", tone: "bad" });
    expect(view?.services[4]?.platform).toBe("BUS");
    expect(railView({ stations: [{ services: [{ platform: null }] }] }, 0)?.services[0]?.platform).toBeNull();
    expect(railView({ stations: [null, simulated.rail.stations[0]] }, 0)?.station).toBeNull();
    expect(railView({ stations: [{ services: [{ platform: "0" }] }] }, 0)?.services[0]?.platform).toBe("0");
  });

  it("drops expired TfL predictions and retains destinations and platforms", () => {
    const view = tflView(simulated.tfl, 0, NOON + 100_000);
    expect(view?.stop).toBe("Simulated Stop");
    expect(view?.arrivals[0]).toMatchObject({
      line: "Victoria", destination: "Walthamstow Central", platform: "Platform 5",
      minutes: 0,
    });
    expect(view?.arrivals.some((row) => row.expected === Date.parse("2026-11-29T12:01:09Z"))).toBe(false);
  });

  it("keeps line status available when there is no configured TfL stop", () => {
    const view = tflView({ ...simulated.tfl, stops: [] }, 0, NOON);
    expect(view?.hasStop).toBe(false);
    expect(view?.lines[0]).toMatchObject({ name: "Bakerloo", status: "Part Closure", tone: "warn" });
  });
});

describe("Formula 1", () => {
  it("reads the upcoming session and both standings", () => {
    const view = f1View(simulated.f1);
    expect(view?.next).toMatchObject({
      race: "Qatar Grand Prix", name: "FP1", start: Date.parse("2026-11-27T13:30:00Z"), underWay: false,
    });
    expect(view?.drivers[0]).toMatchObject({ label: "ANT", team: "Mercedes", position: 1, points: 402 });
    expect(view?.constructors[0]).toMatchObject({ label: "Mercedes", position: 1, points: 666 });
    expect(countdownParts(Date.parse("2026-11-27T13:30:00Z"), Date.parse("2026-11-26T10:27:56Z"))).toEqual([1, 3, 2, 4]);
    expect(countdownParts(NOON, NOON + 1000)).toBeNull();
  });

  it("reads replay classification and keeps gaps measured in laps", () => {
    const view = f1View(simulated.f1);
    expect(view?.session).toMatchObject({ live: false, lap: 22, totalLaps: 50, status: "SAFETY CAR", tone: "warn" });
    expect(view?.session?.cars[1]).toMatchObject({ label: "RUS", gap: "+1.036 s", compound: "MEDIUM" });
    const timing = { session: { classification: [
      { position: 1, code: "VER", gap_to_leader: 0 },
      { position: 2, code: "ANT", gap_to_leader: -2 },
      { position: 3, code: "NOR", gap_to_leader: null },
    ] } };
    expect(f1View(timing)?.session?.cars.map((row) => row.gap)).toEqual(["Leader", "+2 laps", null]);
  });
});

describe("radio and satellite", () => {
  it("chooses the first pass that has not yet set, including an in-progress pass", () => {
    const view = satelliteView(simulated.satellites, Date.parse("2026-11-29T16:04:00Z"));
    expect(view?.passes[0]).toMatchObject({
      label: "ISS", elevation: 71.1, downlinkMhz: 437.8, underWay: true,
    });
    expect(view?.passes[0]?.track).toHaveLength(25);
    expect(satelliteView(simulated.satellites, Date.parse("2026-11-29T16:12:00Z"))?.passes[0]?.rise)
      .toBe(Date.parse("2026-11-29T17:37:09.343289Z"));
  });

  it("reads separate day and night propagation estimates and allows missing indices", () => {
    const view = hfView(simulated.hf);
    expect(view).toMatchObject({ sfi: 87, kp: 1, estimated: true });
    expect(view?.bands[1]).toEqual({ band: "30-20", day: "GOOD", night: "POOR" });
    expect(hfView({ bands: [{ band: "20", day: null }], space_weather: { sfi: NaN, kp: 0 } }))
      .toMatchObject({ sfi: null, kp: 0, bands: [{ band: "20", day: null, night: null }] });
  });

  it("reads APRS station identity from the metric state without needing a location", () => {
    expect(aprsView(simulated.aprs)?.stations[0]).toMatchObject({
      label: "SIM1-9", kind: "vehicle", packets: 3, distanceKm: 5.8, via: "IG SIM3-10",
    });
    expect(aprsView({ stations: [{ callsign: "M0ABC", distance_km: null }] })?.stations[0]?.distanceKm).toBeNull();
  });

  it("recognizes Meshtastic external power and preserves zero hops", () => {
    expect(meshtasticView(simulated.meshtastic)?.nodes[0]).toMatchObject({
      label: "HOME", description: "Sim home base", battery: "PWR", snr: 9.45, hops: 0,
    });
    expect(meshtasticView({ nodes: [{ id: "!12345678", battery: 0 }] })?.nodes[0])
      .toMatchObject({ label: "!12345678", battery: "0%" });
  });
});

describe("iRacing", () => {
  it("converts speed from metres per second and preserves litre fuel estimates and zero brake", () => {
    const view = iracingView(simulated.iracing, "metric");
    expect(view).toMatchObject({ track: "Road Atlanta", running: true, fuelEstimate: true, speedUnit: "km/h" });
    expect(view?.telemetry).toMatchObject({ gear: 3, lap: 14, fuelL: 4.598, throttle: 1, brake: 0 });
    expect(view?.telemetry?.speed).toBeCloseTo(122.0652);
    expect(iracingView(simulated.iracing, "imperial")?.telemetry?.speed).toBeCloseTo(75.8478);
  });

  it("keeps unavailable telemetry absent and represents null and malformed channels", () => {
    expect(iracingView({ running: false, telemetry: simulated.iracing.telemetry }, "metric")?.telemetry).toBeNull();
    const telemetry = iracingView({ running: true, telemetry: {
      speed_mps: Infinity, gear: -1, brake: 4, throttle: 0, rpm: null,
    } }, "metric")?.telemetry;
    expect(telemetry).toMatchObject({ speed: null, gear: -1, brake: null, throttle: 0, rpm: null });
  });
});

it("accepts unknown top-level values without fabricating any records", () => {
  const invalid = [] as unknown;
  expect(aircraftView(invalid)).toBeNull();
  expect(airportView(invalid, "auto")).toBeNull();
  expect(railView(invalid, 0)).toBeNull();
  expect(tflView(invalid, 0, NOON)).toBeNull();
  expect(f1View(invalid)).toBeNull();
  expect(satelliteView(invalid, NOON)).toBeNull();
  expect(hfView(invalid)).toBeNull();
  expect(aprsView(invalid)).toBeNull();
  expect(meshtasticView(invalid)).toBeNull();
  expect(iracingView(invalid, "imperial")).toBeNull();
});
