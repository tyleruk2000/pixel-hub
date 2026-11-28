import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Visible after any pointer or key activity, hidden again after `delayMs` of
 * inactivity — unless held (pointer over, or focus inside, the controls).
 */
export function useAutoHide(enabled: boolean, delayMs = 2500): { visible: boolean; hold: (held: boolean) => void } {
  const [visible, setVisible] = useState(false);
  const held = useRef(false);
  const timer = useRef<number | undefined>(undefined);

  const schedule = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      if (!held.current) setVisible(false);
    }, delayMs);
  }, [delayMs]);

  useEffect(() => {
    if (!enabled) return;
    const show = () => {
      setVisible(true);
      schedule();
    };
    window.addEventListener("pointermove", show);
    window.addEventListener("pointerdown", show);
    window.addEventListener("keydown", show);
    return () => {
      window.removeEventListener("pointermove", show);
      window.removeEventListener("pointerdown", show);
      window.removeEventListener("keydown", show);
      window.clearTimeout(timer.current);
    };
  }, [enabled, schedule]);

  const hold = useCallback(
    (next: boolean) => {
      held.current = next;
      if (!next) schedule();
    },
    [schedule],
  );

  return { visible: enabled && visible, hold };
}
