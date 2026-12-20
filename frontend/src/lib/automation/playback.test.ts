import { describe, expect, it } from "vitest";
import type { PlaybackTrack } from "../../api/schedule";
import { playbackAt, rotationAt } from "./playback";

const playlist = { kind: "playlist", playlist: "day" } as const;
const steps = [{ app: "date", seconds: 12 }, { app: "clock", seconds: 17 }];
const track: PlaybackTrack = {
  id: "main", name: "Main", playlists: { day: steps },
  slots: [
    { start_s: 0, anchor_s: 0, target: { kind: "app", app: "clock" }, reason: "Night mode" },
    { start_s: 120, anchor_s: 120, target: playlist, reason: "Morning" },
    { start_s: 180, anchor_s: 120, target: playlist, reason: "Default" },
  ],
};

describe("Time Machine", () => {
  it("steps over exact boundaries and wraps using the available durations", () => {
    expect(rotationAt(steps, 11)).toMatchObject({ app: "date", position: 1, remaining: 1 });
    expect(rotationAt(steps, 12)).toMatchObject({ app: "clock", position: 2, remaining: 17 });
    expect(rotationAt(steps, 29 * 3600)).toMatchObject({ app: "date", remaining: 12 });
    expect(rotationAt([], 0)).toBeNull();
  });
  it("keeps a shared rotation running through a change in winning rule", () => {
    expect(playbackAt(track, 119)).toMatchObject({ app: "clock", reason: "Night mode" });
    expect(playbackAt(track, 120)).toMatchObject({ app: "date", reason: "Morning" });
    expect(playbackAt(track, 132)).toMatchObject({ app: "clock", step: { remaining: 17 } });
    expect(playbackAt(track, 180)).toMatchObject({ app: "date", reason: "Default", step: { remaining: 10 } });
  });
});
