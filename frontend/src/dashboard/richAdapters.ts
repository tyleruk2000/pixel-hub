/** Adapters for the app state documents streamed to native dashboard widgets. */
import { isObj } from "./adapters";

type Obj = Readonly<Record<string, unknown>>;
export type ReadoutTone = "good" | "warn" | "bad" | "neutral";

const KM_PER_NM = 1.852;
const TABLE_SCAN_LIMIT = 64;
const TABLE_ROW_LIMIT = 12;
const PLOT_POINT_LIMIT = 96;
const ISO_INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/i;
const LOCAL_CLOCK = /^([01]\d|2[0-3]):([0-5]\d)$/;

function obj(value: unknown): Obj | undefined {
  return isObj(value) ? value : undefined;
}

function text(value: unknown, limit = 160): string | null {
  return typeof value === "string" ? value.slice(0, limit).trim() || null : null;
}

function finite(value: unknown, min = -Infinity, max = Infinity): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= min && value <= max ? value : null;
}

function integer(value: unknown, min = 0, max = Number.MAX_SAFE_INTEGER): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max ? value : null;
}

function instant(value: unknown): number | null {
  if (typeof value !== "string" || value.length > 35 || !ISO_INSTANT.test(value)) return null;
  return finite(Date.parse(value));
}

function select(value: unknown, index: number): Obj | undefined {
  return Array.isArray(value) && Number.isInteger(index) && index >= 0 ? obj(value[index]) : undefined;
}

function records(value: unknown, scanLimit = TABLE_SCAN_LIMIT): Obj[] {
  return Array.isArray(value) ? value.slice(0, scanLimit).filter(isObj) : [];
}

function tableRows<T>(value: unknown, project: (row: Obj) => T): T[] {
  return records(value).slice(0, TABLE_ROW_LIMIT).map(project);
}

/** Compass bearing from north and a fraction of the plot radius. */
export function polarPoint(bearing: number, fraction: number): readonly [number, number] {
  const angle = bearing * Math.PI / 180;
  const radius = 42 * fraction;
  return [
    Math.round((50 + radius * Math.sin(angle)) * 100) / 100,
    Math.round((50 - radius * Math.cos(angle)) * 100) / 100,
  ];
}

export function aircraftView(state: unknown) {
  if (!isObj(state)) return null;
  const range = text(state.radius, 20);
  const match = range?.match(/^(\d+(?:\.\d+)?)\s*(KM|NM)$/i);
  const value = match ? finite(Number(match[1]), 0.01, 1000) : null;
  return {
    range,
    rangeKm: value === null ? null : value * (match?.[2]?.toUpperCase() === "NM" ? KM_PER_NM : 1),
    units: state.units === "metric" ? "metric" as const : "aviation" as const,
    problem: text(state.problem),
    observed: instant(state.fetched_at) !== null,
    aircraft: records(state.aircraft).slice(0, 32).map((row) => {
      const route = obj(row.route);
      const accent = text(row.accent, 9);
      return {
        label: text(row.callsign) ?? text(row.registration) ?? text(row.hex),
        airline: text(row.airline),
        silhouette: text(row.silhouette),
        type: text(row.type_name) ?? text(row.type),
        accent: accent && /^#[0-9a-f]{6}$/i.test(accent) ? accent : null,
        altitudeFt: finite(row.altitude_ft),
        speedKt: finite(row.ground_speed_kt, 0, 2000),
        distanceKm: finite(row.distance_km, 0, 20_100),
        bearing: finite(row.bearing_deg, 0, 360),
        track: finite(row.track_deg, 0, 360),
        onGround: row.on_ground === true,
        status: text(row.status),
        emergency: text(row.emergency),
        route: route ? {
          from: text(route.from),
          to: text(route.to),
          progress: finite(route.progress, 0, 1),
        } : null,
      };
    }),
  };
}

export type AirportSource = "auto" | "scheduled" | "live";
type FlightDirection = "arrivals" | "departures";

function airportStatus(value: string | null): ReadoutTone {
  const status = value?.toLowerCase();
  if (status === "canceled" || status === "cancelled" || status === "diverted") return "bad";
  if (status === "delayed") return "warn";
  if (status === "arrived" || status === "departed" || status === "landed") return "good";
  return "neutral";
}

export function airportView(state: unknown, source: AirportSource) {
  if (!isObj(state)) return null;
  const field = obj(state.airport);
  const scheduled = obj(state.scheduled);
  const live = obj(state.live);
  const kind = scheduled && source !== "live" ? "scheduled" : live && source !== "scheduled" ? "live" : null;
  const selected = kind === "scheduled" ? scheduled : kind === "live" ? live : undefined;
  function flights(direction: FlightDirection) {
    return tableRows(selected?.[direction], (row) => {
      const status = text(kind === "scheduled" ? row.status : row.phase);
      return {
        label: text(row.number) ?? text(row.callsign) ?? text(row.registration) ?? text(row.hex),
        place: text(kind === "scheduled" ? row.airport : direction === "arrivals" ? row.from : row.to),
        status,
        tone: airportStatus(status),
        scheduled: instant(row.scheduled) !== null ? text(row.scheduled) : null,
        revised: instant(row.revised) !== null ? text(row.revised) : null,
        etaMinutes: finite(row.eta_min_est, 0, 1440),
      };
    });
  }
  return {
    code: text(field?.iata) ?? text(field?.icao),
    name: text(field?.name),
    problem: text(state.problem),
    kind,
    arrivals: flights("arrivals"),
    departures: flights("departures"),
  };
}

export function railView(state: unknown, stationIndex: number) {
  if (!isObj(state)) return null;
  const station = select(state.stations, stationIndex);
  return {
    station: text(station?.name) ?? text(station?.crs),
    hasStation: Boolean(station),
    arrivals: station?.board === "arrivals",
    walkMinutes: integer(state.walk_minutes),
    problem: text(state.problem),
    message: Array.isArray(station?.messages) ? text(station.messages[0]) : null,
    services: tableRows(station?.services, (row) => {
      const expected = text(row.expected_display);
      const cancelled = row.cancelled === true || expected?.toUpperCase() === "CANCELLED";
      const tone: ReadoutTone = cancelled ? "bad" : expected === "ON TIME" ? "good"
        : expected && (LOCAL_CLOCK.test(expected.replace(/\*$/, "")) || expected === "DELAYED") ? "warn" : "neutral";
      return {
        scheduled: text(row.scheduled),
        place: text(row.place),
        via: text(row.via),
        platform: row.kind === "bus" ? "BUS" : text(row.platform),
        status: cancelled ? "CANCELLED" : expected,
        tone,
      };
    }),
  };
}

// TfL severity values are codes, ordered by the same service priority as the provider.
const TFL_SEVERITIES = new Map([1, 2, 16, 3, 4, 5, 11, 6, 7, 15, 9, 8, 14, 12, 13, 17, 0, 19, 20, 18, 10]
  .map((severity, priority) => [severity, priority]));

export function tflView(state: unknown, stopIndex: number, now: number) {
  if (!isObj(state)) return null;
  const stop = select(state.stops, stopIndex);
  const arriving = records(stop?.arrivals).flatMap((row) => {
    const expected = instant(row.expected);
    // The source keeps vehicles briefly after their expected time.
    if (expected !== null && expected <= now - 30_000) return [];
    return [{
      line: text(row.line),
      destination: text(row.destination),
      platform: text(row.platform),
      expected,
      minutes: expected !== null && Number.isFinite(now) ? Math.max(0, Math.floor((expected - now) / 60_000)) : null,
    }];
  });
  return {
    stop: text(stop?.name) ?? text(stop?.id),
    hasStop: Boolean(stop),
    stopConfigured: Array.isArray(state.stops) && state.stops.length > 0,
    attribution: text(state.attribution),
    arrivals: arriving.slice(0, TABLE_ROW_LIMIT),
    lines: tableRows(obj(state.status)?.lines, (row) => {
      const statuses = records(row.statuses, 24);
      const rank = (s: Obj) => TFL_SEVERITIES.get(integer(s.severity) ?? -1) ?? 15;
      const worst = statuses.reduce<Obj | undefined>((best, item) => !best || rank(item) < rank(best) ? item : best, undefined);
      const status = text(worst?.description);
      const tone: ReadoutTone = row.good === true ? "good" : status && worst?.severity !== 20 ? "warn" : "neutral";
      return { name: text(row.name), status, tone };
    }),
  };
}

export function countdownParts(start: number | null, now: number): readonly [number, number, number, number] | null {
  if (start === null || !Number.isFinite(start) || !Number.isFinite(now) || start <= now) return null;
  const seconds = Math.ceil((start - now) / 1000);
  if (!Number.isFinite(seconds)) return null;
  return [Math.floor(seconds / 86_400), Math.floor(seconds / 3600) % 24, Math.floor(seconds / 60) % 60, seconds % 60];
}

function standings(value: unknown, constructor: boolean) {
  return tableRows(value, (row) => ({
    position: integer(row.position, 1),
    label: text(constructor ? row.team : row.code),
    team: text(row.team),
    points: finite(row.points, 0, 10_000),
    wins: integer(row.wins),
  }));
}

function f1Gap(value: unknown, position: number | null): string | null {
  const gap = finite(value, -1000, 86_400);
  if (gap === null || (gap < 0 && !Number.isInteger(gap))) return null;
  if (position === 1 && gap === 0) return "Leader";
  if (gap < 0) return `+${Math.abs(gap)} ${gap === -1 ? "lap" : "laps"}`;
  return `+${gap.toFixed(3)} s`;
}

function raceTone(status: unknown): ReadoutTone {
  switch (status) {
    case "green": return "good";
    case "yellow":
    case "vsc":
    case "sc": return "warn";
    case "red": return "bad";
    default: return "neutral";
  }
}

export function f1View(state: unknown) {
  if (!isObj(state)) return null;
  const season = obj(state.season);
  const next = obj(season?.next_session);
  const session = obj(state.session);
  return {
    year: integer(season?.year),
    round: integer(season?.standings_round),
    next: next ? {
      race: text(next.race),
      name: text(next.session),
      start: instant(next.start),
      underWay: next.under_way === true,
    } : null,
    session: session ? {
      race: text(session.name),
      name: text(session.session),
      live: typeof session.live === "boolean" ? session.live : null,
      lap: integer(session.lap),
      totalLaps: integer(session.total_laps, 1),
      status: text(session.track_status_text),
      tone: raceTone(session.track_status),
      cars: tableRows(session.classification, (row) => {
        const position = integer(row.position, 1);
        return {
          position,
          label: text(row.code),
          team: text(row.team),
          gap: f1Gap(row.gap_to_leader, position),
          compound: text(row.compound),
          inPit: row.in_pit === true,
        };
      }),
    } : null,
    drivers: standings(season?.drivers, false),
    constructors: standings(season?.constructors, true),
  };
}

export function satelliteView(state: unknown, now: number) {
  if (!isObj(state)) return null;
  const satellites = new Map(records(state.satellites).flatMap((sat) => {
    const id = integer(sat.norad_id, 1);
    return id === null ? [] : [[id, sat] as const];
  }));
  const passes = records(state.passes).flatMap((row) => {
    const rise = instant(row.rise);
    const set = instant(row.set);
    if (set !== null && set <= now) return [];
    const id = integer(row.norad_id, 1);
    const satellite = id === null ? undefined : satellites.get(id);
    return [{
      label: text(row.satellite) ?? text(satellite?.short) ?? text(satellite?.name),
      rise,
      set,
      peak: instant(row.peak),
      elevation: finite(row.max_elevation, 0, 90),
      visible: typeof row.visible === "boolean" ? row.visible : null,
      underWay: rise !== null && set !== null && rise <= now && set > now,
      downlinkMhz: finite(satellite?.downlink_mhz, 0),
      track: records(row.track, PLOT_POINT_LIMIT).flatMap((point) => {
        const angle = finite(point.azimuth, 0, 360);
        const elevation = finite(point.elevation, 0, 90);
        return angle !== null && elevation !== null ? [polarPoint(angle, 1 - elevation / 90)] : [];
      }),
    }];
  });
  return {
    locationSet: state.location_set === true,
    hasElements: instant(state.fetched_at) !== null,
    visibleOnly: state.visible_only === true,
    passes: passes.slice(0, TABLE_ROW_LIMIT),
  };
}

export function hfView(state: unknown) {
  if (!isObj(state)) return null;
  const weather = obj(state.space_weather);
  return {
    callsign: text(state.callsign),
    sfi: finite(weather?.sfi, 0),
    kp: finite(weather?.kp, 0, 9),
    geomagnetic: text(weather?.geomagnetic),
    estimated: state.bands_are_estimates === true,
    bands: tableRows(state.bands, (row) => ({ band: text(row.band), day: text(row.day), night: text(row.night) })),
  };
}

export function aprsView(state: unknown) {
  if (!isObj(state)) return null;
  return {
    callsign: text(state.callsign),
    problem: text(state.problem),
    received: instant(state.fetched_at) !== null,
    packetCount: integer(state.packets),
    stations: tableRows(state.stations, (row) => ({
      label: text(row.callsign),
      kind: text(row.class),
      packets: integer(row.packets),
      distanceKm: finite(row.distance_km, 0, 20_100),
      via: text(row.via),
    })),
  };
}

export function meshtasticView(state: unknown) {
  if (!isObj(state)) return null;
  return {
    online: integer(state.online),
    problem: text(state.problem),
    received: instant(state.fetched_at) !== null,
    nodes: tableRows(state.nodes, (row) => {
      const battery = integer(row.battery, 0, 255);
      return {
        label: text(row.short_name) ?? text(row.long_name) ?? text(row.id),
        description: text(row.long_name),
        snr: finite(row.snr, -200, 200),
        battery: battery === null ? null : battery > 100 ? "PWR" : `${battery}%`,
        hops: integer(row.hops),
        distanceKm: finite(row.distance_km, 0, 20_100),
      };
    }),
  };
}

export function iracingView(state: unknown, units: "metric" | "imperial") {
  if (!isObj(state)) return null;
  const running = typeof state.running === "boolean" ? state.running : null;
  const telemetry = running ? obj(state.telemetry) : undefined;
  const speedMps = finite(telemetry?.speed_mps, 0, 200);
  const fuel = obj(state.fuel);
  return {
    track: text(state.track),
    running,
    flag: text(state.flag),
    speedUnit: units === "imperial" ? "mph" : "km/h",
    fuelEstimate: fuel?.estimate === true,
    telemetry: telemetry ? {
      speed: speedMps === null ? null : speedMps * (units === "imperial" ? 3600 / 1609.344 : 3.6),
      gear: integer(telemetry.gear, -1, 12),
      rpm: finite(telemetry.rpm, 0, 30_000),
      lap: integer(telemetry.lap),
      fuelL: finite(telemetry.fuel_l, 0, 1000),
      fuelLaps: finite(fuel?.laps_left, 0, 100_000),
      fuelToFinishL: finite(fuel?.to_finish_l, 0, 1000),
      throttle: finite(telemetry.throttle, 0, 1),
      brake: finite(telemetry.brake, 0, 1),
      position: integer(telemetry.position, 1),
      classPosition: integer(telemetry.class_position, 1),
      delta: finite(telemetry.delta_best_s, -86_400, 86_400),
      pit: telemetry.on_pit_road === true,
      best: finite(telemetry.lap_best_s, 0, 86_400),
    } : null,
  };
}
