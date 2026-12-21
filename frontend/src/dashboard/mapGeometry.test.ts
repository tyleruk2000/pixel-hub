import { describe, expect, it } from "vitest";
import recorded from "./fixtures/rich-simulated.json";
import { mapPoints, mapView, toMapPixel, trackPath, waterPaths } from "./mapGeometry";

describe("map positions", () => {
  it("reads the existing aircraft, APRS and Meshtastic position feeds", () => {
    expect(mapPoints(recorded.aircraft, "aircraft", {})[0]).toMatchObject({
      coordinates: [-0.3810136606167589, 51.48383767995525], label: "BAW117",
    });
    expect(mapPoints(recorded.aprs, "aprs", {})[0]?.label).toBe("SIM1-9");
    expect(mapPoints(recorded.meshtastic, "meshtastic", {})[0]?.label).toBe("HOME");
  });

  it("reads nested custom paths from a collection or a single position", () => {
    const station = { location: { x: 0, y: 0 }, name: "  Zero  " };
    const fields = { latitudePath: "location.y", longitudePath: "location.x", labelPath: "name" };
    const expected = [{ coordinates: [0, 0], label: "Zero" }];
    expect(mapPoints(station, "plugin", fields)).toEqual(expected);
    expect(mapPoints({ data: { stations: [station] } }, "plugin", { ...fields, pointsPath: "data.stations" })).toEqual(expected);
  });

  it("keeps invalid samples as gaps and bounds marker count and label length", () => {
    const missing = [null, {}, { longitude: 0 }, { latitude: 91, longitude: 0 },
      { latitude: 0, longitude: -181 }, { latitude: "0", longitude: 0 },
      { latitude: 0, longitude: Number.NaN }, { latitude: Number.POSITIVE_INFINITY, longitude: 0 }];
    const valid = { latitude: -90, longitude: 180, name: "x".repeat(500) };
    const repeated = Array.from({ length: 600 }, () => valid);
    const points = mapPoints([...missing, ...repeated], "plugin", { labelPath: "name" });
    expect(points.slice(0, missing.length)).toEqual(missing.map(() => null));
    expect(points).toHaveLength(256);
    expect(points[missing.length]?.label?.length).toBeLessThan(100);
    expect(points[missing.length]?.coordinates).toEqual([180, -90]);
    expect(mapPoints({ positions: [valid] }, "plugin", { pointsPath: "unknown" })).toEqual([]);
  });
});

describe("map projection", () => {
  it("keeps points on either side of the date line together in an automatic view", () => {
    const view = mapView([[179, 42], [-179, 41]], 380, 240);
    expect(view.spanLon).toBeLessThan(12);
    const [left] = toMapPixel([179, 42], view);
    const [right] = toMapPixel([-179, 41], view);
    expect(left).toBeGreaterThan(0);
    expect(right).toBeLessThan(view.width);
    expect(right - left).toBeGreaterThan(10);
  });

  it("fits a whole world inside a portrait tile and handles a position on a pole", () => {
    const world = mapView([], 300, 480);
    expect([world.width, world.height, world.spanLon, world.spanLat]).toEqual([300, 150, 360, 180]);
    expect(toMapPixel([0, 0], world)).toEqual([150, 75]);
    const pole = mapView([[33, 90]], 300, 480);
    expect(pole.top).toBe(90);
    expect(toMapPixel([33, 90], pole)[1]).toBe(0);
  });

  it("cuts tracks at both sides of the date line and at invalid samples", () => {
    expect(trackPath([[179, 6], [-179, 4], null, [-179, 3], [179, 1]])).toBe(
      "M179 -6L180 -5M-180 -5L-179 -4M-179 -3L-180 -2M180 -2L179 -1",
    );
    const edge = trackPath([[180, 0], [-180, 0]]);
    expect(edge).toBe("M-180 0L-180 0");
  });
});

describe("lake polygons", () => {
  it("closes lake and island outlines, including older maps with no water layer", () => {
    expect(waterPaths({})).toEqual({ lakes: "", islands: "" });
    expect(waterPaths({
      lakes: [[[-87, 42], [-87, 45], [-86, 44]]],
      islands: [[[-86.5, 43], [-86.4, 43.1], [-86.5, 43.1]]],
    })).toEqual({
      lakes: "M-87 -42L-87 -45L-86 -44Z", islands: "M-86.5 -43L-86.4 -43.1L-86.5 -43.1Z",
    });
  });
});
