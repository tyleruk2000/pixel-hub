/** Sun and moon, tiles, system health, a value, a note and a timer with actions. */

import { useEffect, useRef, useState } from "react";
import {
  age,
  clockParts,
  duration,
  hourText,
  sunMoonView,
  systemView,
  tilesView,
  timerRemaining,
  timerView,
  valueAt,
} from "../adapters";
import { MoonDisc } from "./icons";
import { option, useEnv, useServerNow, type WidgetProps } from "./context";

function Sparkline({ values }: { readonly values: readonly number[] }) {
  if (values.length < 2) return null;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const d = values.map((v, i) => `${i === 0 ? "M" : "L"}${((i / (values.length - 1)) * 100).toFixed(2)},${(28 - ((v - lo) / span) * 26).toFixed(2)}`).join("");
  return (
    <svg className="spark" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

function timeText(iso: string | null, zone: string | null, format: 12 | 24): string {
  if (!iso) return "--";
  const p = clockParts(Date.parse(iso), zone);
  const h = hourText(p.hours, format);
  return `${h.text}:${String(p.minutes).padStart(2, "0")}${h.meridiem ?? ""}`;
}

export function SunMoon({ state }: WidgetProps) {
  const env = useEnv();
  const now = useServerNow(60_000);
  const view = sunMoonView(state);
  if (!view) return <p className="w-empty">Set your location in Settings to see the sun and moon.</p>;
  const rise = view.sunrise ? Date.parse(view.sunrise) : null;
  const set = view.sunset ? Date.parse(view.sunset) : null;
  const progress = rise !== null && set !== null ? Math.max(0, Math.min(1, (now - rise) / (set - rise))) : null;
  const up = progress !== null && progress > 0 && progress < 1;
  const angle = Math.PI * (1 - (progress ?? 0));
  const sx = 50 + Math.cos(angle) * 42;
  const sy = 46 - Math.sin(angle) * 38;
  const hours = view.dayLengthS === null ? null : view.dayLengthS / 3600;
  const waxing = view.ageDays !== null ? view.ageDays < 14.77 : true;
  return (
    <div className="sun">
      <svg className="w-svg sun-arc" viewBox="0 0 100 50" preserveAspectRatio="xMidYMax meet" aria-hidden="true">
        <line x1="2" x2="98" y1="46" y2="46" stroke="var(--line-strong)" strokeWidth="0.6" />
        <path d="M8 46 A42 38 0 0 1 92 46" fill="none" stroke="var(--line-strong)" strokeWidth="0.6" strokeDasharray="1.2 1.6" />
        {up && (
          <path d={`M8 46 A42 38 0 0 1 ${sx.toFixed(2)} ${sy.toFixed(2)}`} fill="none" stroke="var(--accent)" strokeWidth="1.1" />
        )}
        <circle cx={up ? sx : progress === 1 ? 92 : 8} cy={up ? sy : 46} r="3" fill={up ? "var(--accent)" : "var(--panel)"} stroke="var(--accent)" strokeWidth="0.8" />
      </svg>
      <div className="sun-facts">
        <div>
          <span>Sunrise</span>
          <b>{timeText(view.sunrise, env.zone, env.hourFormat)}</b>
        </div>
        <div>
          <span>Daylight</span>
          <b>{hours === null ? "--" : `${Math.floor(hours)}h ${String(Math.round((hours % 1) * 60)).padStart(2, "0")}`}</b>
        </div>
        <div>
          <span>Sunset</span>
          <b>{timeText(view.sunset, env.zone, env.hourFormat)}</b>
        </div>
        {view.illumination !== null && (
          <div className="sun-moon-row" title={view.phase ?? undefined}>
            <MoonDisc illumination={view.illumination} waxing={waxing} size={34} />
            <div>
              <span>{view.phase}</span>
              <b>{Math.round(view.illumination * 100)}%</b>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export function Tiles({ widget, state }: WidgetProps) {
  const pages = tilesView(state);
  const pageIndex = option(widget.options, "page", 0);
  const page = pages[pageIndex] ?? pages[0];
  if (!page || page.tiles.length === 0) return <p className="w-empty">Add tiles in the Tiles app: Home Assistant, MQTT or pushed values.</p>;
  return (
    <div className="tiles">
      {page.tiles.slice(0, 12).map((tile, i) => (
        <div key={`${tile.label}-${i}`} className="tiles-cell" data-level={tile.level}>
          <span className="tiles-label">
            {tile.kind === "indicator" && <span className="lamp" data-on={tile.on === true} data-level={tile.level} />}
            {tile.label}
          </span>
          <span className="tiles-value">
            {tile.text || "--"}
            {tile.unit && tile.text && <span className="tiles-unit">{tile.unit}</span>}
          </span>
          {tile.kind === "gauge" && tile.fraction !== null && (
            <span className="bar" data-level={tile.level}>
              <i style={{ width: `${Math.round(tile.fraction * 100)}%` }} />
            </span>
          )}
          {tile.kind === "sparkline" && <Sparkline values={tile.history} />}
        </div>
      ))}
    </div>
  );
}

function percent(value: number | null): string {
  return value === null ? "--" : `${Math.round(value * 100)}%`;
}

export function SystemHealth({ state }: WidgetProps) {
  const view = systemView(state);
  if (!view) return <p className="w-empty">Waiting for PixelHub</p>;
  const level = (v: number | null) => (v === null ? "none" : v > 0.9 ? "alert" : v > 0.75 ? "caution" : "none");
  const cpu = view.cpu === null ? null : view.cpu / 100;
  const items: { label: string; value: number | null; text: string }[] = [
    { label: "CPU", value: cpu, text: percent(cpu) },
    { label: "Memory", value: view.memoryUsed, text: percent(view.memoryUsed) },
    { label: "Disk", value: view.diskUsed, text: percent(view.diskUsed) },
  ];
  return (
    <div className="sys">
      {items.map((item) => (
        <div key={item.label} className="sys-item">
          <span className="w-label">{item.label}</span>
          <b>{item.text}</b>
          <span className="bar" data-level={level(item.value)}>
            <i style={{ width: `${Math.round((item.value ?? 0) * 100)}%` }} />
          </span>
        </div>
      ))}
      <div className="sys-item">
        <span className="w-label">Up</span>
        <b>{view.uptimeS === null ? "--" : age(view.uptimeS)}</b>
        <span className="w-label">{view.temperature === null ? `${view.appsRunning ?? "--"} apps running` : `${Math.round(view.temperature)}°C`}</span>
      </div>
    </div>
  );
}

function formatValue(value: unknown, decimals: number): string {
  if (typeof value === "number") return value.toFixed(Math.max(0, Math.min(4, decimals)));
  if (typeof value === "string") return value;
  if (typeof value === "boolean") return value ? "On" : "Off";
  return "--";
}

/** One value from any app's state, with a sparkline of what this screen has seen. */
export function Value({ widget, state }: WidgetProps) {
  const path = option(widget.options, "path", "");
  const unit = option(widget.options, "unit", "");
  const label = option(widget.options, "label", "");
  const decimals = option(widget.options, "decimals", 0);
  const value = path ? valueAt(state, path) : undefined;
  const [history, setHistory] = useState<number[]>([]);
  const last = useRef<unknown>(undefined);
  useEffect(() => {
    if (typeof value !== "number" || value === last.current) return;
    last.current = value;
    setHistory((old) => [...old.slice(-59), value]);
  }, [value]);
  if (!path) return <p className="w-empty">Choose a value in the widget settings.</p>;
  return (
    <div className="value">
      {label && <span className="w-label">{label}</span>}
      <div className="value-reading">
        {formatValue(value, decimals)}
        {unit && value !== undefined && <span className="value-unit">{unit}</span>}
      </div>
      <Sparkline values={history} />
    </div>
  );
}

export function Note({ widget }: WidgetProps) {
  const text = option(widget.options, "text", "");
  const size = option(widget.options, "size", "normal");
  if (!text) return <p className="w-empty">Write the note in the widget settings.</p>;
  return (
    <p className="note" data-size={size}>
      {text}
    </p>
  );
}

const TIMER_ACTIONS: readonly { id: string; label: string; when: string }[] = [
  { id: "start", label: "Start", when: "can_start" },
  { id: "pause", label: "Pause", when: "can_pause" },
  { id: "reset", label: "Reset", when: "can_reset" },
  { id: "next", label: "Skip", when: "can_skip" },
];

export function Timer({ widget, state }: WidgetProps) {
  const env = useEnv();
  const now = useServerNow(500);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const view = timerView(state);
  if (!view) return <p className="w-empty">Waiting for the timer</p>;
  const remaining = timerRemaining(view, now);
  const fraction = view.lengthS > 0 ? remaining / view.lengthS : 0;
  const r = 44;
  const circumference = 2 * Math.PI * r;
  const stateObj = typeof state === "object" && state !== null ? (state as Record<string, unknown>) : {};
  const run = (action: string) => {
    if (!env.runAction || !widget.app) return;
    setBusy(action);
    setProblem(null);
    env.runAction(widget.app, action).then(
      () => {
        setBusy(null);
      },
      (error: unknown) => {
        setBusy(null);
        setProblem(error instanceof Error ? error.message : "That did not work");
      },
    );
  };
  const status = { running: "Running", paused: "Paused", stopped: "Ready", finished: "Done" }[view.status] ?? view.status;
  return (
    <div className="timer">
      <div className="timer-face">
        <svg viewBox="0 0 100 100" aria-hidden="true">
          <circle cx="50" cy="50" r={r} fill="none" stroke="var(--line)" strokeWidth="3" />
          <circle
            cx="50"
            cy="50"
            r={r}
            fill="none"
            stroke={view.status === "running" ? "var(--accent)" : "var(--faint)"}
            strokeWidth="3"
            strokeDasharray={`${(circumference * fraction).toFixed(2)} ${circumference.toFixed(2)}`}
            transform="rotate(-90 50 50)"
            strokeLinecap="round"
          />
        </svg>
        <div className="timer-time" role="timer" aria-label={`${duration(remaining)} ${status}`}>
          {duration(remaining)}
          <span className="timer-status">{problem ?? status}</span>
        </div>
      </div>
      {env.runAction && (
        <div className="timer-actions">
          {TIMER_ACTIONS.filter((a) => stateObj[a.when] === true).map((a) => (
            <button key={a.id} type="button" className="dash-button" data-variant={a.id === "start" ? "primary" : undefined} disabled={busy !== null} onClick={() => {
              run(a.id);
            }}>
              {a.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
