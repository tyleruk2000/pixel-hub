/** Native numeric and tabular displays for arbitrary app state paths. */

import { chartData, fractionAt, listData, meterData, type DataRow } from "../genericAdapters";
import type { Options } from "../model";
import { option, type WidgetProps } from "./context";
import "./generic.css";

function reading(value: number | string | boolean | null, decimals = 2, unit = ""): string {
  if (value === null) return "--";
  if (typeof value !== "number") return String(value);
  const number = Math.abs(value) >= 1e9
    ? value.toExponential(decimals)
    : value.toLocaleString(undefined, { maximumFractionDigits: decimals });
  return unit ? `${number} ${unit}` : number;
}

function precision(options: Options): number {
  const value = option(options, "decimals", 2);
  return Number.isFinite(value) ? Math.max(0, Math.min(4, Math.trunc(value))) : 2;
}

function empty() {
  return <div className="w-empty" aria-label="No reading">--</div>;
}

export function Meter({ widget, state }: WidgetProps) {
  const { options, type } = widget;
  const data = meterData(state, options);
  if (!data) return empty();
  const ring = type === "gauge";
  const label = option(options, "label", "").slice(0, 120).trim();
  const unit = option(options, "unit", "").slice(0, 24).trim();
  const decimals = precision(options);
  const value = reading(data.value, decimals, unit);
  return (
    <div
      className="w-generic-meter"
      data-view={ring ? "ring" : "bar"}
      role={ring ? "meter" : "progressbar"}
      aria-label={label || widget.title || (ring ? "Gauge" : "Progress")}
      aria-valuenow={Math.max(data.min, Math.min(data.max, data.value))}
      aria-valuemin={data.min}
      aria-valuemax={data.max}
      aria-valuetext={value}
    >
      <div className="w-generic-meter-body" aria-hidden="true">
        {ring && (
          <svg className="w-generic-ring" viewBox="0 0 120 120">
            <circle className="w-generic-ring-track" cx="60" cy="60" r="54" />
            {data.fraction > 0 && (
              <circle
                className="w-generic-ring-reading"
                cx="60"
                cy="60"
                r="54"
                pathLength="100"
                strokeDasharray={`${data.fraction * 100} 100`}
                transform="rotate(-90 60 60)"
              />
            )}
          </svg>
        )}
        <div className="w-generic-reading">
          <strong>{reading(data.value, decimals)}</strong>
          {unit && <span>{unit}</span>}
          {label && <span>{label}</span>}
        </div>
      </div>
      {!ring && (
        <div className="w-generic-progress" aria-hidden="true">
          <span style={{ width: `${data.fraction * 100}%` }} />
        </div>
      )}
      <div className="w-generic-range" aria-hidden="true"><span>{reading(data.min, decimals)}</span><span>{reading(data.max, decimals)}</span></div>
    </div>
  );
}

function Status({ status }: { readonly status: DataRow["status"] }) {
  return status ? <span className="w-generic-status" data-tone={status.tone}>{status.text}</span> : <span>--</span>;
}

export function DataList({ widget, state }: WidgetProps) {
  const { options } = widget;
  const rows = listData(state, options);
  if (!rows.length) return empty();
  const view = option(options, "view", "table");
  const hasValue = Boolean(option(options, "value_path", "").trim());
  const hasStatus = Boolean(option(options, "status_path", "").trim());
  const label = widget.title || "App data";
  const unit = option(options, "unit", "").slice(0, 24).trim();
  const decimals = precision(options);
  return (
    <div className="w-generic-data">
      {view === "list" ? (
        <ul className="w-generic-list" aria-label={label}>
          {rows.map((row) => (
            <li key={row.index}>
              <span>{reading(row.label)}</span>
              {hasValue && <strong>{reading(row.value, decimals, unit)}</strong>}
              {hasStatus && <Status status={row.status} />}
            </li>
          ))}
        </ul>
      ) : (
        <table aria-label={label}>
          <thead><tr><th scope="col">Item</th>{hasValue && <th scope="col">Value</th>}{hasStatus && <th scope="col">Status</th>}</tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.index}>
                <th scope="row">{reading(row.label)}</th>
                {hasValue && <td>{reading(row.value, decimals, unit)}</td>}
                {hasStatus && <td><Status status={row.status} /></td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

const PLOT_WIDTH = 240;
const PLOT_HEIGHT = 100;
const PLOT_TOP = 4;
const PLOT_BOTTOM = 96;
const PLOT_PAD_X = 4;
type Point = { readonly x: number; readonly y: number };

function lineSections(points: readonly (Point | null)[]): Point[][] {
  const sections: Point[][] = [];
  let line: Point[] = [];
  for (const point of points) {
    if (point) {
      if (line.length === 0) sections.push(line);
      line.push(point);
    } else {
      line = [];
    }
  }
  return sections;
}

function LinePlot({ points, area }: { readonly points: readonly (Point | null)[]; readonly area: boolean }) {
  return lineSections(points).map((line) => {
    const first = line[0];
    const last = line.at(-1);
    if (!first || !last) return null;
    if (line.length === 1) return <circle key={first.x} cx={first.x} cy={first.y} r="2" className="w-generic-point" />;
    const move = line.map(({ x, y }) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
    return (
      <g key={first.x}>
        {area && <polygon className="w-generic-area" points={`${first.x},${PLOT_BOTTOM} ${move} ${last.x},${PLOT_BOTTOM}`} />}
        <polyline className="w-generic-line" points={move} vectorEffect="non-scaling-stroke" />
      </g>
    );
  });
}

export function DataChart({ widget, state }: WidgetProps) {
  const { options } = widget;
  const data = chartData(state, options);
  if (!data) return empty();
  const label = option(options, "label", "").slice(0, 120).trim();
  const unit = option(options, "unit", "").slice(0, 24).trim();
  const decimals = precision(options);
  const bar = options.view === "bar";
  const plotY = (value: number) => PLOT_BOTTOM - fractionAt(value, data.min, data.max) * (PLOT_BOTTOM - PLOT_TOP);
  const baseline = data.min === data.max ? PLOT_BOTTOM : plotY(0);
  const usableWidth = PLOT_WIDTH - PLOT_PAD_X * 2;
  const slot = usableWidth / (bar ? data.values.length : Math.max(1, data.values.length - 1));
  const points = data.values.map((value, index) => value === null ? null : {
    x: !bar && data.values.length === 1 ? PLOT_WIDTH / 2 : PLOT_PAD_X + (index + (bar ? 0.5 : 0)) * slot,
    y: plotY(value),
  });
  const barWidth = Math.min(slot * 0.72, 54);
  const latest = reading(data.latest, decimals, unit);
  return (
    <div className="w-generic-chart">
      <div className="w-generic-chart-context">
        {label && <span>{label}</span>}
        <strong aria-label={`Latest reading ${data.latest === null ? "unavailable" : latest}`}>{latest}</strong>
      </div>
      <svg
        viewBox={`0 0 ${PLOT_WIDTH} ${PLOT_HEIGHT}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`${label || widget.title || "Chart"}, ${data.count} ${data.count === 1 ? "reading" : "readings"}, scale ${reading(data.min, decimals, unit)} to ${reading(data.max, decimals, unit)}`}
      >
        {[PLOT_TOP, (PLOT_TOP + PLOT_BOTTOM) / 2, PLOT_BOTTOM].map((y) => (
          <line key={y} className="w-generic-gridline" x1="0" x2={PLOT_WIDTH} y1={y} y2={y} vectorEffect="non-scaling-stroke" />
        ))}
        {bar ? points.map((point, index) => point && (
          <rect key={index} className="w-generic-bar" x={point.x - barWidth / 2} y={Math.min(point.y, baseline)} width={barWidth} height={Math.abs(baseline - point.y)} />
        )) : <LinePlot points={points} area={options.view === "area"} />}
      </svg>
      <div className="w-generic-range" aria-hidden="true"><span>{reading(data.min, decimals, unit)}</span><span>{reading(data.max, decimals, unit)}</span></div>
    </div>
  );
}
