import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClient } from "../api/client";
import { endpoints } from "../api/endpoints";
import type { OperatorEvent } from "../api/types";
import { StreamScreen } from "../components/DevicePreview";
import type { DeviceScreenHandle } from "../components/DeviceScreen";
import { LinkStatus } from "../components/LinkStatus";
import { PanelButton, PanelGroup } from "../components/panel";
import { useDisplayStream, type DisplayStream, type Frame } from "../hooks/useDisplayStream";
import { fullscreenSupported, useFullscreen } from "../hooks/useFullscreen";
import { screenLook, technologyLabel, type EmulatorSource } from "../lib/devices";
import { saveRaw } from "../lib/screenshot";

const SLOW_NETWORK_MS = 3000;

/** Holds back frames on a simulated slow network: at most one every `ms`, the newest wins. */
function useSlowFrames(frame: Frame | null, ms: number): Frame | null {
  const [shown, setShown] = useState<Frame | null>(frame);
  const last = useRef(0);
  useEffect(() => {
    const wait = ms > 0 ? Math.max(0, last.current + ms - Date.now()) : 0;
    const id = window.setTimeout(() => {
      last.current = Date.now();
      setShown(frame);
    }, wait);
    return () => {
      window.clearTimeout(id);
    };
  }, [frame, ms]);
  return shown;
}

/**
 * The universal emulator: a display as its own hardware shows it. LED look for
 * LED matrices, paper for e-paper (with refresh flash and latency), plain
 * pixels behind glass for LCD and AMOLED. Read-only for everyone; signed-in
 * operators can touch a managed display's screen to send input.
 */
export function DeviceEmulatorPage({ source }: { readonly source: EmulatorSource }) {
  const [disconnected, setDisconnected] = useState(false);
  const [slow, setSlow] = useState(false);
  const [flash, setFlash] = useState(true);
  const [latency, setLatency] = useState(true);
  const [operator, setOperator] = useState(false);
  const [lastInput, setLastInput] = useState<string | null>(null);
  const fullscreen = useFullscreen();
  const screen = useRef<DeviceScreenHandle>(null);
  const live = useDisplayStream({ ...source, paused: disconnected });
  const frame = useSlowFrames(live.frame, slow ? SLOW_NETWORK_MS : 0);
  const stream: DisplayStream = { ...live, frame };
  const display = live.hello?.display;
  const name = display?.name ?? source.profile ?? source.target ?? "display";
  const api = useRef(endpoints(new ApiClient()));

  useEffect(() => {
    document.title = `${name} · emulator · PixelHub`;
  }, [name]);

  // Touch simulation needs a signed-in session (the anonymous page stays read-only).
  useEffect(() => {
    if (!source.target) return;
    api.current.session().then(
      (session) => {
        setOperator(session.authenticated);
      },
      () => undefined,
    );
  }, [source.target]);

  const gesture = useCallback(
    (event: OperatorEvent) => {
      if (!source.target) return;
      api.current.targetInput(source.target, [event]).then(
        (result) => {
          setLastInput(result.results.join(", ") || event.kind);
        },
        (e: unknown) => {
          setLastInput(e instanceof Error ? e.message : String(e));
        },
      );
    },
    [source.target],
  );

  const touch = operator && display?.touch === true && source.target !== undefined;
  const look = display ? screenLook(display.technology) : "led";
  const width = frame?.columns ?? live.hello?.width ?? 0;
  const height = frame?.rows ?? live.hello?.height ?? 0;
  const screenshot = () => {
    if (look !== "led") {
      screen.current?.save(name).catch(() => undefined);
    } else if (frame) {
      saveRaw(frame.rgb, frame.columns, frame.rows, name).catch(() => undefined);
    }
  };
  const detail = [
    live.hello?.app,
    width && height ? `${width}×${height}` : null,
    display ? `${technologyLabel(display.technology)} · ${display.pixel_format}` : null,
    display && display.orientation !== 0 ? `${display.orientation}°` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <main className="fixed inset-0 flex flex-col bg-[radial-gradient(ellipse_at_center,#1a1d1f_0%,#060708_70%)]">
      <h1 className="sr-only">PixelHub device emulator: {name}</h1>
      <div className="flex min-h-0 flex-1 items-center justify-center p-4 sm:p-8">
        <div className="w-full max-w-[1400px]">
          <StreamScreen
            stream={stream}
            label={name}
            options={{ flash, latency, onGesture: touch ? gesture : undefined, maxHeight: "calc(100vh - 11rem)", screen }}
          />
          {disconnected && (
            <p role="status" className="mt-3 text-center font-mono text-[11px] uppercase tracking-[0.16em] text-red">
              Disconnected (simulated): the display keeps its last image
            </p>
          )}
        </div>
      </div>
      <div role="toolbar" aria-label="Emulator controls" className="surface mx-3 mb-3 flex flex-wrap items-end gap-x-5 gap-y-3 self-center rounded-sm bg-panel-900/95 px-4 py-3">
        <div className="flex h-8 items-center">
          <LinkStatus link={stream.link} detail={detail} />
        </div>
        <PanelGroup label="Network">
          <PanelButton pressed={disconnected} onClick={() => { setDisconnected((d) => !d); }} title="Drop the connection, then reconnect">
            Disconnect
          </PanelButton>
          <PanelButton pressed={slow} onClick={() => { setSlow((s) => !s); }} title="At most one frame every 3 s">
            Slow
          </PanelButton>
        </PanelGroup>
        {look === "paper" && (
          <PanelGroup label="E-paper">
            <PanelButton pressed={flash} onClick={() => { setFlash((f) => !f); }}>Flash</PanelButton>
            <PanelButton pressed={latency} onClick={() => { setLatency((l) => !l); }} title={`Wait ${display?.min_refresh_interval_s ?? 0} s between refreshes`}>
              Latency
            </PanelButton>
          </PanelGroup>
        )}
        <PanelGroup label="Capture">
          <PanelButton onClick={screenshot} disabled={!frame}>Screenshot</PanelButton>
          {fullscreenSupported && <PanelButton pressed={fullscreen.active} onClick={fullscreen.toggle}>Full</PanelButton>}
        </PanelGroup>
        {display?.touch && (
          <span className="flex h-8 items-center font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-faint">
            {touch ? `Touch on${lastInput ? ` · ${lastInput}` : ""}` : "Open management to simulate touch"}
          </span>
        )}
      </div>
    </main>
  );
}
