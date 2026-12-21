/**
 * Turn app `state()` documents into what widgets draw. Every adapter accepts unknown
 * input (an app may be older or newer than this UI) and returns null rather than throw.
 */

type Obj = Readonly<Record<string, unknown>>;

export function isObj(value: unknown): value is Obj {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
function str(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}
function arr(value: unknown): readonly unknown[] {
  return Array.isArray(value) ? value : [];
}

/** `current.temperature`, `pages.0.tiles.1.value`: a value inside a state, else undefined. */
export function valueAt(state: unknown, path: string): unknown {
  let current: unknown = state;
  for (const part of path.split(".").filter(Boolean)) {
    if (Array.isArray(current) && /^\d+$/.test(part)) current = current[Number(part)];
    else if (isObj(current) && Object.hasOwn(current, part)) current = current[part];
    else return undefined;
  }
  return current;
}

/** Leaf paths with numbers or short strings, for the editor's value picker. */
export function scalarPaths(state: unknown, prefix = "", depth = 0, out: string[] = []): string[] {
  if (out.length >= 200 || depth > 5) return out;
  if (Array.isArray(state)) {
    state.slice(0, 3).forEach((item, i) => scalarPaths(item, `${prefix}${i}.`, depth + 1, out));
  } else if (isObj(state)) {
    for (const [key, value] of Object.entries(state)) scalarPaths(value, `${prefix}${key}.`, depth + 1, out);
  } else if (typeof state === "number" || (typeof state === "string" && state.length <= 40) || typeof state === "boolean") {
    out.push(prefix.slice(0, -1));
  }
  return out;
}

// -- weather ----------------------------------------------------------------------------

export type Sky = "clear" | "partly" | "cloud" | "fog" | "drizzle" | "rain" | "snow" | "storm";

/** WMO weather interpretation codes (Open-Meteo) to a drawable sky. */
export function skyFor(code: number | null): Sky {
  if (code === null) return "cloud";
  if (code <= 1) return "clear";
  if (code === 2) return "partly";
  if (code === 3) return "cloud";
  if (code === 45 || code === 48) return "fog";
  if (code >= 51 && code <= 57) return "drizzle";
  if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) return "rain";
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return "snow";
  if (code >= 95) return "storm";
  return "cloud";
}

export interface WeatherNow {
  readonly temperature: number | null;
  readonly feelsLike: number | null;
  readonly condition: string | null;
  readonly sky: Sky;
  readonly day: boolean;
  readonly humidity: number | null;
  readonly wind: string | null;
  readonly windFrom: string | null;
  readonly gust: string | null;
  readonly pressure: string | null;
}

export interface WeatherHour {
  readonly time: string;
  readonly temperature: number | null;
  readonly sky: Sky;
  readonly rain: number | null;
}

export interface WeatherDay {
  readonly date: string;
  readonly high: number | null;
  readonly low: number | null;
  readonly sky: Sky;
  readonly rain: number | null;
}

export interface WeatherView {
  readonly location: string | null;
  readonly unit: "°C" | "°F";
  readonly now: WeatherNow | null;
  readonly hourly: readonly WeatherHour[];
  readonly daily: readonly WeatherDay[];
  readonly attribution: string | null;
}

/** Sentence case for the matrix-style upper-case strings apps send. */
export function sentence(text: string | null): string | null {
  if (!text) return text;
  const lower = text.toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

/** Title case for names apps send in upper case (`NEW YORK` → `New York`). */
export function titleCase(text: string | null): string | null {
  if (!text) return text;
  return text.toLowerCase().replace(/(^|[\s-])(\p{L})/gu, (_, gap: string, letter: string) => gap + letter.toUpperCase());
}

/** Lower-case unit suffixes (`28 KMH` → `28 km/h`). */
export function unitText(text: string | null): string | null {
  if (!text) return text;
  return text.replace(/KMH\b/, "km/h").replace(/MPH\b/, "mph").replace(/HPA\b/, "hPa").replace(/INHG\b/, "inHg").replace(/KN\b/, "kn");
}

export function weatherView(state: unknown): WeatherView | null {
  if (!isObj(state)) return null;
  const current = state.current;
  const now: WeatherNow | null = isObj(current)
    ? {
        temperature: num(current.temperature),
        feelsLike: num(current.feels_like),
        condition: sentence(str(current.condition)),
        sky: skyFor(num(current.weather_code)),
        day: current.is_day !== false,
        humidity: num(current.humidity_pct),
        wind: unitText(str(current.wind)),
        windFrom: str(current.wind_from),
        gust: unitText(str(current.gust)),
        pressure: unitText(str(current.pressure)),
      }
    : null;
  const hourly = arr(state.hourly)
    .filter(isObj)
    .map((h) => ({ time: str(h.time) ?? "", temperature: num(h.temperature), sky: skyFor(num(h.weather_code)), rain: num(h.precipitation_pct) }))
    .filter((h) => h.time !== "");
  const daily = arr(state.daily)
    .filter(isObj)
    .map((d) => ({ date: str(d.date) ?? "", high: num(d.high), low: num(d.low), sky: skyFor(num(d.weather_code)), rain: num(d.precipitation_pct) }))
    .filter((d) => d.date !== "");
  return {
    location: sentence(str(state.location)),
    unit: state.units === "imperial" ? "°F" : "°C",
    now,
    hourly,
    daily,
    attribution: str(state.attribution),
  };
}

// -- clocks -----------------------------------------------------------------------------

export interface ClockParts {
  readonly hours: number;
  readonly minutes: number;
  readonly seconds: number;
  readonly weekday: string;
  readonly date: string;
}

const partsCache = new Map<string, Intl.DateTimeFormat>();

function formatter(zone: string | null): Intl.DateTimeFormat {
  const key = zone ?? "";
  let cached = partsCache.get(key);
  if (!cached) {
    let options: Intl.DateTimeFormatOptions = {
      hourCycle: "h23",
      hour: "numeric",
      minute: "numeric",
      second: "numeric",
      weekday: "long",
      day: "numeric",
      month: "long",
    };
    if (zone) options = { ...options, timeZone: zone };
    try {
      cached = new Intl.DateTimeFormat("en-GB", options);
    } catch {
      cached = new Intl.DateTimeFormat("en-GB", { ...options, timeZone: undefined });
    }
    partsCache.set(key, cached);
  }
  return cached;
}

/** Wall-clock parts of `ms` in `zone` (null: this device's zone). */
export function clockParts(ms: number, zone: string | null): ClockParts {
  const parts = formatter(zone).formatToParts(new Date(ms));
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((p) => p.type === type)?.value ?? "";
  return {
    hours: Number(get("hour")) % 24,
    minutes: Number(get("minute")),
    seconds: Number(get("second")),
    weekday: get("weekday"),
    date: `${get("day")} ${get("month")}`,
  };
}

export function hourText(hours: number, format: 12 | 24): { text: string; meridiem: string | null } {
  if (format === 24) return { text: String(hours).padStart(2, "0"), meridiem: null };
  const h = hours % 12 === 0 ? 12 : hours % 12;
  return { text: String(h), meridiem: hours < 12 ? "am" : "pm" };
}

/** The UTC offset of `zone` at `ms`, in minutes. */
export function zoneOffsetMinutes(ms: number, zone: string): number {
  const p = clockParts(ms, zone);
  const utc = clockParts(ms, "UTC");
  const diff = (p.hours - utc.hours) * 60 + p.minutes - utc.minutes;
  // Local dates can be a day ahead or behind UTC. Time alone is ambiguous
  // at the date line (e.g. Sydney at UTC+11 vs an apparent UTC-13).
  if (p.weekday === utc.weekday) return diff;
  return diff < 0 ? diff + 1440 : diff - 1440;
}

export interface WorldCity {
  readonly label: string;
  readonly zone: string;
  readonly home: boolean;
}

/** Cities from the World clocks app's state, or the widget's own zones. */
export function worldCities(state: unknown, zones: readonly string[], homeZone: string | null): WorldCity[] {
  if (zones.length > 0) {
    return zones.map((zone) => {
      if (zone === "local") return { label: homeZone ? cityName(homeZone) : "Local", zone: homeZone ?? "UTC", home: true };
      return { label: zone === "UTC" ? "UTC" : cityName(zone), zone, home: false };
    });
  }
  if (!isObj(state)) return [];
  return arr(state.cities)
    .filter(isObj)
    .map((c) => ({ label: titleCase(str(c.label)) ?? "", zone: str(c.zone) ?? "UTC", home: c.home === true }))
    .filter((c) => c.label !== "");
}

export function cityName(zone: string): string {
  const last = zone.split("/").pop() ?? zone;
  return last.replaceAll("_", " ");
}

/** Words lit by an English word clock at this time (five-minute steps). */
export function clockWords(hours: number, minutes: number): string[] {
  const names = ["twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven"];
  const rounded = Math.round((hours * 60 + minutes) / 5) * 5;
  const hour = Math.floor(rounded / 60) % 24;
  const step = (rounded % 60) / 5;
  const lead: Readonly<Record<number, readonly string[]>> = {
    1: ["five", "past"],
    2: ["ten", "past"],
    3: ["quarter", "past"],
    4: ["twenty", "past"],
    5: ["twenty", "five", "past"],
    6: ["half", "past"],
    7: ["twenty", "five", "to"],
    8: ["twenty", "to"],
    9: ["quarter", "to"],
    10: ["ten", "to"],
    11: ["five", "to"],
  };
  const name = names[(hour + (step > 6 ? 1 : 0)) % 12] ?? "twelve";
  return ["it", "is", ...(lead[step] ?? []), `h-${name}`, ...(step === 0 ? ["oclock"] : [])];
}

// -- sun and moon -----------------------------------------------------------------------

export interface SunMoonView {
  readonly sunrise: string | null;
  readonly sunset: string | null;
  readonly dayLengthS: number | null;
  readonly elevation: number | null;
  readonly polar: string | null;
  readonly phase: string | null;
  readonly illumination: number | null;
  readonly ageDays: number | null;
  readonly nextFull: string | null;
  readonly nextNew: string | null;
}

export function sunMoonView(state: unknown): SunMoonView | null {
  if (!isObj(state)) return null;
  const sun = isObj(state.sun) ? state.sun : {};
  const moon = isObj(state.moon) ? state.moon : {};
  return {
    sunrise: str(sun.sunrise),
    sunset: str(sun.sunset),
    dayLengthS: num(sun.day_length_s),
    elevation: num(sun.elevation),
    polar: str(sun.polar),
    phase: sentence(str(moon.phase)),
    illumination: num(moon.illumination),
    ageDays: num(moon.age_days),
    nextFull: str(moon.next_full),
    nextNew: str(moon.next_new),
  };
}

// -- tiles ------------------------------------------------------------------------------

export type Level = "none" | "good" | "caution" | "alert";

export interface TileView {
  readonly label: string;
  readonly kind: string;
  readonly text: string;
  readonly unit: string | null;
  readonly value: number | null;
  readonly level: Level;
  readonly state: string;
  readonly on: boolean | null;
  readonly fraction: number | null;
  readonly history: readonly number[];
}

export interface TilesPage {
  readonly title: string;
  readonly tiles: readonly TileView[];
}

const LEVELS: readonly Level[] = ["none", "good", "caution", "alert"];

export function tilesView(state: unknown): TilesPage[] {
  if (!isObj(state)) return [];
  return arr(state.pages)
    .filter(isObj)
    .map((page) => ({
      title: sentence(str(page.title)) ?? "",
      tiles: arr(page.tiles)
        .filter(isObj)
        .map((t) => {
          const level = LEVELS.find((l) => l === t.level) ?? "none";
          return {
            label: str(t.label) ?? "",
            kind: str(t.kind) ?? "value",
            text: typeof t.text === "string" ? t.text : "",
            unit: str(t.unit),
            value: num(t.value),
            level,
            state: str(t.state) ?? "ok",
            on: typeof t.on === "boolean" ? t.on : null,
            fraction: num(t.fraction),
            history: arr(t.history).map(num).filter((v): v is number => v !== null),
          };
        }),
    }));
}

// -- system -----------------------------------------------------------------------------

export interface SystemView {
  readonly cpu: number | null;
  readonly memoryUsed: number | null;
  readonly diskUsed: number | null;
  readonly temperature: number | null;
  readonly uptimeS: number | null;
  readonly load: number | null;
  readonly appsRunning: number | null;
  readonly version: string | null;
}

export function systemView(state: unknown): SystemView | null {
  if (!isObj(state)) return null;
  const memory = isObj(state.memory) ? state.memory : {};
  const disk = isObj(state.disk) ? state.disk : {};
  const total = num(memory.total);
  const available = num(memory.available);
  const diskTotal = num(disk.total);
  const diskFree = num(disk.free);
  const load = arr(state.load_average);
  return {
    cpu: num(state.cpu_percent),
    memoryUsed: total && available !== null ? 1 - available / total : null,
    diskUsed: diskTotal && diskFree !== null ? 1 - diskFree / diskTotal : null,
    temperature: num(state.temperature_c),
    uptimeS: num(state.host_uptime_s) ?? num(state.uptime_s),
    load: num(load[0]),
    appsRunning: num(state.apps_running),
    version: str(state.version),
  };
}

// -- timers -----------------------------------------------------------------------------

export interface TimerView {
  readonly status: string;
  readonly phase: string;
  readonly remainingS: number;
  readonly lengthS: number;
  readonly endsAt: string | null;
}

export function timerView(state: unknown): TimerView | null {
  if (!isObj(state)) return null;
  const remaining = num(state.remaining_s);
  const length = num(state.length_s);
  if (remaining === null || length === null) return null;
  return {
    status: str(state.status) ?? "stopped",
    phase: str(state.phase) ?? "timer",
    remainingS: remaining,
    lengthS: length,
    endsAt: str(state.ends_at),
  };
}

/** Seconds left now: counted down locally from `ends_at` while running. */
export function timerRemaining(view: TimerView, nowMs: number): number {
  if (view.status === "running" && view.endsAt) return Math.max(0, (Date.parse(view.endsAt) - nowMs) / 1000);
  return view.remainingS;
}

export function duration(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(sec).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** `14m`, `3h`, `2d`: compact ages for stale badges. */
export function age(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86_400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86_400)}d`;
}

// -- app frames ---------------------------------------------------------------------------

const FRAME_MAX_AREA = 640 * 400;
const FRAME_STEP = 16;

/** Server-side render size for an app frame in a box: 16-pixel steps, area capped. */
export function frameRenderSize(width: number, height: number): { w: number; h: number } | null {
  if (width < 64 || height < 32) return null;
  const scale = Math.min(1, Math.sqrt(FRAME_MAX_AREA / (width * height)));
  const w = Math.max(128, Math.round((width * scale) / FRAME_STEP) * FRAME_STEP);
  const h = Math.max(64, Math.round((height * scale) / FRAME_STEP) * FRAME_STEP);
  return { w, h };
}
