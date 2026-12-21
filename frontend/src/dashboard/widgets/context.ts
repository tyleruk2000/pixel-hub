import { createContext, useContext, type ReactNode } from "react";
import { useNow } from "../../hooks/useNow";
import type { Options, Theme, Widget, WidgetContent } from "../model";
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
  /** App screens draw as e-paper on the Paper theme. */
  readonly theme: Theme;
}

export const DEFAULT_ENV: WidgetEnv = {
  offsetMs: 0,
  zone: null,
  hourFormat: 24,
  units: "metric",
  link: "live",
  runAction: null,
  theme: "instrument",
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
  readonly widget: WidgetContent & Pick<Widget, "children">;
  /** The bound app's state (undefined until the first message, or with no app). */
  readonly state: unknown;
  readonly meta: SourceMeta | undefined;
  readonly renderChild?: ((child: WidgetContent) => ReactNode) | undefined;
  readonly childName?: ((child: WidgetContent) => string) | undefined;
}

/** An option of the fallback's type, else the fallback. */
export function option(options: Options, key: string, fallback: string): string;
export function option(options: Options, key: string, fallback: number): number;
export function option(options: Options, key: string, fallback: boolean): boolean;
export function option(options: Options, key: string, fallback: string | number | boolean): string | number | boolean {
  const value = options[key];
  return typeof value === typeof fallback ? (value as string | number | boolean) : fallback;
}

export function stringList(options: Options, key: string): string[] {
  const value = options[key];
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}
