/**
 * Any app as its own screen: the app's colour-screen layout rendered by the server at
 * about the widget's size (`screen`), or its LED matrix layout (`led`). The fallback that
 * makes every app usable on a dashboard before it has a native widget.
 */

import { useEffect, useRef, useState } from "react";
import { useDisplayStream } from "../../hooks/useDisplayStream";
import { frameRenderSize } from "../adapters";
import { option, useEnv, type WidgetProps } from "./context";
import { useSize } from "./useSize";

export function AppFrame({ widget }: WidgetProps) {
  const look = option(widget.options, "look", "screen");
  const { theme } = useEnv();
  const [box, size] = useSize();
  const wanted = look === "screen" ? frameRenderSize(size.width, size.height) : null;
  const nextProfile = wanted ? `${theme === "paper" ? "eink" : "lcd"}-${wanted.w}x${wanted.h}` : undefined;
  // A rotation briefly reports the old grid at the new viewport width. Keep
  // scaling the last frame until the layout settles instead of opening a socket
  // for each intermediate profile.
  const [profile, setProfile] = useState<string>();
  useEffect(() => {
    const timer = window.setTimeout(() => { setProfile(nextProfile); }, 120);
    return () => { window.clearTimeout(timer); };
  }, [nextProfile]);
  const ready = Boolean(widget.app) && (look === "led" || profile !== undefined);
  const stream = useDisplayStream({
    app: widget.app ?? undefined,
    profile: look === "screen" ? profile : undefined,
    monitor: true,
    paused: !ready,
  });
  const canvas = useRef<HTMLCanvasElement>(null);
  const frame = stream.frame;

  useEffect(() => {
    const element = canvas.current;
    if (!element || !frame) return;
    if (element.width !== frame.columns || element.height !== frame.rows) {
      element.width = frame.columns;
      element.height = frame.rows;
    }
    const ctx = element.getContext("2d");
    if (!ctx) return;
    const image = ctx.createImageData(frame.columns, frame.rows);
    const out = image.data;
    for (let i = 0, j = 0; i < frame.rgb.length; i += 3, j += 4) {
      out[j] = frame.rgb[i] ?? 0;
      out[j + 1] = frame.rgb[i + 1] ?? 0;
      out[j + 2] = frame.rgb[i + 2] ?? 0;
      out[j + 3] = 255;
    }
    ctx.putImageData(image, 0, 0);
  }, [frame]);

  if (!widget.app) return <p className="w-empty">Choose an app in the widget settings.</p>;
  const scale = frame ? Math.min(size.width / frame.columns, size.height / frame.rows) : 1;
  const pixelScale = look === "led" && scale >= 1 ? Math.floor(scale) : scale;
  return (
    <div ref={box} className="frame" data-look={look}>
      {frame ? (
        <canvas
          ref={canvas}
          role="img"
          aria-label={`${widget.title ?? widget.app} as shown on a screen`}
          style={{ width: frame.columns * pixelScale, height: frame.rows * pixelScale }}
        />
      ) : (
        <p className="w-empty">{stream.link === "lost" ? "Reconnecting" : "Starting the app"}</p>
      )}
    </div>
  );
}
