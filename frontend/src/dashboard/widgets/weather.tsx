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
  const left = 4;
  const right = 6;
  const top = Math.max(18, height * 0.1);
  const axis = Math.max(16, height * 0.075);
  const rainH = Math.max(10, (height - top - axis) * 0.22);
  const plotBottom = height - axis - rainH - 6;
  const temps = points.map((p) => p.temperature ?? NaN).filter(Number.isFinite);
  const lo = Math.min(...temps);
  const hi = Math.max(...temps);
  const span = Math.max(4, hi - lo);
  const x = (i: number) => left + (i / (points.length - 1)) * (width - left - right);
  const y = (t: number) => top + (1 - (t - (lo - span * 0.1)) / (span * 1.2)) * (plotBottom - top);
  const line = points
    .map((p, i) => (p.temperature === null ? null : `${x(i).toFixed(1)},${y(p.temperature).toFixed(1)}`))
    .filter(Boolean)
    .join(" L");
  const every = width / points.length < 22 ? 6 : 3;
  const text = Math.round(Math.max(11, Math.min(20, height * 0.055)));
  const barW = Math.max(2, ((width - left - right) / points.length) * 0.55);
  return (
    <div ref={ref} className="w-fill">
      {width > 0 && (
        <svg className="w-svg" width={width} height={height} role="img" aria-label={`Temperature ${round(lo)} to ${round(hi)}${view.unit} over the next ${points.length} hours`}>
          <defs>
            <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor="var(--accent)" stopOpacity="0.22" />
              <stop offset="1" stopColor="var(--accent)" stopOpacity="0" />
            </linearGradient>
          </defs>
          <line className="chart-grid" x1={left} x2={width - right} y1={plotBottom} y2={plotBottom} />
          <path d={`M${line} L${x(points.length - 1)},${plotBottom} L${x(0)},${plotBottom}Z`} fill={`url(#${gradient})`} />
          <path className="chart-line" d={`M${line}`} />
          {points.map((p, i) => {
            const rain = p.rain ?? 0;
            const h = (rain / 100) * rainH;
            return <rect key={`r${p.time}`} className="chart-rain" x={x(i) - barW / 2} y={height - axis - h} width={barW} height={h} rx="1" />;
          })}
          {points.map((p, i) =>
            i % every === 0 && p.temperature !== null ? (
              <g key={`t${p.time}`}>
                <circle cx={x(i)} cy={y(p.temperature)} r="2.4" fill="var(--panel)" stroke="var(--accent)" strokeWidth="1.5" />
                <text className="chart-value" fontSize={text} x={x(i)} y={y(p.temperature) - text * 0.6} textAnchor={i === 0 ? "start" : "middle"}>
                  {round(p.temperature)}°
                </text>
                <text className="chart-axis" fontSize={text * 0.9} x={x(i)} y={height - 2} textAnchor={i === 0 ? "start" : "middle"}>
                  {i === 0 ? "Now" : hourLabel(p.time, env.zone, env.hourFormat)}
                </text>
              </g>
            ) : null,
          )}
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
            {round(day.high)}°<span className="wx-day-low">{round(day.low)}°</span>
          </span>
          <span className="wx-day-rain">{day.rain !== null && day.rain >= 20 ? `${Math.round(day.rain)}%` : ""}</span>
        </div>
      ))}
    </div>
  );
}
