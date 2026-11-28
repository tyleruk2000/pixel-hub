import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ControlBar } from "../components/ControlBar";
import { LinkStatus } from "../components/LinkStatus";
import { MatrixCanvas, type MatrixHandle } from "../components/MatrixCanvas";
import { SignalOverlay } from "../components/SignalOverlay";
import { useAutoHide } from "../hooks/useAutoHide";
import { useDisplayOptions } from "../hooks/useDisplayOptions";
import { useDisplayStream } from "../hooks/useDisplayStream";
import { fullscreenSupported, useFullscreen } from "../hooks/useFullscreen";
import { brightnessFactor } from "../lib/frame";
import { stepZoom } from "../lib/layout";
import { parseStreamSize } from "../lib/options";
import { saveRaw } from "../lib/screenshot";

/** Geometry assumed until the server says otherwise (the reference 2 × 64×64 build). */
const DEFAULT_COLUMNS = 128;
const DEFAULT_ROWS = 64;

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|SELECT|TEXTAREA)$/.test(target.tagName));
}

function reportError(error: unknown): void {
  console.error("PixelHub screenshot failed", error);
}

/** Chrome-less, fullscreen virtual matrix for a spare monitor, tablet, TV or kiosk. */
export function DisplayPage({ app }: { readonly app: string | undefined }) {
  const [options, update] = useDisplayOptions();
  const size = useMemo(() => parseStreamSize(window.location.search), []);
  const stream = useDisplayStream({ app, ...size });
  const fullscreen = useFullscreen();
  const controls = useAutoHide(options.controls);
  const matrix = useRef<MatrixHandle>(null);
  const [cssZoom, setCssZoom] = useState(1);

  const { frame, hello } = stream;
  const columns = frame?.columns ?? hello?.width ?? DEFAULT_COLUMNS;
  const rows = frame?.rows ?? hello?.height ?? DEFAULT_ROWS;
  const appName = hello?.app || app || "display";

  useEffect(() => {
    document.title = `${appName} · PixelHub`;
  }, [appName]);

  const screenshot = useCallback(() => {
    matrix.current?.saveDisplayed(appName).catch(reportError);
  }, [appName]);

  const rawScreenshot = frame
    ? () => {
        saveRaw(frame.rgb, frame.columns, frame.rows, appName).catch(reportError);
      }
    : null;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target)) return;
      const actions: Record<string, () => void> = {
        f: fullscreen.toggle,
        g: () => {
          update({ grid: !options.grid });
        },
        s: screenshot,
        "0": () => {
          update({ zoom: "fit" });
        },
        "+": () => {
          update({ zoom: stepZoom(cssZoom, 1) });
        },
        "=": () => {
          update({ zoom: stepZoom(cssZoom, 1) });
        },
        "-": () => {
          update({ zoom: stepZoom(cssZoom, -1) });
        },
      };
      const action = actions[event.key.toLowerCase()];
      if (!action) return;
      event.preventDefault();
      action();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [fullscreen.toggle, update, options.grid, screenshot, cssZoom]);

  const detail = `${appName} · ${columns}×${rows}${stream.dropped > 0 ? ` · ${stream.dropped} dropped` : ""}`;

  return (
    <main className={`fixed inset-0 bg-black ${controls.visible ? "" : "cursor-none"}`}>
      <h1 className="sr-only">PixelHub display: {appName}</h1>
      <MatrixCanvas
        ref={matrix}
        label={`LED matrix, ${columns} by ${rows} pixels, showing ${appName}`}
        rgb={frame?.rgb ?? null}
        columns={columns}
        rows={rows}
        zoom={options.zoom}
        led={options.led}
        gap={options.gap}
        grid={options.grid}
        glow={options.glow}
        brightness={brightnessFactor(hello?.brightness ?? 100, options.brightness)}
        dimmed={stream.link === "lost"}
        onZoomChange={setCssZoom}
      />
      <SignalOverlay stream={stream} />
      {options.controls && (
        <ControlBar
          options={options}
          onChange={update}
          cssZoom={cssZoom}
          fullscreen={fullscreenSupported ? fullscreen : null}
          onScreenshot={screenshot}
          onRawScreenshot={rawScreenshot}
          visible={controls.visible}
          hold={controls.hold}
          status={<LinkStatus link={stream.link} detail={detail} />}
        />
      )}
    </main>
  );
}
