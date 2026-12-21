import { valueAt } from "./adapters";
import type { Options } from "./model";

export type Coordinates = readonly [longitude: number, latitude: number];

export interface MapPoint {
  readonly coordinates: Coordinates;
  readonly label: string | null;
}

export interface MapView {
  readonly left: number;
  readonly top: number;
  readonly spanLon: number;
  readonly spanLat: number;
  readonly width: number;
  readonly height: number;
}

const MAX_POINTS = 256;
const MAX_PATH = 120;
const MAX_LABEL = 40;
const BUILTIN_FIELDS = new Map([
  ["aircraft", ["aircraft", "callsign"]],
  ["aprs", ["stations", "callsign"]],
  ["meshtastic", ["nodes", "short_name"]],
  ["meshcore", ["nodes", "short_name"]],
]);

function field(options: Options, key: string, fallback: string): string {
  const value = options[key];
  return typeof value === "string" ? value.slice(0, MAX_PATH).trim() || fallback : fallback;
}

function coordinate(value: unknown, limit: number): value is number {
  return typeof value === "number" && Number.isFinite(value) && Math.abs(value) <= limit;
}

/** The collection path is relative to app state. Other paths are relative to each position. */
export function mapPoints(state: unknown, app: string | null | undefined, options: Options): (MapPoint | null)[] {
  const [builtinCollection = "", builtinLabel = ""] = BUILTIN_FIELDS.get(app ?? "") ?? [];
  const collectionPath = field(options, "pointsPath", builtinCollection);
  const longitudePath = field(options, "longitudePath", "longitude");
  const latitudePath = field(options, "latitudePath", "latitude");
  const labelPath = field(options, "labelPath", collectionPath === builtinCollection ? builtinLabel : "");
  const collection = collectionPath ? valueAt(state, collectionPath) : state;
  const items: readonly unknown[] = Array.isArray(collection) ? collection.slice(0, MAX_POINTS) : [collection];
  if (collection == null) return [];
  return items.map((item) => {
    const lon = valueAt(item, longitudePath);
    const lat = valueAt(item, latitudePath);
    if (!coordinate(lon, 180) || !coordinate(lat, 90)) return null;
    const label = labelPath ? valueAt(item, labelPath) : null;
    return {
      coordinates: [lon, lat],
      label: typeof label === "string" ? label.trim().slice(0, MAX_LABEL) || null : null,
    };
  });
}

function wrapLongitude(lon: number): number {
  return ((lon + 180) % 360 + 360) % 360 - 180;
}

/** Removing the largest gap finds the shortest longitude interval containing all points. */
function longitudeBounds(coords: readonly Coordinates[]): { center: number; span: number } {
  const ordered = coords.map(([lon]) => wrapLongitude(lon)).sort((a, b) => a - b);
  const first = ordered[0] ?? 0;
  const last = ordered.at(-1) ?? first;
  let largestGap = first + 360 - last;
  let start = first;
  let previous = first;
  for (const next of ordered.slice(1)) {
    if (next - previous > largestGap) {
      largestGap = next - previous;
      start = next;
    }
    previous = next;
  }
  const span = 360 - largestGap;
  return { center: wrapLongitude(start + span / 2), span };
}

/** Equirectangular view, with regional longitude scaled at the center latitude. */
export function mapView(coords: readonly Coordinates[], width: number, height: number, world = false): MapView {
  const worldWidth = Math.min(width, height * 2);
  const wholeWorld = { left: -180, top: 90, spanLon: 360, spanLat: 180, width: worldWidth, height: worldWidth / 2 };
  if (world || coords.length === 0 || width <= 0 || height <= 0) return wholeWorld;
  let north = -90;
  let south = 90;
  for (const [, lat] of coords) {
    north = Math.max(north, lat);
    south = Math.min(south, lat);
  }
  const centerLat = (north + south) / 2;
  const lon = longitudeBounds(coords);
  const longitudeRatio = (width / height) / Math.max(0.35, Math.cos(centerLat * Math.PI / 180));
  const spanLat = Math.max(3.2, (north - south) * 1.35, lon.span * 1.35 / longitudeRatio);
  const spanLon = spanLat * longitudeRatio;
  if (spanLat >= 180 || spanLon >= 360) return wholeWorld;
  const top = Math.min(90, Math.max(-90 + spanLat, centerLat + spanLat / 2));
  return { left: lon.center - spanLon / 2, top, spanLon, spanLat, width, height };
}

export function toMapPixel([lon, lat]: Coordinates, view: MapView): Coordinates {
  const center = view.left + view.spanLon / 2;
  const x = (wrapLongitude(lon - center) + view.spanLon / 2) / view.spanLon;
  return [x * view.width, (view.top - lat) / view.spanLat * view.height];
}

/** Cut at the world edges so each segment can be drawn in wrapped regional views, too. */
export function trackPath(points: readonly (Coordinates | null)[]): string {
  let path = "";
  let previous: Coordinates | null = null;
  for (const point of points) {
    if (point === null) {
      previous = null;
      continue;
    }
    const [lon, lat] = point;
    const x = wrapLongitude(lon);
    if (previous === null) {
      path += `M${x} ${-lat}`;
    } else {
      const [oldLon, oldLat] = previous;
      const delta = x - oldLon;
      if (Math.abs(delta) > 180) {
        const edge = delta > 0 ? -180 : 180;
        const dx = x + edge * 2 - oldLon;
        const crossing = -(oldLat + (lat - oldLat) * ((edge - oldLon) / dx));
        path += `L${edge} ${crossing}M${-edge} ${crossing}`;
      }
      path += `L${x} ${-lat}`;
    }
    previous = [x, lat];
  }
  return path;
}

export type Lines = readonly (readonly Coordinates[])[];

export function layerPath(lines: Lines, closed = false): string {
  const end = closed ? "Z" : "";
  return lines.map((line) => `M${line.map(([lon, lat]) => `${lon} ${-lat}`).join("L")}${end}`).join("");
}

/** Cached payloads from older servers have no water layers. */
export function waterPaths(data: { readonly lakes?: Lines; readonly islands?: Lines }) {
  return { lakes: layerPath(data.lakes ?? [], true), islands: layerPath(data.islands ?? [], true) };
}
