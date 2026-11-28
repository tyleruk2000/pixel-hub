import { useEffect, useState } from "react";

/**
 * Wall-clock time refreshed every `intervalMs` (e.g. to age a stale frame).
 * Mount it only where it is needed, so it starts out current and costs
 * nothing otherwise.
 */
export function useNow(intervalMs: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => {
      setNow(Date.now());
    }, intervalMs);
    return () => {
      window.clearInterval(id);
    };
  }, [intervalMs]);
  return now;
}
