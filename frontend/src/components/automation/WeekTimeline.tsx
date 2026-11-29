import type { NightMode, ScheduleRule } from "../../api/types";
import { useNow } from "../../hooks/useNow";
import { DAYS, DAY_SHORT, effectiveBlocks, formatMinutes, percent, ruleSpans, zonedWeekMinute } from "../../lib/automation/timeline";

/** Distinct, panel-friendly hues for rules, in list order. */
export const RULE_COLOURS = ["#ffb000", "#5fd38a", "#6cb6ff", "#b88cff", "#ff8a5b", "#e8d66b", "#5fd3c6", "#ff7aa8"] as const;

export function ruleColour(index: number): string {
  return RULE_COLOURS[index % RULE_COLOURS.length] ?? "#ffb000";
}

const HOURS = [0, 3, 6, 9, 12, 15, 18, 21];

/**
 * The week at a glance: one row per day, 24 hours across. Each stretch is coloured
 * by the rule in effect (the first in the list wins); uncovered time shows the
 * default; night mode is the violet rule above each row; the amber hairline is now.
 */
export function WeekTimeline({
  rules,
  night,
  timeZone,
  defaultLabel,
  selected,
  onSelect,
}: {
  readonly rules: readonly ScheduleRule[];
  readonly night: NightMode;
  readonly timeZone: string;
  readonly defaultLabel: string;
  readonly selected: number | null;
  readonly onSelect: (index: number) => void;
}) {
  const now = zonedWeekMinute(new Date(useNow(30_000)), timeZone);
  const blocks = effectiveBlocks(rules);
  const nightSpans = night.enabled ? ruleSpans({ days: DAYS, start: night.start, end: night.end }) : [];

  return (
    <figure className="flex flex-col gap-2">
      <div className="grid grid-cols-[2.25rem_minmax(0,1fr)] gap-x-2" role="img" aria-label={`Weekly schedule: ${rules.filter((r) => r.enabled).length} active rules; ${defaultLabel} otherwise`}>
        <span />
        <div className="relative h-4">
          {HOURS.map((h) => (
            <span
              key={h}
              className={`absolute -translate-x-1/2 font-mono text-[9.5px] text-ink-faint tabular-nums first:translate-x-0 ${h % 6 ? "hidden sm:inline" : ""}`}
              style={{ left: `${percent(h * 60)}%` }}
            >
              {String(h).padStart(2, "0")}
            </span>
          ))}
        </div>
        {DAYS.map((day, row) => (
          <div key={day} className="contents">
            <span className={`self-center font-mono text-[10.5px] uppercase tracking-[0.1em] ${now.day === row ? "text-amber" : "text-ink-faint"}`}>
              {DAY_SHORT[day]}
            </span>
            <div className="relative mt-1 h-6 overflow-hidden rounded-xs border border-hairline bg-[repeating-linear-gradient(135deg,var(--color-panel-850)_0_3px,var(--color-panel-950)_3px_7px)] sm:h-7">
              {HOURS.slice(1).map((h) => (
                <span key={h} aria-hidden="true" className={`absolute inset-y-0 w-px ${h % 6 ? "bg-hairline/40" : "bg-hairline"}`} style={{ left: `${percent(h * 60)}%` }} />
              ))}
              {blocks
                .filter((b) => b.day === row)
                .map((b) => {
                  const rule = rules[b.rule];
                  const colour = ruleColour(b.rule);
                  const width = percent(b.end - b.start);
                  return (
                    <button
                      key={`${b.rule}-${b.start}`}
                      type="button"
                      onClick={() => {
                        onSelect(b.rule);
                      }}
                      title={`${rule?.name ?? ""} · ${DAY_SHORT[day]} ${formatMinutes(b.start)}–${b.end === 1440 ? "24:00" : formatMinutes(b.end)}`}
                      className={`absolute inset-y-0 overflow-hidden border-l-2 px-1 text-left font-mono text-[9.5px] leading-6 whitespace-nowrap text-black/80 transition-[filter] hover:brightness-125 sm:leading-7 ${selected === b.rule ? "ring-1 ring-ink ring-inset" : ""}`}
                      style={{ left: `${percent(b.start)}%`, width: `${width}%`, backgroundColor: `${colour}b3`, borderLeftColor: colour }}
                    >
                      {width > 9 ? rule?.name : ""}
                    </button>
                  );
                })}
              {nightSpans
                .filter((s) => s.day === row)
                .map((s) => (
                  <span key={s.start} aria-hidden="true" className="absolute top-0 h-[3px] bg-violet" style={{ left: `${percent(s.start)}%`, width: `${percent(s.end - s.start)}%` }} />
                ))}
              {now.day === row && (
                <span aria-hidden="true" className="absolute inset-y-0 w-0.5 bg-amber shadow-[0_0_6px_var(--color-amber)]" style={{ left: `${percent(now.minute)}%` }} />
              )}
            </div>
          </div>
        ))}
      </div>
      <figcaption className="flex flex-wrap gap-x-4 gap-y-1.5 pl-[2.75rem] font-mono text-[10.5px] uppercase tracking-[0.1em] text-ink-faint">
        {rules.map((rule, index) =>
          rule.enabled ? (
            <button key={rule.id} type="button" onClick={() => { onSelect(index); }} className="inline-flex items-center gap-1.5 hover:text-ink">
              <span aria-hidden="true" className="size-2 rounded-xs" style={{ backgroundColor: ruleColour(index) }} />
              {rule.name}
            </button>
          ) : null,
        )}
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className="size-2 rounded-xs border border-hairline-strong bg-[repeating-linear-gradient(135deg,var(--color-panel-700)_0_2px,var(--color-panel-950)_2px_4px)]" />
          {defaultLabel}
        </span>
        {night.enabled && (
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className="h-[3px] w-3 bg-violet" />
            Night
          </span>
        )}
      </figcaption>
    </figure>
  );
}
