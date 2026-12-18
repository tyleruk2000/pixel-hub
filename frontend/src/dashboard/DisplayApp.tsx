/**
 * `/display/dashboard[/<id>]`: a dashboard on a monitor, tablet or phone.
 * Query: `token` (display link), `kiosk=1` (no chrome, keep the screen awake),
 * `page=<n>` (start page, 1-based), `theme=<id>` (override for this screen).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFullscreen, fullscreenSupported } from "../hooks/useFullscreen";
import { useNow } from "../hooks/useNow";
import { clockParts, duration, hourText } from "./adapters";
import { driftOffset, nightPosition, shouldDim } from "./care";
import { orientationFor } from "./grid";
import type { Dashboard } from "./model";
import { PageGrid } from "./runtime/PageGrid";
import type { StreamSnapshot, Takeover } from "./stream";
import type { DisplayParams } from "./params";
import { useDashboardStream } from "./useStream";
import { WidgetEnvContext, type WidgetEnv } from "./widgets/context";
import "./dashboard.css";

const MANUAL_PAUSE_MS = 60_000;

function useWindowSize(): { width: number; height: number } {
  const [size, setSize] = useState(() => ({ width: window.innerWidth, height: window.innerHeight }));
  useEffect(() => {
    const update = () => {
      setSize({ width: window.innerWidth, height: window.innerHeight });
    };
    window.addEventListener("resize", update);
    return () => {
      window.removeEventListener("resize", update);
    };
  }, []);
  return size;
}

/** Keep the screen on while a kiosk shows the dashboard (where the browser allows it). */
function useWakeLock(enabled: boolean): void {
  useEffect(() => {
    if (!enabled || !("wakeLock" in navigator)) return;
    let lock: WakeLockSentinel | null = null;
    let cancelled = false;
    const acquire = () => {
      if (document.visibilityState !== "visible") return;
      navigator.wakeLock.request("screen").then(
        (sentinel) => {
          if (cancelled) void sentinel.release();
          else lock = sentinel;
        },
        () => undefined,
      );
    };
    acquire();
    document.addEventListener("visibilitychange", acquire);
    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", acquire);
      void lock?.release();
    };
  }, [enabled]);
}

function postJson(url: string, token: string | null): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json", Accept: "application/json" };
  if (token) headers["X-Dashboard-Token"] = token;
  return fetch(url, { method: "POST", headers, body: "{}", credentials: "same-origin" }).then(async (response) => {
    if (response.ok) return;
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : `HTTP ${response.status}`);
  });
}

export function DisplayApp({ params }: { readonly params: DisplayParams }) {
  const snapshot = useDashboardStream({ id: params.id, token: params.token });
  const dashboard = snapshot.hello?.dashboard ?? null;
  useEffect(() => {
    document.title = dashboard ? `${dashboard.name} · PixelHub` : "PixelHub dashboard";
  }, [dashboard]);
  if (snapshot.link === "denied") return <Denied reason={snapshot.reason} />;
  if (!dashboard) {
    return (
      <div className="dash" data-theme={params.theme ?? "instrument"}>
        <p className="w-empty" role="status">
          {snapshot.link === "lost" ? "Reconnecting to PixelHub" : "Connecting to PixelHub"}
        </p>
      </div>
    );
  }
  const start = snapshot.hello?.start_page;
  const index = start ? dashboard.pages.findIndex((page) => page.id === start) : params.page;
  return <DashboardScreen key={`${dashboard.id}/${start ?? ""}`} dashboard={dashboard} snapshot={snapshot} params={{ ...params, page: Math.max(0, index) }} />;
}

function Denied({ reason }: { readonly reason: string | null }) {
  return (
    <div className="dash" data-theme="instrument">
      <div className="w-center" style={{ padding: 24 }}>
        <div style={{ maxWidth: 520, textAlign: "center", lineHeight: 1.5 }}>
          <h1 style={{ fontSize: 22, margin: "0 0 8px" }}>This screen cannot show the dashboard</h1>
          <p className="w-dim" style={{ margin: "0 0 16px" }}>
            {reason === "screen removed" || reason === "no such dashboard" ? (
              reason === "screen removed" ? "This browser screen has been removed." : "This screen or dashboard no longer exists."
            ) : <>
            {reason === "access revoked" ? "This screen lost access to the dashboard." : "The dashboard is private."} Open it from PixelHub management
            or use a new display link from the dashboard's sharing settings.
            </>}
          </p>
          <a className="dash-button" href="/dashboards">
            Open PixelHub management
          </a>
        </div>
      </div>
    </div>
  );
}

function DashboardScreen({ dashboard, snapshot, params }: { readonly dashboard: Dashboard; readonly snapshot: StreamSnapshot; readonly params: DisplayParams }) {
  const viewport = useWindowSize();
  const orientation = orientationFor(viewport.width, viewport.height);
  const pages = dashboard.pages;
  const [pageIndex, setPageIndex] = useState(() => Math.min(params.page, pages.length - 1));
  const index = Math.min(pageIndex, pages.length - 1);
  const page = pages[index] ?? pages[0];
  const manualAt = useRef(0);
  const [lastInput, setLastInput] = useState(() => Date.now());
  const now = useNow(1000);
  const access = snapshot.hello?.access ?? null;
  const care = dashboard.display.burn_in;
  const showHeader = dashboard.display.header && !params.kiosk;
  const { active: fullscreen, toggle: toggleFullscreen } = useFullscreen();
  useWakeLock(params.kiosk);

  const go = useCallback(
    (delta: number, manual = true) => {
      if (manual) manualAt.current = Date.now();
      setPageIndex((current) => (current + delta + pages.length) % pages.length);
    },
    [pages.length],
  );

  // Page rotation: each page's own dwell, else the dashboard's; paused after a manual move.
  const shownAt = useRef(0);
  useEffect(() => {
    shownAt.current = 0;
  }, [index]);
  useEffect(() => {
    if (!dashboard.display.rotate || pages.length < 2) return;
    const dwell = (page?.dwell_s ?? dashboard.display.dwell_s) * 1000;
    if (shownAt.current === 0) shownAt.current = now;
    if (now - shownAt.current >= dwell && now - manualAt.current >= MANUAL_PAUSE_MS) go(1, false);
  }, [dashboard.display.rotate, dashboard.display.dwell_s, page, pages.length, go, now]);

  // Keyboard and swipe navigation; any input wakes a dimmed screen.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      setLastInput(Date.now());
      if (event.target instanceof HTMLElement && event.target.closest("input, textarea, select")) return;
      if (event.key === "ArrowRight" || event.key === "PageDown") go(1);
      else if (event.key === "ArrowLeft" || event.key === "PageUp") go(-1);
      else if (event.key === "f" && fullscreenSupported) toggleFullscreen();
    };
    let start: { x: number; y: number } | null = null;
    const onDown = (event: PointerEvent) => {
      setLastInput(Date.now());
      start = { x: event.clientX, y: event.clientY };
    };
    const onUp = (event: PointerEvent) => {
      if (!start) return;
      const dx = event.clientX - start.x;
      const dy = event.clientY - start.y;
      start = null;
      if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) go(dx < 0 ? 1 : -1);
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("pointerup", onUp);
    };
  }, [go, toggleFullscreen]);

  const runAction = useMemo(() => {
    if (!access?.control) return null;
    return (app: string, action: string) =>
      postJson(`/api/dashboards/${encodeURIComponent(dashboard.id)}/actions/${encodeURIComponent(app)}/${encodeURIComponent(action)}`, params.token);
  }, [access?.control, dashboard.id, params.token]);

  const env: WidgetEnv = useMemo(
    () => ({
      offsetMs: snapshot.offsetMs,
      zone: snapshot.hello?.timezone ?? null,
      hourFormat: snapshot.hello?.hour_format ?? 24,
      units: snapshot.hello?.units ?? "metric",
      link: snapshot.link,
      runAction,
      theme: params.theme ?? dashboard.theme,
    }),
    [snapshot.offsetMs, snapshot.hello, snapshot.link, runAction, params.theme, dashboard.theme],
  );

  const reduced = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const drift = care.shift && !reduced ? driftOffset(now) : { x: 0, y: 0 };
  const dim = shouldDim(lastInput, now, care.dim_after_min);
  const night = care.night_screen && snapshot.display?.night === true;
  const serverNow = now + snapshot.offsetMs;
  const clock = clockParts(serverNow, env.zone);
  const hour = hourText(clock.hours, env.hourFormat);
  const time = `${hour.text}:${String(clock.minutes).padStart(2, "0")}${hour.meridiem ?? ""}`;

  const dots = pages.length > 1 && (
      <nav className="dash-dots" aria-label="Pages">
        {pages.map((p, i) => (
          <button
            key={p.id}
            type="button"
            aria-label={`Page ${i + 1}: ${p.name}`}
            aria-current={i === index}
            onClick={() => {
              manualAt.current = Date.now();
              setPageIndex(i);
            }}
          />
        ))}
      </nav>
    );

  if (!page) return null;
  return (
    <div
      className="dash"
      data-theme={params.theme ?? dashboard.theme}
      data-accent={dashboard.appearance.accent ?? undefined}
      data-density={dashboard.appearance.density ?? undefined}
      data-kiosk={params.kiosk || undefined}
    >
      <WidgetEnvContext value={env}>
        <div className="dash-shell" data-dim={dim} style={drift.x || drift.y ? { transform: `translate(${drift.x}px, ${drift.y}px)` } : undefined}>
          {showHeader && (
            <header className="dash-head">
              <span className="dash-lamp" data-link={snapshot.link} role="img" aria-label={snapshot.link === "live" ? "Connected" : "Not connected"} />
              <span className="dash-head-name">{dashboard.name}</span>
              {pages.length > 1 && <span className="dash-head-page">{page.name}</span>}
              <span className="dash-head-spacer" />
              {dots}
              <span className="dash-head-time">{time}</span>
              {fullscreenSupported && (
                <button type="button" onClick={toggleFullscreen} aria-label={fullscreen ? "Leave full screen" : "Full screen"} title="Full screen (F)">
                  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.5">
                    <path d={fullscreen ? "M6 2v4H2M10 2v4h4M6 14v-4H2M10 14v-4h4" : "M2 6V2h4M14 6V2h-4M2 10v4h4M14 10v4h-4"} />
                  </svg>
                </button>
              )}
            </header>
          )}
          <main key={page.id} className="dash-stage" data-orientation={orientation} aria-label={page.name}>
            <PageGrid page={page} orientation={orientation} sources={snapshot.sources} lastSeen={snapshot.lastSeen} appearance={dashboard.appearance} />
          </main>
        </div>
        {snapshot.link !== "live" && (
          <div className="dash-banner" role="status">
            {snapshot.lastSeen === null
              ? "Connecting to PixelHub"
              : `Offline for ${duration((now - snapshot.lastSeen) / 1000)}. Showing the last data; reconnecting.`}
          </div>
        )}
        {!showHeader && dots}
        {snapshot.display?.takeover && (
          <TakeoverPanel
            takeover={snapshot.display.takeover}
            nowMs={serverNow}
            onDismiss={access?.control ? () => postJson(`/api/dashboards/${encodeURIComponent(dashboard.id)}/takeover/dismiss`, params.token) : null}
          />
        )}
        {night && <NightScreen time={time} nowMs={now} />}
      </WidgetEnvContext>
    </div>
  );
}

/** A scheduler event: a calm panel with a countdown to when it returns, then gone. */
function TakeoverPanel({ takeover, nowMs, onDismiss }: { readonly takeover: Takeover; readonly nowMs: number; readonly onDismiss: (() => Promise<void>) | null }) {
  const [hidden, setHidden] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const key = `${takeover.since}-${takeover.title}`;
  if (hidden === key) return null;
  const since = Date.parse(takeover.since);
  const until = Date.parse(takeover.until);
  const left = Math.max(0, (until - nowMs) / 1000);
  const fraction = until > since ? Math.max(0, Math.min(1, (until - nowMs) / (until - since))) : 0;
  return (
    <aside className="dash-takeover" role="alert" aria-live="assertive">
      <span className="dash-takeover-bar" style={{ width: `${(fraction * 100).toFixed(1)}%` }} />
      <span className="dash-takeover-kicker">
        {takeover.source} · back in {duration(left)}
      </span>
      <span className="dash-takeover-title">{takeover.title}</span>
      {(takeover.detail ?? problem) && <span className="dash-takeover-detail">{problem ?? takeover.detail}</span>}
      <div className="dash-takeover-actions">
        <button
          type="button"
          className="dash-button"
          onClick={() => {
            setHidden(key);
          }}
        >
          Hide here
        </button>
        {onDismiss && (
          <button
            type="button"
            className="dash-button"
            data-variant="primary"
            onClick={() => {
              onDismiss().catch((error: unknown) => {
                setProblem(error instanceof Error ? error.message : "Could not dismiss");
              });
            }}
          >
            Dismiss
          </button>
        )}
      </div>
    </aside>
  );
}

/** Night mode on OLED screens: pure black and a dim clock that wanders once a minute. */
function NightScreen({ time, nowMs }: { readonly time: string; readonly nowMs: number }) {
  const pos = nightPosition(nowMs);
  return (
    <div className="dash-night" role="timer" aria-label={`Night screen, ${time}`}>
      <span className="dash-night-clock" style={{ left: `calc(${(pos.x * 80).toFixed(2)}% + 2%)`, top: `calc(${(pos.y * 75).toFixed(2)}% + 4%)` }}>
        {time}
      </span>
    </div>
  );
}
