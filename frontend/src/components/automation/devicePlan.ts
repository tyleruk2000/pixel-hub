import type { Assignment, AutomationSettings, DisplayTarget, Target } from "../../api/types";

export type Weekly = Extract<Assignment, { kind: "weekly" }>;

/** Start from the current content without silently copying the main timetable. */
export function devicePlan(assignment: Assignment, main: Pick<AutomationSettings, "default">): Weekly {
  if (assignment.kind === "weekly") return assignment;
  return { kind: "weekly", default: assignment.kind === "main" ? main.default : assignment, rules: [] };
}

export function usesPlaylist(assignment: DisplayTarget["assignment"], id: string): boolean {
  const refers = (target: Target) => target.kind === "playlist" && target.playlist === id;
  if (assignment.kind === "weekly") return refers(assignment.default) || assignment.rules.some((rule) => refers(rule.target));
  return assignment.kind === "playlist" && refers(assignment);
}
