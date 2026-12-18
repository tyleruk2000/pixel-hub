/** Native instruments for the built-in aviation, transport, radio and racing apps. */
import { useState, type CSSProperties, type ReactNode } from "react";
import { clockParts, hourText } from "../adapters";
import {
  aircraftView, airportView, aprsView, countdownParts, f1View, hfView, iracingView,
  meshtasticView, polarPoint, railView, satelliteView, tflView,
  type AirportSource, type ReadoutTone,
} from "../richAdapters";
import { option, useEnv, useServerNow, type WidgetProps } from "./context";
import "./rich.css";

const DASH = "--";
const COUNTDOWN_UNITS = ["Days", "Hours", "Minutes", "Seconds"] as const;

function reading(value: number | null, decimals = 0, unit = "") {
  if (value === null) return DASH;
  return value.toLocaleString("en-GB", { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) + unit;
}

function pad(value: number) {
  return String(value).padStart(2, "0");
}

function timeText(hour: number, minute: number, format: 12 | 24) {
  const { text, meridiem } = hourText(hour, format);
  return `${text}:${pad(minute)}${meridiem ?? ""}`;
}

function clockText(at: number | null, zone: string | null, format: 12 | 24) {
  if (at === null) return DASH;
  const parts = clockParts(at, zone);
  return timeText(parts.hours, parts.minutes, format);
}

/** The airport feed gives each time with local clock digits and its UTC offset. */
function airportClock(iso: string | null, format: 12 | 24) {
  return iso === null ? DASH : timeText(Number(iso.slice(11, 13)), Number(iso.slice(14, 16)), format);
}

function elapsedTime(seconds: number | null) {
  if (seconds === null) return DASH;
  const ms = Math.round(seconds * 1000);
  return `${Math.floor(ms / 60_000)}:${(ms % 60_000 / 1000).toFixed(3).padStart(6, "0")}`;
}

function Empty({ children = "Waiting for app data" }: { readonly children?: ReactNode }) {
  return <p className="w-empty">{children}</p>;
}

function ContextLine({ name, detail }: { readonly name: ReactNode; readonly detail?: ReactNode }) {
  return <div className="w-rich-context">
    <strong className="w-ellipsis">{name}</strong>
    {detail ? <span className="w-ellipsis">{detail}</span> : null}
  </div>;
}

function Reading({ label, value, tone }: { readonly label: string; readonly value: ReactNode; readonly tone?: ReadoutTone }) {
  return <div className="w-rich-reading">
    <dt>{label}</dt>
    <dd data-tone={tone} className="w-ellipsis">{value ?? DASH}</dd>
  </div>;
}

function Signal({ label, tone }: { readonly label: string | null; readonly tone: ReadoutTone }) {
  return label === null ? DASH : <span className="w-rich-signal" data-tone={tone}>{label}</span>;
}

interface Column {
  readonly label: string;
  readonly size?: "small" | "wide" | "stretch";
  readonly optional?: boolean;
}

interface Cell {
  readonly value: ReactNode;
  readonly detail?: string | null;
  readonly tone?: ReadoutTone | undefined;
}

function Table({ label, columns, rows, empty }: {
  readonly label: string;
  readonly columns: readonly Column[];
  readonly rows: readonly (readonly Cell[])[];
  readonly empty: string;
}) {
  if (!rows.length) return <Empty>{empty}</Empty>;
  return <div className="w-rich-scroll" role="region" aria-label={label} tabIndex={0}>
    <table className="w-rich-table" aria-label={label}>
      <thead>
        <tr>{columns.map(({ label, size, optional }) => (
          <th key={label} scope="col" data-width={size} data-optional={optional || undefined}>{label}</th>
        ))}</tr>
      </thead>
      <tbody>
        {rows.map((row, index) => <tr key={index}>
          {row.map(({ value, detail, tone }, cellIndex) => (
            <td key={cellIndex} data-optional={columns[cellIndex]?.optional || undefined} data-tone={tone}>
              <span className="w-rich-cell-main">{value ?? DASH}</span>
              {detail ? <small>{detail}</small> : null}
            </td>
          ))}
        </tr>)}
      </tbody>
    </table>
  </div>;
}

function ScopeGrid() {
  return <>
    <circle cx="50" cy="50" r="42" />
    <circle cx="50" cy="50" r="28" />
    <circle cx="50" cy="50" r="14" />
    <path d="M50 8v84M8 50h84M20.3 20.3l59.4 59.4m0-59.4-59.4 59.4" className="w-scope-crosshair" />
    <text x="50" y="5">N</text>
    <text x="96" y="51.5">E</text>
    <text x="50" y="98">S</text>
    <text x="4" y="51.5">W</text>
  </>;
}

type AircraftData = NonNullable<ReturnType<typeof aircraftView>>;
type Sighting = AircraftData["aircraft"][number];

function altitude(plane: Sighting, units: AircraftData["units"]) {
  const feet = plane.altitudeFt;
  if (plane.onGround) return "Ground";
  return units === "metric" && feet !== null ? reading(Math.round(feet * 0.3048 / 10) * 10, 0, " m") : reading(feet, 0, " ft");
}

function airDistance(distanceKm: number | null, units: AircraftData["units"]) {
  if (distanceKm === null) return DASH;
  return units === "metric" ? reading(distanceKm, 1, " km") : reading(distanceKm / 1.852, 1, " nm");
}

/** Original plan views. The source supplies a broad silhouette and ground track, not a heading. */
function PlaneGlyph({ plane }: { readonly plane: Sighting }) {
  const track = plane.track;
  const label = track === null ? "--" : `${String(Math.round(track) % 360).padStart(3, "0")}°`;
  let outline = "M50 19 69 73 50 63 31 73Z";
  let detail = "M50 29V60";
  switch (plane.silhouette) {
    case "airliner":
      outline = "M50 18q-4 1-4 10v13L20 58v5l26-9v15l-10 7v4l14-4 14 4v-4l-10-7V54l26 9v-5L54 41V28q0-9-4-10Z";
      detail = "M50 26v45M25 59l21-11m8 0 21 11M34 48v-4h4v2m24 0v-2h4v4";
      break;
    case "light":
      outline = "M46 26h8l1 12 26 2v8l-26 1-3 20 10 3v4H38v-4l10-3-3-20-26-1v-8l26-2Z";
      detail = "M38 24h24M45 38h10M50 49v20";
      break;
    case "helicopter":
      outline = "M50 23C37 23 36 54 47 58l2 16-7 1v3h16v-3l-7-1 2-16C64 54 63 23 50 23Z";
      detail = "M29 24l42 42m0-42L29 66M39 35v19m22-19v19";
      break;
    case "military":
      outline = "M50 18l6 24 20 22-1 4-19-7 6 16-12-5-12 5 6-16-19 7-1-4 20-22Z";
      detail = "M50 28v40M37 54l7-2m12 0 7 2";
  }
  return <div className="w-plane-block" style={plane.accent ? { "--plane-accent": plane.accent } as CSSProperties : undefined}>
    <svg className="w-plane-glyph" viewBox="0 0 100 100" role="img" aria-label={`Ground track ${label}`}>
      {track !== null && <>
        <circle cx="50" cy="50" r="39" fill="none" stroke="currentColor" opacity="0.55" strokeDasharray="0.8 6.01" strokeWidth="3" />
        <text x="50" y="9" textAnchor="middle" fontSize="10" fill="var(--ink)">N</text>
      </>}
      <g transform={track === null ? undefined : `rotate(${track.toFixed(2)} 50 50)`}>
        <path d={outline} />
        <path d={detail} />
      </g>
    </svg>
    <span aria-hidden="true">Track {label}</span>
  </div>;
}

function AircraftCard({ plane, units }: { readonly plane: Sighting; readonly units: AircraftData["units"] }) {
  const route = plane.route;
  const routeProgress = route?.progress;
  const identity = [plane.airline, plane.type].filter(Boolean).join(" · ");
  return <div className="w-rich w-aircraft-card">
    <div className="w-aircraft-identity">
      <PlaneGlyph plane={plane} />
      <div className="w-aircraft-name">
        <div className="w-rich-kicker">Nearest aircraft</div>
        <strong className="w-rich-hero w-ellipsis">{plane.label ?? DASH}</strong>
        <span className="w-ellipsis">{identity || DASH}</span>
        {route?.from || route?.to ? <div className="w-aircraft-route">{route.from ?? DASH} <span>→</span> {route.to ?? DASH}</div> : null}
      </div>
    </div>
    <dl className="w-rich-readings">
      <Reading label="Altitude" value={altitude(plane, units)} />
      <Reading label="Ground speed" value={reading(plane.speedKt, 0, " kt")} />
      <Reading label="Range" value={airDistance(plane.distanceKm, units)} />
    </dl>
    {plane.status ? <p className="w-rich-note w-aircraft-status w-ellipsis" data-tone={plane.emergency ? "bad" : undefined}>{plane.status}</p> : null}
    {routeProgress !== null && routeProgress !== undefined ? (
      <div className="w-aircraft-progress">
        <div className="w-rich-progress" role="meter" aria-label="Estimated route progress" aria-valuenow={Math.round(routeProgress * 100)} aria-valuemin={0} aria-valuemax={100}>
          <span style={{ width: `${routeProgress * 100}%` }} />
        </div>
        <span className="w-rich-kicker">Route est.</span>
      </div>
    ) : null}
  </div>;
}

function AircraftRadar({ view, range }: { readonly view: AircraftData; readonly range: number }) {
  const nearest = view.aircraft[0];
  const targets = view.aircraft.flatMap((plane) => {
    if (plane.bearing === null || plane.distanceKm === null || plane.distanceKm > range) return [];
    return [{ ...plane, point: polarPoint(plane.bearing, plane.distanceKm / range) }];
  });
  return <div className="w-rich w-radar">
    <svg className="w-scope" role="img" aria-label={`Aircraft radar, ${targets.length} plotted`} viewBox="0 0 100 100">
      <g className="w-scope-grid"><ScopeGrid /></g>
      <circle className="w-scope-centre" cx="50" cy="50" r="1.2" />
      {targets.map((target, index) => {
        const [x, y] = target.point;
        return <g key={index} className="w-radar-target" data-emergency={Boolean(target.emergency)} transform={`translate(${x} ${y})`}>
          {target.track === null ? <circle r="1.65" /> : <path d="M0-2.3 1.65 1.85 0 1-1.65 1.85Z" transform={`rotate(${Math.round(target.track)})`} />}
          <title>{target.label ?? DASH}, {airDistance(target.distanceKm, view.units)}</title>
        </g>;
      })}
    </svg>
    <div className="w-radar-info">
      <div className="w-rich-kicker">{view.range ?? DASH} radius</div>
      <div className="w-radar-count">{targets.length}<span> plotted</span></div>
      {nearest ? <div className="w-radar-nearest">
        <span className="w-rich-kicker">Nearest</span>
        <strong className="w-ellipsis">{nearest.label ?? DASH}</strong>
        <span>{airDistance(nearest.distanceKm, view.units)}</span>
      </div> : null}
    </div>
  </div>;
}

export function Aircraft({ state, widget, meta }: WidgetProps) {
  const { link } = useEnv();
  const view = aircraftView(state);
  const mode = option(widget.options, "view", "card");
  if (meta?.data === "stale" || link === "lost") return <Empty>Aircraft positions are out of date</Empty>;
  if (!view || (view.aircraft.length === 0 && !view.observed)) return <Empty>{view?.problem ?? "Waiting for aircraft positions"}</Empty>;
  if (mode === "radar") return view.rangeKm === null ? <Empty>Radar range unavailable</Empty> : <AircraftRadar view={view} range={view.rangeKm} />;
  const nearest = view.aircraft[0];
  if (!nearest) return <Empty>No aircraft in range</Empty>;
  if (mode !== "list") return <AircraftCard plane={nearest} units={view.units} />;
  return <div className="w-rich">
    <ContextLine name="Aircraft in range" detail={view.range} />
    <Table label="Nearby aircraft" empty="No aircraft in range" columns={[
      { label: "Aircraft", size: "stretch" }, { label: "Altitude", size: "wide" },
      { label: "Speed", size: "wide", optional: true }, { label: "Range", size: "wide" },
    ]} rows={view.aircraft.slice(0, 12).map((plane) => [
      { value: plane.label, detail: plane.type, tone: plane.emergency ? "bad" : undefined },
      { value: altitude(plane, view.units) }, { value: reading(plane.speedKt, 0, " kt") },
      { value: airDistance(plane.distanceKm, view.units) },
    ])} />
  </div>;
}

type AirportData = NonNullable<ReturnType<typeof airportView>>;
type Direction = "arrivals" | "departures";

function AirportLane({ view, direction, active }: {
  readonly view: AirportData;
  readonly direction: Direction;
  readonly active: boolean;
}) {
  const { hourFormat } = useEnv();
  const observed = view.kind === "live";
  const label = direction === "arrivals" ? "Arrivals" : "Departures";
  return <div className="w-airport-lane" data-active={active}>
    <h3>{label}</h3>
    <Table label={label} empty={`No ${direction} in this feed`} columns={[
      { label: "Flight", size: "stretch" },
      { label: direction === "arrivals" ? "From" : "To", size: "small", optional: true },
      { label: observed ? "ETA est." : "Time", size: "wide" },
      { label: "Status", size: "wide" },
    ]} rows={view[direction].map((flight) => [
      { value: flight.label },
      { value: flight.place },
      observed
        ? { value: reading(flight.etaMinutes, 1, " min est") }
        : { value: airportClock(flight.scheduled, hourFormat), detail: flight.revised && flight.scheduled !== flight.revised ? `Est. ${airportClock(flight.revised, hourFormat)}` : null },
      { value: <Signal label={flight.status} tone={flight.tone} /> },
    ])} />
  </div>;
}

export function AirportBoard({ state, widget }: WidgetProps) {
  const selectedSource = option(widget.options, "source", "auto");
  const source: AirportSource = selectedSource === "scheduled" || selectedSource === "live" ? selectedSource : "auto";
  const view = airportView(state, source);
  const direction = option(widget.options, "direction", "both");
  const singleDirection = direction === "arrivals" || direction === "departures" ? direction : null;
  const [selected, setShown] = useState<Direction | null>(null);
  if (!view?.kind) return <Empty>{view?.problem ?? "Waiting for airport data"}</Empty>;
  const shown = selected ?? (view.arrivals.length === 0 && view.departures.length ? "departures" : "arrivals");
  return <div className="w-rich w-airport">
    <div className="w-airport-heading">
      <strong>{view.code ?? DASH}</strong>
      <div className="w-airport-title"><span className="w-ellipsis">{view.name ?? DASH}</span><span className="w-rich-kicker">{view.kind === "live" ? "Observed aircraft" : "Published schedule"}</span></div>
    </div>
    {singleDirection === null ? <div className="w-airport-switch" role="group" aria-label="Flight direction">
      <button type="button" aria-pressed={shown === "arrivals"} onClick={() => { setShown("arrivals"); }}>Arrivals</button>
      <button type="button" aria-pressed={shown === "departures"} onClick={() => { setShown("departures"); }}>Departures</button>
    </div> : null}
    <div className="w-airport-boards" data-both={singleDirection === null}>
      {singleDirection === null ? <>
        <AirportLane view={view} direction="arrivals" active={shown === "arrivals"} />
        <AirportLane view={view} direction="departures" active={shown === "departures"} />
      </> : <AirportLane view={view} direction={singleDirection} active />}
    </div>
  </div>;
}

function listIndex(options: WidgetProps["widget"]["options"], key: string) {
  const position = option(options, key, 1);
  return Number.isInteger(position) && position >= 1 && position <= 8 ? position - 1 : 0;
}

export function RailDepartures({ state, widget }: WidgetProps) {
  const view = railView(state, listIndex(widget.options, "station"));
  if (!view?.hasStation) return <Empty>{view?.problem ?? "Waiting for the rail station board"}</Empty>;
  return <div className="w-rich w-rail">
    <ContextLine name={view.station ?? DASH} detail={view.walkMinutes ? `${view.walkMinutes} min walk` : null} />
    <Table label={view.arrivals ? "Train arrivals" : "Train departures"} empty="No upcoming trains" columns={[
      { label: "Time", size: "small" }, { label: view.arrivals ? "Origin" : "Destination", size: "stretch" },
      { label: "Plat.", size: "small", optional: true }, { label: "Expected", size: "wide" },
    ]} rows={view.services.map((service) => [
      { value: service.scheduled }, { value: service.place, detail: service.via },
      { value: service.platform }, { value: <Signal label={service.status} tone={service.tone} /> },
    ])} />
    {view.message ? <p className="w-rich-note w-ellipsis" title={view.message}>{view.message}</p> : null}
  </div>;
}

export function TflDepartures({ state, widget }: WidgetProps) {
  const now = useServerNow(15_000);
  const view = tflView(state, listIndex(widget.options, "stop"), now);
  if (!view) return <Empty>Waiting for TfL data</Empty>;
  if (!view.hasStop && view.stopConfigured) return <Empty>Waiting for the TfL stop board</Empty>;
  const status = !view.hasStop;
  return <div className="w-rich w-tfl">
    <ContextLine name={status ? "Line status" : view.stop ?? DASH} />
    {status ? <Table label="TfL line status" empty="No line status available" columns={[
      { label: "Line", size: "stretch" }, { label: "Service", size: "stretch" },
    ]} rows={view.lines.map((line) => [{ value: line.name }, { value: <Signal label={line.status} tone={line.tone} /> }])} />
      : <Table label="TfL departures" empty="No upcoming services" columns={[
        { label: "Line", size: "wide" }, { label: "Destination", size: "stretch" },
        { label: "Platform", size: "wide", optional: true }, { label: "Due", size: "wide" },
      ]} rows={view.arrivals.map((arrival) => [
        { value: arrival.line }, { value: arrival.destination }, { value: arrival.platform },
        { value: arrival.minutes === 0 ? <Signal label="Due" tone="good" /> : reading(arrival.minutes, 0, " min") },
      ])} />}
    {view.attribution ? <p className="w-rich-note w-ellipsis" title={view.attribution}>{view.attribution}</p> : null}
  </div>;
}

type F1Data = NonNullable<ReturnType<typeof f1View>>;
type F1Next = NonNullable<F1Data["next"]>;

function F1Countdown({ next }: { readonly next: F1Next }) {
  const now = useServerNow(1000);
  const { zone, hourFormat } = useEnv();
  const parts = countdownParts(next.start, now);
  const scheduled = next.start === null ? null : `${clockParts(next.start, zone).date} · ${clockText(next.start, zone, hourFormat)}`;
  return <div className="w-rich w-f1-countdown">
    <div className="w-f1-context">
      <span className="w-rich-kicker">{next.underWay ? "Under way" : parts ? "Next session" : "Scheduled start"}</span>
      <strong className="w-rich-hero w-ellipsis">{next.race ?? DASH}</strong>
      <span className="w-ellipsis">{next.name ?? DASH}{scheduled ? ` · ${scheduled}` : ""}</span>
    </div>
    {parts ? <dl className="w-f1-digits">
      {parts.map((value, index) => <Reading key={index} label={COUNTDOWN_UNITS[index] ?? ""} value={pad(value)} />)}
    </dl> : null}
  </div>;
}

function F1Standings({ view, constructors }: { readonly view: F1Data; readonly constructors: boolean }) {
  const kind = constructors ? "Constructors" : "Drivers";
  const standings = constructors ? view.constructors : view.drivers;
  const context = [view.year, view.round ? `Round ${view.round}` : null].filter((value) => value !== null).join(" · ");
  return <div className="w-rich">
    <ContextLine name={kind} detail={context} />
    <Table label={`${kind} standings`} empty="No standings available" columns={[
      { label: "Pos.", size: "small" }, { label: constructors ? "Team" : "Driver", size: "stretch" },
      { label: "Points", size: "wide" }, { label: "Wins", size: "small", optional: true },
    ]} rows={standings.map((row) => [
      { value: row.position }, { value: row.label, detail: constructors ? null : row.team },
      { value: row.points }, { value: row.wins },
    ])} />
  </div>;
}

function F1Leaderboard({ session }: { readonly session: NonNullable<F1Data["session"]> }) {
  const mode = session.live === true ? "Live timing" : session.live === false ? "Replay" : null;
  const lap = session.lap === null ? null : `Lap ${session.lap}${session.totalLaps === null ? "" : ` / ${session.totalLaps}`}`;
  return <div className="w-rich">
    <ContextLine name={session.race ?? DASH} detail={mode} />
    <div className="w-rich-status-row">
      <span>{lap ?? DASH}</span>
      <Signal label={session.status} tone={session.tone} />
    </div>
    <Table label="Race classification" empty="Waiting for race classification" columns={[
      { label: "Pos.", size: "small" }, { label: "Driver", size: "stretch" },
      { label: "To leader", size: "wide" }, { label: "Tyre", size: "wide", optional: true },
    ]} rows={session.cars.map((car) => [
      { value: car.position }, { value: car.label, detail: car.team },
      { value: car.gap }, { value: car.inPit ? <Signal label="In pits" tone="warn" /> : car.compound },
    ])} />
  </div>;
}

export function FormulaOne({ state, widget }: WidgetProps) {
  const view = f1View(state);
  if (!view) return <Empty>Waiting for Formula 1 data</Empty>;
  const mode = option(widget.options, "view", "auto");
  if (mode === "leaderboard" || (mode === "auto" && view.session)) {
    return view.session ? <F1Leaderboard session={view.session} /> : <Empty>No live timing or replay</Empty>;
  }
  if (mode === "countdown" || (mode === "auto" && view.next)) {
    return view.next ? <F1Countdown next={view.next} /> : <Empty>No upcoming session time</Empty>;
  }
  return <F1Standings view={view} constructors={option(widget.options, "standings", "drivers") === "constructors"} />;
}

export function SatellitePasses({ state }: WidgetProps) {
  const now = useServerNow(30_000);
  const { zone, hourFormat } = useEnv();
  const view = satelliteView(state, now);
  if (!view) return <Empty>Waiting for satellite data</Empty>;
  if (!view.locationSet) return <Empty>Set a location to predict satellite passes</Empty>;
  const next = view.passes[0];
  if (!next) return <Empty>{view.hasElements ? (view.visibleOnly ? "No upcoming visible passes" : "No upcoming passes") : "Waiting for orbital elements"}</Empty>;
  const track = next.track.map(([x, y]) => `${x},${y}`).join(" ");
  return <div className="w-rich w-satellite">
    <div className="w-satellite-main">
      {next.track.length > 1 ? <svg className="w-scope" role="img" aria-label={`${next.label ?? "Satellite"} predicted path across the sky`} viewBox="0 0 100 100">
        <g className="w-scope-grid"><ScopeGrid /></g>
        <polyline className="w-pass-track" points={track} />
      </svg> : null}
      <div className="w-satellite-summary">
        <span className="w-rich-kicker">{next.underWay ? "Pass under way" : "Next pass"}</span>
        <strong className="w-rich-hero w-ellipsis">{next.label ?? DASH}</strong>
        <span className="w-ellipsis">{reading(next.elevation, 1, "°")} peak{next.visible === true ? " · Visible" : ""}</span>
        {next.downlinkMhz !== null ? <span className="w-satellite-radio w-ellipsis">{next.downlinkMhz} MHz downlink</span> : null}
      </div>
    </div>
    <dl className="w-rich-readings">
      <Reading label="Rise" value={clockText(next.rise, zone, hourFormat)} />
      <Reading label="Peak" value={clockText(next.peak, zone, hourFormat)} />
      <Reading label="Set" value={clockText(next.set, zone, hourFormat)} />
    </dl>
  </div>;
}

function bandTone(condition: string | null): ReadoutTone {
  switch (condition) {
    case "GOOD": return "good";
    case "FAIR": return "warn";
    case "POOR": return "bad";
    default: return "neutral";
  }
}

export function HfBands({ state }: WidgetProps) {
  const view = hfView(state);
  if (!view?.bands.length) return <Empty>Waiting for space weather</Empty>;
  return <div className="w-rich w-hf">
    <ContextLine name={view.estimated ? "Band estimates" : "HF bands"} detail={view.callsign} />
    <dl className="w-rich-readings">
      <Reading label="Solar flux" value={reading(view.sfi, view.sfi !== null && view.sfi % 1 !== 0 ? 1 : 0)} />
      <Reading label="Kp index" value={reading(view.kp, view.kp !== null && view.kp % 1 !== 0 ? 1 : 0)} />
      <Reading label="Geomagnetic" value={view.geomagnetic} />
    </dl>
    <Table label="HF band conditions" empty="No band estimates" columns={[
      { label: "Band", size: "stretch" }, { label: "Day", size: "stretch" }, { label: "Night", size: "stretch" },
    ]} rows={view.bands.map((band) => [
      { value: band.band?.replace("-", "–").concat(" m") },
      { value: <Signal label={band.day} tone={bandTone(band.day)} /> },
      { value: <Signal label={band.night} tone={bandTone(band.night)} /> },
    ])} />
  </div>;
}

export function AprsStations({ state }: WidgetProps) {
  const view = aprsView(state);
  if (!view) return <Empty>Waiting for APRS data</Empty>;
  return <div className="w-rich">
    <ContextLine name={view.callsign ?? "Heard stations"} detail={view.packetCount === null ? null : reading(view.packetCount, 0, " packets")} />
    <Table label="Heard APRS stations" empty={view.problem ?? (view.received ? "No stations heard" : "Waiting for APRS data")} columns={[
      { label: "Station", size: "stretch" }, { label: "Range", size: "wide" },
      { label: "Pkts", size: "small", optional: true }, { label: "Via", size: "wide", optional: true },
    ]} rows={view.stations.map((station) => [
      { value: station.label, detail: station.kind }, { value: reading(station.distanceKm, 1, " km") },
      { value: station.packets }, { value: station.via },
    ])} />
  </div>;
}

export function MeshtasticNodes({ state }: WidgetProps) {
  const view = meshtasticView(state);
  if (!view) return <Empty>Waiting for Meshtastic data</Empty>;
  return <div className="w-rich">
    <ContextLine name="Mesh nodes" detail={view.online === null ? null : reading(view.online, 0, " online")} />
    <Table label="Heard Meshtastic nodes" empty={view.problem ?? (view.received ? "No nodes heard" : "Waiting for Meshtastic data")} columns={[
      { label: "Node", size: "stretch" }, { label: "Signal", size: "wide" },
      { label: "Battery", size: "wide" }, { label: "Hops", size: "small", optional: true },
    ]} rows={view.nodes.map((node) => [
      { value: node.label, detail: node.description }, { value: reading(node.snr, 1, " dB") },
      { value: node.battery }, { value: node.hops },
    ])} />
  </div>;
}

const IRACING_FLAGS: Readonly<Record<string, readonly [string, ReadoutTone]>> = {
  green: ["Green flag", "good"], checkered: ["Chequered", "neutral"],
  white: ["White flag", "neutral"], blue: ["Blue flag", "neutral"],
  yellow: ["Yellow flag", "warn"], caution: ["Caution", "warn"],
  meatball: ["Repair", "warn"], debris: ["Debris", "warn"],
  red: ["Red flag", "bad"], black: ["Black flag", "bad"],
};

function Pedal({ label, value, tone }: { readonly label: string; readonly value: number | null; readonly tone: ReadoutTone }) {
  const percent = value === null ? null : Math.round(value * 100);
  return <div className="w-pedal" data-tone={tone}>
    <span>{label}</span>
    {percent === null ? <span>{DASH}</span> : <>
      <div className="w-rich-progress" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
        <span style={{ width: `${percent}%` }} />
      </div>
      <strong>{percent}%</strong>
    </>}
  </div>;
}

export function IRacingTelemetry({ state }: WidgetProps) {
  const { units } = useEnv();
  const view = iracingView(state, units);
  const telemetry = view?.telemetry;
  if (!telemetry) return <Empty>{view?.running === false ? "Waiting for iRacing to start" : "Waiting for iRacing telemetry"}</Empty>;
  const flag = view.flag && Object.hasOwn(IRACING_FLAGS, view.flag) ? IRACING_FLAGS[view.flag] : null;
  const gear = telemetry.gear === 0 ? "N" : telemetry.gear === -1 ? "R" : telemetry.gear;
  return <div className="w-rich w-iracing">
    <ContextLine name={view.track ?? DASH} detail={flag ? <Signal label={flag[0]} tone={flag[1]} /> : telemetry.pit ? "Pit road" : null} />
    <div className="w-iracing-dash">
      <dl className="w-iracing-primary">
        <Reading label="Gear" value={gear} />
        <Reading label={view.speedUnit} value={reading(telemetry.speed)} />
        <Reading label="RPM" value={reading(telemetry.rpm)} />
      </dl>
      <dl className="w-rich-readings w-iracing-secondary">
        <Reading label="Lap" value={telemetry.lap} />
        <Reading label="Best lap" value={elapsedTime(telemetry.best)} />
        <Reading label="Fuel" value={reading(telemetry.fuelL, 1, " L")} />
        <Reading label={view.fuelEstimate ? "Fuel laps est." : "Fuel laps"} value={reading(telemetry.fuelLaps, 1)} />
      </dl>
    </div>
    <div className="w-iracing-pedals">
      <Pedal label="Throttle" value={telemetry.throttle} tone="good" />
      <Pedal label="Brake" value={telemetry.brake} tone="bad" />
    </div>
  </div>;
}
