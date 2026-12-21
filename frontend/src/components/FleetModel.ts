import type { Assignment, DisplayTarget } from "../api/types";

export interface Point { readonly x: number; readonly y: number }
export interface Plan {
  readonly rooms: readonly string[];
  readonly positions: Readonly<Record<string, Point>>;
}
export interface Choice {
  readonly group: string | null;
  readonly assignment: Exclude<Assignment, { kind: "weekly" }> | null;
  readonly brightness: "keep" | "main" | number;
}
export interface Settings {
  readonly revision: number;
  readonly plan: Plan;
  readonly presets: Readonly<Record<string, Choice>>;
}
export interface Editor {
  readonly settings: Settings;
  readonly save: (next: Settings) => Promise<boolean>;
  readonly report: (message: string) => void;
}
export interface Sample {
  readonly at: string;
  readonly status: DisplayTarget["status"];
  readonly frames: number;
  readonly rssi: number | null;
}
