import { createContext, useContext } from "react";
import { useNow } from "../../hooks/useNow";
import type { Options, Widget } from "../model";
import type { LinkState, SourceMeta } from "../stream";

/** What every widget knows about where it is shown. */
export interface WidgetEnv {
  /** Server clock minus this device's clock (ms): clocks show the server's time. */
  readonly offsetMs: number;
  readonly zone: string | null;
  readonly hourFormat: 12 | 24;
  readonly units: "metric" | "imperial";
  readonly link: LinkState;
  /** Run an app action, when this viewer may (null: buttons are hidden). */
  readonly runAction: ((app: string, action: string) => Promise<void>) | null;
}

export const DEFAULT_ENV: WidgetEnv = {
  offsetMs: 0,
  zone: null,
  hourFormat: 24,
  units: "metric",
  link: "live",
  runAction: null,
};

export const WidgetEnvContext = createContext<WidgetEnv>(DEFAULT_ENV);

export function useEnv(): WidgetEnv {
  return useContext(WidgetEnvContext);
}

/** Server-corrected wall-clock milliseconds, refreshed every `intervalMs`. */
export function useServerNow(intervalMs: number): number {
  const { offsetMs } = useEnv();
  return useNow(intervalMs) + offsetMs;
}

export interface WidgetProps {
  readonly widget: Pick<Widget, "id" | "type" | "app" | "title" | "options">;
  /** The bound app's state (undefined until the first message, or with no app). */
  readonly state: unknown;
  readonly meta: SourceMeta | undefined;
}

export function option<T extends string | number | boolean>(options: Options, key: string, fallback: T): T {
  const value = options[key];
  return typeof value === typeof fallback ? (value as T) : fallback;
}

export function stringList(options: Options, key: string): string[] {
  const value = options[key];
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}
