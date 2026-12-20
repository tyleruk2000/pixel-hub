import { useEffect, useState } from "react";
import type { PreviewRequest, WeekPreview } from "../api/schedule";
import type { AutomationSettings } from "../api/types";
import { useApi } from "./useApi";

interface Result {
  key: string;
  plan: WeekPreview | null;
  error?: string;
}

/** A draft is never published. Keep invalid edits local and discard late responses. */
export function useSchedulePreview(settings: AutomationSettings | undefined, screen = "main", week = 0) {
  const { api } = useApi();
  const [result, setResult] = useState<Result | null>(null);
  const invalid = settings?.rules.some((rule) =>
    !rule.days.length || !rule.start || !rule.end || (rule.start_date && rule.end_date && rule.start_date > rule.end_date));
  // Names do not affect playback. Keep the preview mounted while typing a name.
  const key = !settings || invalid ? null : JSON.stringify({
    settings: {
      rules: settings.rules.map(rule => ({ ...rule, name: rule.id })),
      playlists: settings.playlists.map(list => ({ ...list, name: list.id })),
      default: settings.default, night: settings.night,
    },
    screen, week,
  } satisfies PreviewRequest);

  useEffect(() => {
    if (!key) return;
    let cancelled = false;
    const load = () => {
      void api.previewSchedule(JSON.parse(key) as PreviewRequest).then(
        plan => { if (!cancelled) setResult({ key, plan }); },
        () => { if (!cancelled) setResult({ key, plan: null, error: "Schedule preview unavailable. Retrying shortly." }); },
      );
    };
    const delay = window.setTimeout(load, 120);
    const timer = window.setInterval(() => { if (!document.hidden) load(); }, 30_000);
    return () => {
      cancelled = true;
      window.clearTimeout(delay);
      window.clearInterval(timer);
    };
  }, [api, key]);

  if (invalid) return { plan: null, error: "Check the selected days, dates and times to preview this week." };
  return result?.key === key ? result : { plan: null, error: undefined };
}
