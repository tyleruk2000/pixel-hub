import type { AutomationSettings, Target } from "./types";

export interface PreviewRequest {
  readonly settings: Pick<AutomationSettings, "playlists" | "rules" | "default" | "night">;
  readonly screen: string;
  readonly week: number;
}

export interface ScheduledBlock {
  readonly start: string;
  readonly end: string;
  /** Elapsed minutes from local midnight, including changes to the clock. */
  readonly offset: number;
  readonly duration: number;
  readonly source: "rule" | "night" | "default" | "idle";
  readonly rule: number | null;
  readonly target: Target;
  readonly overrides: readonly number[];
}

export interface WeekPreview {
  readonly today: string;
  readonly days: readonly {
    readonly date: string;
    readonly minutes: number;
    readonly now: number | null;
    readonly blocks: readonly ScheduledBlock[];
  }[];
  readonly unavailable: readonly number[];
  readonly fallback: Target;
  readonly idle: boolean;
}
