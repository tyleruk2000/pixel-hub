import type { ScheduleRule } from "../../api/types";
import { inputClass } from "../styles";
import { Field } from "../ui";

type Dates = Pick<ScheduleRule, "start_date" | "end_date">;

export function RuleDates({ rule, index, errors, onChange }: {
  readonly rule: Dates;
  readonly index: number;
  readonly errors: Record<string, string>;
  readonly onChange: (dates: Dates) => void;
}) {
  const reversed = rule.start_date && rule.end_date && rule.start_date > rule.end_date;
  return (
    <div className="grid gap-3 sm:col-span-2 sm:grid-cols-2">
      <Field label="First date (optional)" htmlFor={`rule-${index}-first`} error={errors.start_date}>
        <input type="date" id={`rule-${index}-first`} className={`${inputClass} [color-scheme:dark]`}
          max="9998-12-31" value={rule.start_date ?? ""}
          onChange={e => { onChange({ start_date: e.target.value || null }); }} />
      </Field>
      <Field label="Last date (optional)" htmlFor={`rule-${index}-last`} error={reversed ? "Choose the first date or later." : errors.end_date}>
        <input type="date" id={`rule-${index}-last`} className={`${inputClass} [color-scheme:dark]`}
          min={rule.start_date ?? undefined} max="9999-12-31" value={rule.end_date ?? ""}
          onChange={e => { onChange({ end_date: e.target.value || null }); }} />
      </Field>
      <p className="text-xs text-ink-dim sm:col-span-2">Limit which dates the rule can start on. Use the same date twice for one day and select its weekday above.</p>
    </div>
  );
}
