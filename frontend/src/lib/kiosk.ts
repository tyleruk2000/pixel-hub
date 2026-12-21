/** URLs for display pages (spare monitors, tablets, kiosks). */

import { DEFAULT_OPTIONS, serializeOptions, type DisplayOptions } from "./options";

export interface KioskSpec {
  /** Preview one app instead of following the main display. */
  readonly app: string | null;
  readonly options: DisplayOptions;
}

export const DEFAULT_KIOSK: KioskSpec = { app: null, options: { ...DEFAULT_OPTIONS, controls: false } };

export function displayUrl(origin: string, spec: KioskSpec): string {
  const path = spec.app ? `/display/${encodeURIComponent(spec.app)}` : "/display/matrix";
  return `${origin}${path}${serializeOptions("", spec.options)}`;
}
