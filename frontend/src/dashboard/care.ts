/** Display care for always-on screens: burn-in drift, idle dimming, the night clock. */

const RING: readonly (readonly [number, number])[] = [
  [0, 0],
  [1, 0],
  [1, 1],
  [0, 1],
  [-1, 1],
  [-1, 0],
  [-1, -1],
  [0, -1],
  [1, -1],
];

/** Pixel offset of the whole page: one step every `stepMinutes`, through nine places. */
export function driftOffset(ms: number, amplitude = 3, stepMinutes = 2): { x: number; y: number } {
  const step = Math.floor(ms / (stepMinutes * 60_000));
  const [dx, dy] = RING[((step % RING.length) + RING.length) % RING.length] ?? [0, 0];
  return { x: dx * amplitude, y: dy * amplitude };
}

/** Where the night clock sits (0–1 of the free space each way); moves once a minute. */
export function nightPosition(ms: number): { x: number; y: number } {
  const minute = Math.floor(ms / 60_000);
  const wave = (period: number) => 0.5 - 0.5 * Math.cos((2 * Math.PI * (minute % period)) / period);
  return { x: wave(37), y: wave(53) };
}

/** True once nothing has touched the screen for `afterMinutes` (0 never dims). */
export function shouldDim(lastInputMs: number, nowMs: number, afterMinutes: number): boolean {
  return afterMinutes > 0 && nowMs - lastInputMs >= afterMinutes * 60_000;
}
