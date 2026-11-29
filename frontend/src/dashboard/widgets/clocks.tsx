/** The clock family: digital, analog, word clock and world clocks. */

import { clockParts, clockWords, hourText, worldCities, zoneOffsetMinutes } from "../adapters";
import { option, stringList, useEnv, useServerNow, type WidgetProps } from "./context";

/** The widget's own zone, else PixelHub's. */
function useZone(widget: WidgetProps["widget"]): string | null {
  const env = useEnv();
  return option(widget.options, "zone", "") || env.zone;
}

export function DigitalClock({ widget }: WidgetProps) {
  const env = useEnv();
  const seconds = option(widget.options, "seconds", true);
  const now = useServerNow(seconds ? 1000 : 5000);
  const zone = useZone(widget);
  const p = clockParts(now, zone);
  const hour = hourText(p.hours, env.hourFormat);
  const label = `${hour.text}:${String(p.minutes).padStart(2, "0")}${hour.meridiem ?? ""}, ${p.weekday} ${p.date}`;
  return (
    <div className="clock-digital" role="timer" aria-label={label}>
      <div className="clock-digital-time" aria-hidden="true">
        <span>{hour.text}</span>
        <span className="clock-digital-colon">:</span>
        <span>{String(p.minutes).padStart(2, "0")}</span>
        {seconds && <span className="clock-digital-seconds">{String(p.seconds).padStart(2, "0")}</span>}
        {hour.meridiem && <span className="clock-digital-meridiem">{hour.meridiem}</span>}
      </div>
      <div className="clock-digital-date" aria-hidden="true">
        {p.weekday} {p.date}
      </div>
    </div>
  );
}

export function AnalogClock({ widget }: WidgetProps) {
  const seconds = option(widget.options, "seconds", true);
  const now = useServerNow(1000);
  const p = clockParts(now, useZone(widget));
  const hand = (turns: number, length: number, width: number, colour: string) => {
    const a = turns * 2 * Math.PI;
    return (
      <line
        x1={50 - Math.sin(a) * length * 0.16}
        y1={50 + Math.cos(a) * length * 0.16}
        x2={50 + Math.sin(a) * length}
        y2={50 - Math.cos(a) * length}
        stroke={colour}
        strokeWidth={width}
        strokeLinecap="round"
      />
    );
  };
  const minuteTurns = (p.minutes + p.seconds / 60) / 60;
  return (
    <div className="clock-analog">
      <svg viewBox="0 0 100 100" role="img" aria-label={`${p.hours}:${String(p.minutes).padStart(2, "0")}`}>
        <circle cx="50" cy="50" r="47" fill="none" stroke="var(--line-strong)" strokeWidth="1" />
        {Array.from({ length: 60 }, (_, i) => {
          const a = (i / 60) * 2 * Math.PI;
          const major = i % 5 === 0;
          const inner = major ? 38 : 42;
          return (
            <line
              key={i}
              x1={50 + Math.sin(a) * inner}
              y1={50 - Math.cos(a) * inner}
              x2={50 + Math.sin(a) * 45}
              y2={50 - Math.cos(a) * 45}
              stroke={major ? "var(--ink)" : "var(--faint)"}
              strokeWidth={major ? 1.6 : 0.6}
            />
          );
        })}
        {hand(((p.hours % 12) + minuteTurns) / 12, 25, 3.2, "var(--ink)")}
        {hand(minuteTurns, 36, 2.2, "var(--ink)")}
        {seconds && hand(p.seconds / 60, 40, 0.9, "var(--accent)")}
        <circle cx="50" cy="50" r="2.2" fill="var(--accent)" />
      </svg>
    </div>
  );
}

/** Letters of the word clock, 11 per row; words are [row, first column, text]. */
const WORD_GRID = [
  "ITLISASAMPM",
  "ACQUARTERDC",
  "TWENTYFIVEX",
  "HALFSTENFTO",
  "PASTERUNINE",
  "ONESIXTHREE",
  "FOURFIVETWO",
  "EIGHTELEVEN",
  "SEVENTWELVE",
  "TENSEOCLOCK",
] as const;

const WORDS: Readonly<Record<string, readonly [number, number, number]>> = {
  it: [0, 0, 2],
  is: [0, 3, 2],
  quarter: [1, 2, 7],
  twenty: [2, 0, 6],
  five: [2, 6, 4],
  half: [3, 0, 4],
  ten: [3, 5, 3],
  to: [3, 9, 2],
  past: [4, 0, 4],
  "h-nine": [4, 7, 4],
  "h-one": [5, 0, 3],
  "h-six": [5, 3, 3],
  "h-three": [5, 6, 5],
  "h-four": [6, 0, 4],
  "h-five": [6, 4, 4],
  "h-two": [6, 8, 3],
  "h-eight": [7, 0, 5],
  "h-eleven": [7, 5, 6],
  "h-seven": [8, 0, 5],
  "h-twelve": [8, 5, 6],
  "h-ten": [9, 0, 3],
  oclock: [9, 5, 6],
};

export function WordClock({ widget }: WidgetProps) {
  const now = useServerNow(10_000);
  const p = clockParts(now, useZone(widget));
  const lit = new Set<string>();
  for (const word of clockWords(p.hours, p.minutes)) {
    const place = WORDS[word];
    if (!place) continue;
    const [row, col, len] = place;
    for (let i = 0; i < len; i += 1) lit.add(`${row}:${col + i}`);
  }
  const sentence = clockWords(p.hours, p.minutes)
    .map((w) => w.replace("h-", "").replace("oclock", "o'clock"))
    .join(" ");
  return (
    <div className="clock-word" role="timer" aria-label={sentence}>
      {WORD_GRID.flatMap((row, r) =>
        Array.from(row).map((letter, c) => (
          <span key={`${r}-${c}`} aria-hidden="true" data-lit={lit.has(`${r}:${c}`)}>
            {letter}
          </span>
        )),
      )}
    </div>
  );
}

function offsetLabel(minutes: number): string {
  if (minutes === 0) return "same time";
  const sign = minutes > 0 ? "+" : "−";
  const abs = Math.abs(minutes);
  const h = Math.floor(abs / 60);
  const m = abs % 60;
  return `${sign}${h}${m ? `:${String(m).padStart(2, "0")}` : ""} h`;
}

export function WorldClocks({ widget, state }: WidgetProps) {
  const env = useEnv();
  const now = useServerNow(5000);
  const cities = worldCities(state, stringList(widget.options, "zones"), env.zone);
  if (cities.length === 0) return <p className="w-empty">Add cities in the World clocks app, or zones in this widget.</p>;
  const home = env.zone ?? "UTC";
  const homeOffset = zoneOffsetMinutes(now, home);
  const homeDay = clockParts(now, home).weekday;
  return (
    <div className="world">
      {cities.slice(0, 6).map((city) => {
        const p = clockParts(now, city.zone);
        const hour = hourText(p.hours, env.hourFormat);
        const diff = zoneOffsetMinutes(now, city.zone) - homeOffset;
        const day = p.weekday === homeDay ? "" : `${p.weekday.slice(0, 3)} · `;
        return (
          <div key={`${city.label}-${city.zone}`} className="world-row" data-home={city.home}>
            <span className="world-city">{city.label}</span>
            <span className="world-time">
              {hour.text}:{String(p.minutes).padStart(2, "0")}
              {hour.meridiem && <span className="w-dim"> {hour.meridiem}</span>}
            </span>
            <span className="world-note">{city.home ? "Here" : `${day}${offsetLabel(diff)}`}</span>
          </div>
        );
      })}
    </div>
  );
}
