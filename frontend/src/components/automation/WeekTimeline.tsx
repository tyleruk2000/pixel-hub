import type { AutomationSettings, Weekday } from "../../api/types";
import { useNow } from "../../hooks/useNow";
import { targetLabel } from "../../lib/automation/form";
import {
  DAYS, DAY_NAME, DAY_SHORT, formatSpan, percent, ruleColour, ruleSpans, zonedWeekMinute, type WeekPlan,
} from "../../lib/automation/timeline";

const HOURS = [0, 6, 12, 18, 24];
const FALLBACK_HATCH = "bg-[repeating-linear-gradient(135deg,var(--color-panel-850)_0_3px,var(--color-panel-950)_3px_7px)]";

/** A whole week at a glance, with a readable list of the selected day's changes. */
export function WeekTimeline({
  plan,
  settings,
  timeZone,
  name,
  day,
  onDay,
  onSelect,
}: {
  readonly plan: WeekPlan;
  readonly settings: AutomationSettings;
  readonly timeZone: string;
  readonly name: (app: string) => string;
  readonly day: Weekday | null;
  readonly onDay: (day: Weekday) => void;
  readonly onSelect: (index: number) => void;
}) {
  const now = zonedWeekMinute(new Date(useNow(30_000)), timeZone);
  const selectedDay = day ?? DAYS[now.day] ?? "mon";
  const selectedIndex = DAYS.indexOf(selectedDay);
  const fallbackKind = plan.fallback.source === "default" ? "Default" : "Available fallback";
  const fallbackTarget = targetLabel(plan.fallback.target, settings, name);
  const ruleCount = plan.rules.filter((rule) => rule.enabled).length;
  const nightSpans = settings.night.enabled ? ruleSpans({ days: DAYS, start: settings.night.start, end: settings.night.end }) : [];

  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1.5fr)_minmax(15rem,1fr)]">
      <figure className="min-w-0 rounded-sm border border-hairline bg-panel-950 p-3 sm:p-4">
        <figcaption className="mb-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <span className="text-sm font-medium text-ink">Week at a glance</span>
          <span className="font-mono text-[10.5px] text-ink-dim">Local time · {timeZone}</span>
        </figcaption>
        <div className="grid grid-cols-[3rem_minmax(0,1fr)] items-center gap-x-2 gap-y-1.5 sm:grid-cols-[3.5rem_minmax(0,1fr)]">
          <div aria-hidden="true" className="relative col-start-2 h-4 font-mono text-[10px] text-ink-dim tabular-nums">
            {HOURS.map((hour) => (
              <span
                key={hour}
                className="absolute -translate-x-1/2 first:translate-x-0 last:-translate-x-full"
                style={{ left: `${percent(hour * 60)}%` }}
              >
                {String(hour).padStart(2, "0")}:00
              </span>
            ))}
          </div>
          <div role="group" aria-label="Day to inspect" className="col-start-1 row-start-2 grid gap-1.5">
            {DAYS.map((weekday, i) => (
              <button
                key={weekday}
                type="button"
                aria-label={DAY_NAME[weekday]}
                aria-pressed={weekday === selectedDay}
                aria-current={i === now.day ? "date" : undefined}
                aria-controls="schedule-day"
                onClick={() => { onDay(weekday); }}
                className={`flex h-9 items-center justify-center gap-1 rounded-xs border font-mono text-[11px] transition-colors sm:h-8 ${weekday === selectedDay ? "border-amber-dim bg-amber/10 text-amber" : "border-hairline bg-panel-900 text-ink-dim hover:border-hairline-strong hover:text-ink"}`}
              >
                {DAY_SHORT[weekday]}
                {i === now.day && <span aria-hidden="true" className="size-1 rounded-full bg-amber" />}
              </button>
            ))}
          </div>
          <div
            role="img"
            aria-label={`Weekly schedule: ${ruleCount} active rules; ${fallbackKind} · ${fallbackTarget} otherwise`}
            className="col-start-2 row-start-2 grid gap-1.5"
          >
            {plan.days.map((blocks, row) => (
              <div key={DAYS[row]} className={`relative h-9 overflow-hidden rounded-xs border sm:h-8 ${FALLBACK_HATCH} ${row === selectedIndex ? "border-amber-dim/70" : "border-hairline"}`} aria-hidden="true">
                {HOURS.slice(1, -1).map((hour) => (
                  <span key={hour} className="absolute inset-y-0 w-px bg-hairline-strong/70" style={{ left: `${percent(hour * 60)}%` }} />
                ))}
                {blocks.map((block) => {
                  if (block.rule === null) return null;
                  const rule = settings.rules[block.rule];
                  const colour = ruleColour(block.rule);
                  const width = percent(block.end - block.start);
                  return (
                    <span
                      key={block.start}
                      title={`${rule?.name || "Untitled rule"} · ${formatSpan(block)}`}
                      className="absolute inset-y-0 flex min-w-px items-center overflow-hidden border-l-2 pl-1.5 font-mono text-[10.5px] leading-none whitespace-nowrap"
                      style={{ left: `${percent(block.start)}%`, width: `${width}%`, backgroundColor: `color-mix(in srgb, ${colour} 24%, var(--color-panel-950))`, borderLeftColor: colour, color: colour }}
                    >
                      {width >= 17 && <span className="truncate">{rule?.name}</span>}
                    </span>
                  );
                })}
                {nightSpans.filter((span) => span.day === row).map((span) => (
                  <span key={span.start} className="pointer-events-none absolute top-0 h-0.5 bg-violet" style={{ left: `${percent(span.start)}%`, width: `${percent(span.end - span.start)}%` }} />
                ))}
                {now.day === row && (
                  <span className="pointer-events-none absolute inset-y-0 w-px bg-amber shadow-[0_0_6px_var(--color-amber)]" style={{ left: `${percent(now.minute)}%` }} />
                )}
              </div>
            ))}
          </div>
        </div>
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-ink-dim">
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className={`size-2.5 border border-hairline-strong ${FALLBACK_HATCH}`} />
            {fallbackKind}
          </span>
          {settings.night.enabled && (
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden="true" className="h-0.5 w-3 bg-violet" />
              Night mode
            </span>
          )}
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className="h-2.5 w-px bg-amber" />
            Now
          </span>
        </div>
      </figure>

      <section id="schedule-day" className="min-w-0 rounded-sm border border-hairline bg-panel-950">
        <div className="flex items-baseline justify-between gap-2 border-b border-hairline px-3 py-3 sm:px-4">
          <h3 className="text-sm font-medium text-ink">{DAY_NAME[selectedDay]}</h3>
          {selectedIndex === now.day && <span className="font-mono text-[10.5px] uppercase tracking-wider text-amber">Today</span>}
        </div>
        <ol aria-label={`${DAY_NAME[selectedDay]} schedule`} className="max-h-64 divide-y divide-hairline overflow-y-auto md:max-h-72">
          {(plan.days[selectedIndex] ?? []).map((block) => {
            const index = block.rule;
            const rule = index === null ? undefined : settings.rules[index];
            const content = (
              <>
                <span className="font-mono text-xs text-ink-dim tabular-nums">{formatSpan(block)}</span>
                <span className="min-w-0">
                  <span className="block text-sm wrap-break-word text-ink">{rule ? rule.name || "Untitled rule" : fallbackKind}</span>
                  <span className="block text-xs wrap-break-word text-ink-dim">{rule ? targetLabel(rule.target, settings, name) : fallbackTarget}</span>
                </span>
              </>
            );
            return (
              <li key={block.start}>
                {rule && index !== null ? (
                  <button
                    type="button"
                    onClick={() => { onSelect(index); }}
                    className="grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-3 border-l-2 px-3 py-2.5 text-left transition-colors hover:bg-panel-850 focus-visible:-outline-offset-1 sm:px-4"
                    style={{ borderLeftColor: ruleColour(index) }}
                  >
                    {content}
                    <span aria-hidden="true" className="text-sm text-ink-dim">↘</span>
                  </button>
                ) : (
                  <div className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-3 border-l-2 border-transparent px-3 py-2.5 sm:px-4">{content}</div>
                )}
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}
