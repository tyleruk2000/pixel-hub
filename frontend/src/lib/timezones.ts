/** IANA time zones the browser knows, for pickers; the server validates the choice. */

const FALLBACK = ["UTC", "Europe/London", "Europe/Berlin", "America/New_York", "America/Los_Angeles", "Asia/Tokyo", "Australia/Sydney"];

export function timeZones(): string[] {
  const intl = Intl as typeof Intl & { supportedValuesOf?: (key: "timeZone") => string[] };
  const zones = typeof intl.supportedValuesOf === "function" ? intl.supportedValuesOf("timeZone") : FALLBACK;
  return zones.includes("UTC") ? zones : ["UTC", ...zones];
}

/** The viewer's own zone, e.g. for "use browser time zone". */
export function browserTimeZone(): string | null {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return zone || null;
}
