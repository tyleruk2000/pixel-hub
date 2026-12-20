import type { PlaybackTrack, RotationStep } from "../../api/schedule";

export function rotationAt(steps: readonly RotationStep[], elapsed: number) {
  const cycle = steps.reduce((total, step) => total + step.seconds, 0);
  if (!cycle) return null;
  let offset = elapsed % cycle;
  for (const [index, step] of steps.entries()) {
    if (offset < step.seconds) return { app: step.app, remaining: step.seconds - offset, position: index + 1, count: steps.length };
    offset -= step.seconds;
  }
  return null;
}

export function playbackAt(track: PlaybackTrack, second: number) {
  const slot = track.slots.findLast((s) => s.start_s <= second);
  if (!slot) return null;
  if (slot.target.kind === "app") return { app: slot.target.app, reason: slot.reason, playlist: null, step: null };
  const playlist = slot.target.playlist;
  const step = rotationAt(track.playlists[playlist] ?? [], second - slot.anchor_s);
  return step && { app: step.app, reason: slot.reason, playlist, step };
}
