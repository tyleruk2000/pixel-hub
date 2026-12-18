import { useEffect, useId, useMemo, useState } from "react";
import { mapPoints, mapView, toMapPixel, trackPath, layerPath, waterPaths, type Lines, type MapPoint, type MapView } from "../mapGeometry";
import { option, type WidgetProps } from "./context";
import { useSize } from "./useSize";
import "./map.css";

type Scale = "110m" | "50m";
type Place = readonly [name: string, longitude: number, latitude: number, rank: number];

interface BasemapPayload {
  readonly scale: Scale;
  readonly land: Lines;
  readonly lakes?: Lines;
  readonly islands?: Lines;
  readonly coast: Lines;
  readonly borders: Lines;
  readonly places: readonly Place[];
}

interface BasemapDrawing {
  readonly land: string;
  readonly lakes: string;
  readonly islands: string;
  readonly coast: string;
  readonly borders: string;
  readonly places: readonly Place[];
}

// All tiles on this page share the one fetch and path conversion for each scale.
const basemaps = new Map<Scale, Promise<BasemapDrawing>>();

function loadBasemap(scale: Scale): Promise<BasemapDrawing> {
  const found = basemaps.get(scale);
  if (found) return found;
  const loading = fetch(`/api/dashboards/basemap/${scale}`, { credentials: "omit" })
    .then(async (response) => {
      if (!response.ok) throw new Error(`Basemap returned ${response.status}`);
      const data = await response.json() as BasemapPayload;
      if (data.scale !== scale) throw new Error("Unexpected basemap scale");
      return {
        land: layerPath(data.land, true),
        ...waterPaths(data),
        coast: layerPath(data.coast),
        borders: layerPath(data.borders),
        places: data.places,
      };
    })
    .catch((error: unknown) => {
      basemaps.delete(scale);
      throw error;
    });
  basemaps.set(scale, loading);
  return loading;
}

function graticule(view: MapView): string {
  const { left, top, spanLon, spanLat } = view;
  const right = left + spanLon;
  const bottom = top - spanLat;
  const steps = [1, 2, 5, 10, 15, 30, 45, 60, 90];
  const lonStep = steps.find((n) => n >= spanLon / 8) ?? 90;
  const latStep = steps.find((n) => n >= spanLat / 6) ?? 90;
  let path = "";
  for (let lon = Math.ceil(left / lonStep) * lonStep; lon < right; lon += lonStep) {
    path += `M${lon} ${-top}V${-bottom}`;
  }
  for (let lat = Math.ceil(bottom / latStep) * latStep; lat < top; lat += latStep) {
    path += `M${left} ${-lat}H${right}`;
  }
  return path;
}

interface LabelBox {
  readonly left: number;
  readonly right: number;
  readonly top: number;
  readonly bottom: number;
}

interface PlacedLabel {
  readonly x: number;
  readonly anchor: "start" | "end";
  readonly text: string;
}

function placeLabel(text: string, x: number, y: number, view: MapView, occupied: LabelBox[]): PlacedLabel | null {
  const width = text.length * 7 + 6;
  const top = y - 8;
  const bottom = y + 8;
  if (top < 0 || bottom > view.height) return null;
  for (const anchor of ["start", "end"] as const) {
    const labelX = x + (anchor === "start" ? 8 : -8);
    const left = anchor === "start" ? labelX : labelX - width;
    const right = left + width;
    if (left < 2 || right > view.width - 2) continue;
    if (occupied.some((box) => left < box.right && right > box.left && top < box.bottom && bottom > box.top)) continue;
    occupied.push({ left, right, top, bottom });
    return { x: labelX, anchor, text };
  }
  return null;
}

function MapLabels({ points, places, view }: {
  readonly points: readonly MapPoint[];
  readonly places: readonly Place[];
  readonly view: MapView;
}) {
  const markers = points.map(({ coordinates, label }) => {
    const [x, y] = toMapPixel(coordinates, view);
    return { coordinates, label, x, y };
  });
  const claimed = markers.map(({ x, y }) => ({ left: x - 5, right: x + 5, top: y - 5, bottom: y + 5 }));
  const markerLabels = markers.slice(0, 16).map(({ x, y, label }) => (
    label ? placeLabel(label.length > 18 ? `${label.slice(0, 17)}…` : label, x, y, view, claimed) : null
  ));
  const cityLabels = [];
  if (view.spanLon < 70) {
    for (const [name, lon, lat, rank] of places) {
      if (rank > 4 && view.spanLon > 16) continue;
      const [x, y] = toMapPixel([lon, lat], view);
      if (x < 5 || x > view.width - 5) continue;
      if (claimed.some((box) => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom)) continue;
      const placed = placeLabel(name, x, y, view, claimed);
      if (placed) {
        cityLabels.push({ placed, x, y });
        if (cityLabels.length === 7) break;
      }
    }
  }
  const count = points.length;
  return (
    <svg className="w-map-overlay" viewBox={`0 0 ${view.width} ${view.height}`} role="group"
      aria-label={`Map with ${count} ${count === 1 ? "position" : "positions"}`}>
      <g aria-hidden="true" className="w-map-places">
        {cityLabels.map(({ x, y, placed }) => (
          <g key={`${placed.text}-${x}-${y}`}>
            <circle cx={x} cy={y} r="1.6" />
            <text x={placed.x} y={y} textAnchor={placed.anchor}>{placed.text}</text>
          </g>
        ))}
      </g>
      {markers.map(({ coordinates: [lon, lat], label, x, y }, index) => {
        const description = `${label ?? `Position ${index + 1}`}, latitude ${lat.toFixed(3)}, longitude ${lon.toFixed(3)}`;
        const placed = markerLabels[index];
        return (
          <g key={index} className="w-map-marker" role="img" aria-label={description}>
            <title>{description}</title>
            <circle cx={x} cy={y} r="4" />
            {placed && <text x={placed.x} y={y} textAnchor={placed.anchor} aria-hidden="true">{placed.text}</text>}
          </g>
        );
      })}
    </svg>
  );
}

function MapDrawing({ scale, points, track, view, notice }: {
  readonly scale: Scale;
  readonly points: readonly MapPoint[];
  readonly track: string;
  readonly view: MapView;
  readonly notice: string | null;
}) {
  const [data, setData] = useState<BasemapDrawing | "missing" | null>(null);
  const mapId = useId();
  useEffect(() => {
    let current = true;
    void loadBasemap(scale).then(
      (map) => { if (current) setData(map); },
      () => { if (current) setData("missing"); },
    );
    return () => { current = false; };
  }, [scale]);

  const basemap = data && data !== "missing" ? data : null;
  const copies = [0];
  if (view.left < -180) copies.push(-360);
  if (view.left + view.spanLon > 180) copies.push(360);
  const message = notice ?? (data === "missing" ? "Basemap unavailable" : null);
  return (
    <>
      <div className="w-map-atlas" style={{ width: view.width, height: view.height }}>
        <svg aria-hidden="true" viewBox={`${view.left} ${-view.top} ${view.spanLon} ${view.spanLat}`} preserveAspectRatio="none">
          <defs>
            <g id={`${mapId}-base`}>
              {basemap && <>
                <path className="w-map-land" d={basemap.land} />
                <path className="w-map-water w-map-shore" d={basemap.lakes} />
                <path className="w-map-land w-map-shore" d={basemap.islands} />
                <path className="w-map-coast" d={basemap.coast} />
                <path className="w-map-borders" d={basemap.borders} />
              </>}
            </g>
            <path id={`${mapId}-track`} className="w-map-track" d={track} />
          </defs>
          {basemap && copies.map((dx) => <use key={dx} href={`#${mapId}-base`} x={dx} />)}
          <path className="w-map-grid" d={graticule(view)} />
          {track && copies.map((dx) => <use key={dx} href={`#${mapId}-track`} x={dx} />)}
        </svg>
        <MapLabels points={points} places={basemap?.places ?? []} view={view} />
      </div>
      {message && <p className="w-map-notice">{message}</p>}
    </>
  );
}

export function MapWidget({ state, widget }: WidgetProps) {
  const [viewport, size] = useSize();
  const { app, options } = widget;
  const world = option(options, "view", "fit") === "world";
  const connect = option(options, "connect", false);
  const samples = useMemo(() => mapPoints(state, app, options), [state, app, options]);
  const points = useMemo(() => samples.filter((sample) => sample !== null), [samples]);
  const coordinates = useMemo(() => points.map((point) => point.coordinates), [points]);
  const track = useMemo(() => connect ? trackPath(samples.map((point) => point?.coordinates ?? null)) : "", [connect, samples]);
  const view = mapView(coordinates, size.width, size.height, world);
  const scale = view.spanLon < 70 ? "50m" : "110m";
  const count = points.length;
  const notice = !app ? "Choose an app" : count === 0 ? "No position data" : null;
  return (
    <div className="w-map">
      <div ref={viewport} className="w-map-viewport">
        {view.width > 0 && <MapDrawing key={scale} scale={scale} view={view} points={points} track={track} notice={notice} />}
      </div>
      <div className="w-map-footer">
        <span>{count > 0 ? `${count} ${count === 1 ? "position" : "positions"}` : "--"}</span>
        <span>Natural Earth</span>
      </div>
    </div>
  );
}
