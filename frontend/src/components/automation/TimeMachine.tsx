import { useMemo, useState } from "react";
import { ApiClient } from "../../api/client";
import type { DayPreview, PlaybackTrack } from "../../api/schedule";
import type { AppInfo } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { useResource } from "../../hooks/useResource";
import { playbackAt, rotationAt } from "../../lib/automation/playback";
import { AppGlyph } from "../icons";
import { Button, Loading, Notice } from "../ui";

interface Props {
  readonly timeZone: string;
  readonly apps: readonly AppInfo[];
}

function ProjectedDay({ timeZone, apps }: Props) {
  const [day, setDay] = useState(1);
  const [cursor, setCursor] = useState(9 * 3600);
  const { refreshSession } = useApi();
  const client = useMemo(() => new ApiClient({ onUnauthorized: refreshSession }), [refreshSession]);
  const { resource, reload } = useResource(
    () => client.get<DayPreview>(`/api/automation/time-machine?day=${day}`), `day-${day}`, 60000,
  );
  const clock = useMemo(() => new Intl.DateTimeFormat("en-GB", {
    timeZone, hour: "2-digit", minute: "2-digit", second: "2-digit", timeZoneName: "shortOffset",
  }), [timeZone]);
  const plan = resource.data;
  if (resource.error) return <Notice tone="error">{resource.error.message} <Button size="sm" onClick={reload}>Retry</Button></Notice>;
  if (!plan) return <Loading label="Reading saved schedules" />;
  const second = Math.min(cursor, plan.seconds - 1);
  const time = clock.format(Date.parse(plan.start) + second * 1000);
  const byId = new Map(apps.map((a) => [a.id, a.manifest]));
  const main = plan.tracks[0];
  const renderTrack = (track: PlaybackTrack, follower?: string) => {
    const playing = playbackAt(track, second);
    const app = playing && byId.get(playing.app);
    return (
      <li key={follower ?? track.id} className="grid min-w-0 grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] items-center gap-3 py-3 sm:grid-cols-3">
        <div className="min-w-0 text-sm wrap-anywhere text-ink">
          {follower ? plan.followers[follower] : track.name}
          <span className="block text-xs text-ink-dim">{follower && "Follows main · "}{playing?.reason}</span>
        </div>
        <div className="flex min-w-0 items-center gap-2">
          <AppGlyph icon={app?.icon ?? "app"} art={app?.icon_art} lit className="size-7 shrink-0" />
          <span className="min-w-0 text-sm font-semibold wrap-anywhere">{app?.name ?? playing?.app ?? "—"}</span>
        </div>
        {playing?.step && <span className="col-span-2 font-mono text-xs wrap-anywhere text-amber sm:col-span-1 sm:text-right">
          {playing.playlist} · {playing.step.position}/{playing.step.count} · {playing.step.remaining}s left
        </span>}
      </li>
    );
  };
  return (
    <div className="mt-3 grid min-w-0 gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="block font-mono text-[11px] text-ink-dim">{plan.date} · {timeZone}</span>
          <output htmlFor="seek-schedule" className="font-mono text-xl text-amber">{time}</output>
        </div>
        <div className="flex flex-wrap gap-1">
          <Button size="sm" aria-label="Previous forecast day" disabled={day <= -364} onClick={() => { setDay(day - 1); }}>←</Button>
          <Button size="sm" aria-pressed={day === 0} onClick={() => { setDay(0); }}>This day</Button>
          <Button size="sm" aria-pressed={day === 1} onClick={() => { setDay(1); }}>Tomorrow</Button>
          <Button size="sm" aria-label="Next forecast day" disabled={day >= 364} onClick={() => { setDay(day + 1); }}>→</Button>
        </div>
      </div>
      <div className="flex items-center gap-3">
        <Button size="sm" aria-label="Back ten seconds" disabled={second < 1} onClick={() => { setCursor(Math.max(0,second - 10)); }}>−10s</Button>
        <input id="seek-schedule" aria-label="Preview time" aria-valuetext={time} type="range" min={0} max={plan.seconds - 1} value={second}
          onChange={(e) => { setCursor(Number(e.target.value)); }} className="h-10 min-w-0 flex-1 cursor-ew-resize accent-amber" />
        <Button size="sm" aria-label="Forward ten seconds" disabled={second === plan.seconds - 1} onClick={() => { setCursor(Math.min(plan.seconds - 1,second + 10)); }}>+10s</Button>
      </div>
      <ul aria-label="Scheduled playback" className="max-h-80 divide-y divide-hairline overflow-auto border-y border-hairline">
        {plan.tracks.map((t) => renderTrack(t))}
        {main && Object.keys(plan.followers).map((id) => renderTrack(main, id))}
        {plan.dashboards.map((board) => (
          <li key={board.id} className="flex min-w-0 flex-wrap justify-between gap-3 py-3 text-sm wrap-anywhere">
            <span>{board.name} · {board.dashboard}</span>
            <span className="text-amber">{rotationAt(board.pages, second)?.app ?? "—"}</span>
          </li>
        ))}
      </ul>
      <p className="text-xs leading-relaxed text-ink-dim">EST · Saved schedules only. Playlists and dashboard pages start from the first available item at midnight or the start of the block. Pins, alerts, restarts and manual changes can shift playback.</p>
    </div>
  );
}

export function TimeMachine(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mx-3 mb-4 rounded-xs border border-hairline bg-panel-950 px-3 sm:mx-4">
      <button type="button" aria-expanded={open} className="flex min-h-12 w-full flex-wrap items-center justify-between gap-2 text-left"
        onClick={() => { setOpen(!open); }}>
        <span className="font-semibold text-amber">Time Machine</span>
        <span className="text-xs text-ink-dim">{open ? "Close preview ↑" : "Preview tomorrow on every screen →"}</span>
      </button>
      {open && <div className="pb-3"><ProjectedDay {...props} /></div>}
    </div>
  );
}
