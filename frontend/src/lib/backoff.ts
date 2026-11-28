/** Reconnect schedule: exponential backoff with "equal jitter". */

export interface BackoffPolicy {
  readonly baseMs: number;
  readonly factor: number;
  readonly capMs: number;
}

export const DEFAULT_BACKOFF: BackoffPolicy = { baseMs: 500, factor: 2, capMs: 10_000 };

/**
 * Delay before retry number `attempt` (0-based). The exponential ceiling is
 * capped at `capMs`; the delay is uniformly spread over its upper half so
 * that many displays restarting together do not reconnect in lockstep, while
 * never retrying instantly.
 */
export function backoffDelay(
  attempt: number,
  random: () => number = Math.random,
  policy: BackoffPolicy = DEFAULT_BACKOFF,
): number {
  const exponent = Math.max(0, Math.floor(attempt));
  const ceiling = Math.min(policy.capMs, policy.baseMs * policy.factor ** exponent);
  return Math.round(ceiling / 2 + random() * (ceiling / 2));
}
