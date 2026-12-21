/** Weather: now, the next hours as a chart, and the coming days. */

import { useId } from "react";
import { weatherView, type WeatherHour } from "../adapters";
import { WeatherIcon } from "./icons";
import { option, useEnv, useServerNow, type WidgetProps } from "./context";
import { useSize } from "./useSize";

function round(value: number | null): string {
  return value === null ? "--" : String(Math.round(value));
}

export function WeatherNow({ state }: WidgetProps) {
  const view = weatherView(state);
  if (!view?.now) return <p className="w-empty">Waiting for the forecast</p>;
  const now = view.now;
  return (
    <div className="wx-now">
      <WeatherIcon sky={now.sky} day={now.day} className="wx-now-icon" />
      <div className="wx-now-main">
        <div className="wx-now-temp">
          {round(now.temperature)}
          <span className="wx-now-unit">{view.unit}</span>
        </div>
        <div className="wx-now-cond">{now.condition ?? "--"}</div>
        <div className="wx-now-feels">
          Feels like {round(now.feelsLike)}° {view.location && <span className="w-faint">· {view.location}</span>}
        </div>
      </div>
      <div className="wx-now-facts">
        <span>
          Wind <b>{now.wind ?? "--"}</b> {now.windFrom}
        </span>
        {now.gust && (
          <span>
            Gusts <b>{now.gust}</b>
          </span>
        )}
        <span>
          Humidity <b>{now.humidity === null ? "--" : `${Math.round(now.humidity)}%`}</b>
        </span>
      </div>
    </div>
  );
}

function hourLabel(iso: string, zone: string | null, format: 12 | 24): string {
  const options: Intl.DateTimeFormatOptions = { hour: "numeric", hourCycle: format === 24 ? "h23" : "h12" };
  if (zone) options.timeZone = zone;
  try {
    return new Intl.DateTimeFormat("en-GB", options).format(new Date(iso)).replace(" ", "");
  } catch {
    return iso.slice(11, 13);
  }
}

/** Temperature line over rain-chance bars for the next hours. */
export function WeatherHourly({ widget, state }: WidgetProps) {
  const env = useEnv();
  const now = useServerNow(60_000);
  const gradient = useId();
  const [ref, size] = useSize();
  const view = weatherView(state);
  const hours = option(widget.options, "hours", 24);
  const start = now - 3_600_000;
  const points: WeatherHour[] = (view?.hourly ?? []).filter((h) => Date.parse(h.time) >= start).slice(0, Math.max(6, Math.min(48, hours)));
  if (!view || points.length < 2) return <p className="w-empty">Waiting for the forecast</p>;
  const { width, height } = size;
  const text = Math.round(Math.max(12, Math.min(21, height * 0.08)));
  const axis = text * 1.4;
  const rainH = Math.max(6, height * 0.17);
  const plotBottom = height - axis - rainH - 5;
  const top = Math.min(text * 1.5, plotBottom);
  const left = Math.min(width / 5, text * 3.6);
  const right = width - 8;
  const x = (i: number) => left + i * (right - left) / (points.length - 1);
  const runs: { i: number; value: number }[][] = [];
  points.forEach(({ temperature }, i) => {
    if (temperature === null) return;
    if (i === 0 || points[i - 1]?.temperature === null) runs.push([]);
    runs.at(-1)?.push({ i, value: temperature });
  });
  const temps = runs.flat().map(({ value }) => value);
  const lo = Math.min(...temps);
  const hi = Math.max(...temps);
  const mid = (lo + hi) / 2;
  const span = Math.max(4, hi - lo);
  const y = (t: number) => top + (0.5 - (t - mid) / (span * 1.1)) * (plotBottom - top);
  const spacing = (right - left) / (points.length - 1);
  const every = [1, 2, 3, 4, 6, 8, 12, 24].find((step) => step * spacing >= text * 4) ?? points.length;
  const barW = Math.min(16, Math.max(2, spacing * 0.6));
  const range = temps.length ? `${round(lo)} to ${round(hi)}${view.unit}` : "--";
  return (
    <div ref={ref} className="w-fill">
      {width > 0 && (
        <svg className="w-svg" width={width} height={height} role="img" aria-label={`Temperature ${range} and chance of rain over the next ${points.length} hours`}>
          <defs>
            <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor="var(--accent)" stopOpacity="0.22" />
              <stop offset="1" stopColor="var(--accent)" stopOpacity="0" />
            </linearGradient>
          </defs>
          <text className="chart-value" x={0} y={text} fontSize={text}>{temps.length ? view.unit : "--"}</text>
          <text className="chart-rain" x={0} y={height - axis} fontSize={text * 0.85}>Rain %</text>
          <line className="chart-grid" x1={left} x2={right} y1={plotBottom} y2={plotBottom} />
          {runs.map((run) => {
            const first = run.at(0);
            const last = run.at(-1);
            if (!first || !last) return null;
            if (run.length === 1) return <circle key={first.i} cx={x(first.i)} cy={y(first.value)} r="2.5" fill="var(--accent)" />;
            const line = run.map(({ i, value }) => `${x(i).toFixed(1)},${y(value).toFixed(1)}`).join(" L");
            return (
              <g key={first.i}>
                <path d={`M${line} L${x(last.i)},${plotBottom} L${x(first.i)},${plotBottom}Z`} fill={`url(#${gradient})`} />
                <path className="chart-line" d={`M${line}`} />
              </g>
            );
          })}
          {points.map((p, i) => {
            const h = p.rain === null ? null : (p.rain / 100) * rainH;
            return (
              <g key={p.time}>
                {h !== null && (
                  <rect className="chart-rain" x={x(i) - barW / 2} y={height - axis - h} width={barW} height={h} rx="1">
                    <title>{`Rain ${p.rain}%`}</title>
                  </rect>
                )}
                {i % every === 0 && (
                  <g textAnchor={x(i) > width - text * 1.5 ? "end" : "middle"}>
                    {p.temperature !== null && <circle cx={x(i)} cy={y(p.temperature)} r="2.5" fill="var(--panel)" stroke="var(--accent)" strokeWidth="1.5" />}
                    <text className="chart-value" fontSize={text} x={x(i)} y={p.temperature === null ? text : y(p.temperature) - text * 0.5}>
                      {p.temperature === null ? "--" : `${round(p.temperature)}°`}
                    </text>
                    <text className="chart-axis" fontSize={text * 0.9} x={x(i)} y={height - 2}>
                      {i === 0 && Date.parse(p.time) <= now ? "Now" : hourLabel(p.time, env.zone, env.hourFormat)}
                    </text>
                  </g>
                )}
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}

function dayName(date: string, index: number): string {
  if (index === 0) return "Today";
  const d = new Date(`${date}T12:00:00Z`);
  return d.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
}

export function WeatherDays({ widget, state }: WidgetProps) {
  const view = weatherView(state);
  const count = option(widget.options, "days", 5);
  if (!view || view.daily.length === 0) return <p className="w-empty">Waiting for the forecast</p>;
  return (
    <div className="wx-days">
      {view.daily.slice(0, Math.max(1, Math.min(7, count))).map((day, i) => (
        <div key={day.date} className="wx-day">
          <span className="wx-day-name">{dayName(day.date, i)}</span>
          <WeatherIcon sky={day.sky} day className="wx-day-icon" />
          <span className="wx-day-temps">
            <span>{day.high === null ? "--" : `${round(day.high)}°`}</span>
            <span className="wx-day-low">{day.low === null ? "--" : `${round(day.low)}°`}</span>
          </span>
          <span className="wx-day-rain">{day.rain !== null && day.rain >= 20 ? `${Math.round(day.rain)}%` : ""}</span>
        </div>
      ))}
    </div>
  );
}
