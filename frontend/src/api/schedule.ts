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

export interface RotationStep {
  readonly app: string;
  readonly seconds: number;
}
export interface PlaybackTrack {
  readonly id: string;
  readonly name: string;
  readonly slots: readonly {
    readonly start_s: number;
    readonly anchor_s: number;
    readonly reason: string;
    readonly target: Target;
  }[];
  readonly playlists: Readonly<Record<string, readonly RotationStep[]>>;
}
export interface DayPreview {
  readonly date: string;
  readonly start: string;
  readonly seconds: number;
  readonly tracks: readonly PlaybackTrack[];
  readonly followers: Readonly<Record<string, string>>;
  readonly dashboards: readonly {
    readonly id: string;
    readonly name: string;
    readonly dashboard: string;
    readonly pages: readonly RotationStep[];
  }[];
}
