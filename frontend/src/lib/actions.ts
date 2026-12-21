/** App actions (buttons such as Start and Pause): which to show and how. */

import type { ActionResult, AppActionInfo, AppInfo } from "../api/types";

const GLYPHS: Readonly<Record<string, string>> = {
  play: "▶",
  pause: "❚❚",
  stop: "■",
  reset: "↺",
  next: "⏭",
  plus: "+",
  minus: "−",
};

/** A small glyph for a known icon name, else nothing. */
export function actionGlyph(icon: string | null): string | null {
  return icon === null ? null : (GLYPHS[icon] ?? null);
}

/** The actions to show as buttons now: those the app offers, in manifest order. */
export function offeredActions(app: Pick<AppInfo, "enabled" | "actions">): readonly AppActionInfo[] {
  if (!app.enabled) return [];
  return (app.actions ?? []).filter((a) => a.available);
}

/** The app as it is after an action ran (availability and running state change). */
export function afterAction(app: AppInfo, result: ActionResult): AppInfo {
  return { ...app, actions: result.actions, running: result.running };
}
