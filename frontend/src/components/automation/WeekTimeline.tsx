import type { ScheduledBlock, WeekPreview } from "../../api/schedule";
import type { AutomationSettings, Weekday } from "../../api/types";
import { targetLabel } from "../../lib/automation/form";
import { DAYS, DAY_NAME, DAY_SHORT, ruleColour } from "../../lib/automation/timeline";
import { Button } from "../ui";

const HOURS = [0, 6, 12, 18, 24];
const HATCH = "bg-[repeating-linear-gradient(135deg,var(--color-panel-850)_0_3px,var(--color-panel-950)_3px_7px)]";
const dateLabel = (iso?: string) => iso
  ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }) : "--";

function colour(block: ScheduledBlock) {
  if (block.rule !== null) return ruleColour(block.rule);
  return block.source === "night" ? "var(--color-violet)" : "var(--color-ink-dim)";
}

/** Local labels come from the server. Position by elapsed time so folds remain visible. */
export function WeekTimeline({
  plan, settings, timeZone, name, day, onDay, onSelect, week, onWeek, error,
}: {
  readonly plan: WeekPreview | null;
  readonly settings: AutomationSettings;
  readonly timeZone: string;
  readonly name: (app: string) => string;
  readonly day: Weekday | null;
  readonly onDay: (day: Weekday) => void;
  readonly onSelect: (index: number) => void;
  readonly week: number;
  readonly onWeek: (week: number) => void;
  readonly error: string | undefined;
}) {
  const today = plan?.days.findIndex(d => d.now !== null) ?? -1;
  // Keep the same weekday when browsing weeks with no "now" marker.
  const weekday = plan ? (new Date(plan.today).getUTCDay() + 6) % 7 : 0;
  const selectedDay = day ?? DAYS[weekday] ?? "mon";
  const selectedIndex = DAYS.indexOf(selectedDay);
  const selected = plan?.days[selectedIndex];
  const winners = new Set(plan?.days.flatMap(row => row.blocks.map(block => block.rule)));
  const activeRules = settings.rules.flatMap((rule, i) => winners.has(i) ? [{ rule, i }] : []);
  const label = (block: ScheduledBlock) => targetLabel(block.target, settings, name);
  const reason = (block: ScheduledBlock) => {
    if (block.rule !== null) return settings.rules[block.rule]?.name || "Untitled rule";
    if (block.source === "night") return "Night mode";
    return block.source === "idle" ? "Default unavailable" : "Default";
  };
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h3 className="text-sm font-medium text-ink">Week at a glance</h3>
          <span className="font-mono text-[11px] text-ink-dim">Local time · {timeZone}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Button size="sm" aria-label="Previous week" disabled={week <= -52} onClick={() => { onWeek(week - 1); }}>←</Button>
          <span className="min-w-28 text-center font-mono text-xs text-ink">
            {dateLabel(plan?.days[0]?.date)} – {dateLabel(plan?.days[6]?.date)} {plan?.days[6]?.date.slice(0, 4)}
          </span>
          <Button size="sm" aria-label="Next week" disabled={week >= 52} onClick={() => { onWeek(week + 1); }}>→</Button>
          <Button size="sm" onClick={() => { onWeek(0); }}>Today</Button>
        </div>
      </div>
      {error && <p role="alert" className="mb-2 text-sm text-amber">{error}</p>}
      <div className="grid gap-3 md:grid-cols-[minmax(0,1.55fr)_minmax(16rem,1fr)]" aria-busy={!plan && !error}>
        <figure className="min-w-0 rounded-sm border border-hairline bg-panel-950 p-3 sm:p-4">
          <div className="grid grid-cols-[3.25rem_minmax(0,1fr)] items-center gap-x-2 gap-y-1.5">
            <div aria-hidden="true" className="relative col-start-2 h-4 font-mono text-[10px] text-ink-dim">
              {HOURS.map(h => (
                <span key={h} className="absolute -translate-x-1/2 first:translate-x-0 last:-translate-x-full" style={{ left: `${h / 24 * 100}%` }}>
                  {String(h).padStart(2, "0")}:00
                </span>
              ))}
            </div>
            <span role="img" aria-label={`Weekly schedule: ${activeRules.length} active rules`} className="sr-only" />
            <div role="group" aria-label="Day to inspect" className="col-span-2 grid gap-1.5">
              {DAYS.map((weekday, i) => {
                const row = plan?.days[i];
                const border = weekday === selectedDay ? "border-amber-dim" : "border-hairline group-hover:border-hairline-strong";
                return (
                  <button key={weekday} type="button" aria-label={DAY_NAME[weekday]} aria-pressed={weekday === selectedDay}
                    aria-current={i === today ? "date" : undefined} aria-controls="schedule-day"
                    onClick={() => { onDay(weekday); }}
                    className="group grid h-9 grid-cols-[3.25rem_minmax(0,1fr)] gap-2">
                    <span className={`flex items-center justify-center gap-1 rounded-xs border font-mono text-[11px] transition-colors ${border} ${weekday === selectedDay ? "bg-amber/10 text-amber" : "bg-panel-900 text-ink-dim group-hover:text-ink"}`}>
                      {DAY_SHORT[weekday]} <span className="opacity-75">{row?.date.slice(-2)}</span>
                    </span>
                    <span className={`relative overflow-hidden rounded-xs border ${HATCH} ${border}`} aria-hidden="true">
                      {row?.blocks.map(block => {
                        const width = block.duration / row.minutes * 100;
                        const tint = colour(block);
                        const fallback = block.source === "idle" || block.source === "default";
                        return (
                          <span key={block.offset} title={`${block.start}–${block.end} · ${label(block)} · ${reason(block)}`}
                            className="absolute inset-y-0 flex min-w-px items-center overflow-hidden font-mono text-[11px] whitespace-nowrap"
                            style={{ left: `${block.offset / row.minutes * 100}%`, width: `${width}%`, color: tint,
                              backgroundColor: fallback ? undefined : `color-mix(in srgb, ${tint} 22%, var(--color-panel-950))`,
                              borderLeft: fallback ? undefined : `2px solid ${tint}` }}>
                            {(!fallback || !activeRules.length) && width >= 15 && <span className="truncate px-1.5">{label(block)}</span>}
                          </span>
                        );
                      })}
                      {HOURS.slice(1, -1).map(h => <span key={h} className="pointer-events-none absolute inset-y-0 w-px bg-hairline-strong/60" style={{ left: `${h / 24 * 100}%` }} />)}
                      {row && row.now !== null && <span className="pointer-events-none absolute inset-y-0 w-px bg-amber shadow-[0_0_6px_var(--color-amber)]" style={{ left: `${row.now / row.minutes * 100}%` }} />}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
          <figcaption className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-dim">
            <span className="inline-flex min-w-0 items-center gap-1.5 wrap-anywhere">
              <span className={`size-2.5 border border-hairline-strong ${HATCH}`} />{plan?.idle ? "Fallback" : "Default"} · {plan && targetLabel(plan.fallback, settings, name)}
            </span>
            {activeRules.slice(0, 6).map(({ rule, i }) =>
              <button type="button" key={rule.id} className="inline-flex min-w-0 items-center gap-1.5 text-left hover:text-ink" aria-label={`Edit ${rule.name}`} onClick={() => { onSelect(i); }}>
                <span aria-hidden="true" className="size-2.5 shrink-0 rounded-xs" style={{ backgroundColor: ruleColour(i) }} />
                <span className="truncate">{rule.name}</span>
              </button>
            )}
            {today >= 0 && <span className="inline-flex items-center gap-1.5"><span className="h-3 w-px bg-amber" />Now</span>}
            {plan?.days.some(row => row.minutes !== 1440) && <span>Clock change · bars show elapsed time</span>}
          </figcaption>
        </figure>
        <section id="schedule-day" className="min-w-0 rounded-sm border border-hairline bg-panel-950">
          <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-hairline px-3 py-3 sm:px-4">
            <h3 className="text-sm font-medium text-ink">{DAY_NAME[selectedDay]} · {dateLabel(selected?.date)}</h3>
            <span className="font-mono text-[11px] text-amber">
              {selected && selected.minutes !== 1440 ? `${selected.minutes / 60} h day` : selectedIndex === today ? "Today" : ""}
            </span>
          </div>
          <ol key={selected?.date} aria-label={`${DAY_NAME[selectedDay]} schedule`} className="max-h-72 divide-y divide-hairline overflow-y-auto">
            {selected?.blocks.map(block => {
              const index = block.rule;
              const content = (
                <>
                  <span className="font-mono text-[11px] tabular-nums text-ink-dim">{block.start}–{block.end}</span>
                  <span className="min-w-0 text-sm wrap-anywhere text-ink">
                    {label(block)}
                    <span className="block text-xs" style={{ color: colour(block) }}>{reason(block)}</span>
                    {!!block.overrides.length && <span className="block text-xs text-ink-dim">Ahead of {block.overrides.map(i => settings.rules[i]?.name).join(", ")}</span>}
                  </span>
                </>
              );
              return (
                <li key={block.offset} className="border-l-2" style={{ borderLeftColor: colour(block) }}>
                  {index === null ? <div className="grid grid-cols-[auto_1fr] items-baseline gap-3 px-3 py-3">{content}</div> : (
                    <button type="button" onClick={() => { onSelect(index); }} className="grid w-full grid-cols-[auto_1fr_auto] items-baseline gap-3 px-3 py-3 text-left hover:bg-panel-850">
                      {content}<span aria-hidden="true" className="text-xs text-ink-dim">↘</span>
                    </button>
                  )}
                </li>
              );
            })}
          </ol>
        </section>
      </div>
    </>
  );
}
