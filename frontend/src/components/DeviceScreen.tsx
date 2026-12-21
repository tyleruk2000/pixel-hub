import { useEffect, useImperativeHandle, useMemo, useRef, useState, type PointerEvent, type Ref } from "react";
import type { OperatorEvent } from "../api/types";
import { gestureFrom, paperize, refreshDelayMs, toDisplayPixels, type PointerSample, type ScreenLook } from "../lib/devices";
import { decodeFrame, IDENTITY_LUT } from "../lib/frame";
import { saveRaw } from "../lib/screenshot";

export interface DeviceScreenHandle {
  /** Downloads the frame as the screen shows it (paper tones on e-paper), one pixel per pixel. */
  save(name: string): Promise<void>;
}

export interface DeviceScreenProps {
  readonly rgb: Uint8Array | null;
  readonly width: number;
  readonly height: number;
  /** `paper` (e-paper) or `panel` (LCD, OLED, AMOLED). LED matrices use `MatrixCanvas`. */
  readonly look: Exclude<ScreenLook, "led">;
  readonly label: string;
  /** E-paper: wait out the panel's minimum refresh interval before showing a new frame. */
  readonly minRefreshS?: number;
  /** E-paper: flash black, then the new image, as a full refresh does. */
  readonly flash?: boolean;
  /** Brightness 0–1 for emissive panels. */
  readonly brightness?: number;
  readonly dimmed?: boolean;
  /** Touch simulation: called with gestures in the display's own (upright) pixels. */
  readonly onGesture?: ((event: OperatorEvent) => void) | undefined;
  /** CSS length the screen (with its bezel) should not exceed in height, e.g. `70vh`. */
  readonly maxHeight?: string;
  readonly ref?: Ref<DeviceScreenHandle>;
}

const FLASH_MS = 320;

/**
 * A device's screen at its real resolution: plain square pixels, scaled to fit
 * (integer steps where they fit, crisp at any size), on paper or behind glass.
 */
export function DeviceScreen(props: DeviceScreenProps) {
  const { rgb, width, height, look, label, minRefreshS = 0, flash = false, brightness = 1, dimmed = false, onGesture, maxHeight, ref } =
    props;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [shown, setShown] = useState<{ rgb: Uint8Array; at: number } | null>(null);
  const [flashing, setFlashing] = useState(false);
  const press = useRef<PointerSample | null>(null);

  // E-paper latency: a new frame waits for the panel's minimum refresh interval.
  useEffect(() => {
    if (!rgb) return;
    const delay = look === "paper" ? refreshDelayMs(minRefreshS, shown?.at ?? null, Date.now()) : 0;
    const timers: number[] = [];
    const show = () => {
      if (look === "paper" && flash) {
        setFlashing(true);
        timers.push(window.setTimeout(() => {
          setFlashing(false);
        }, FLASH_MS));
      }
      setShown({ rgb, at: Date.now() });
    };
    timers.push(window.setTimeout(show, delay));
    return () => {
      for (const timer of timers) window.clearTimeout(timer);
    };
    // `shown` is read for its timestamp only; re-running on it would loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rgb, look, minRefreshS, flash]);

  const pixels = useMemo(() => {
    if (!shown || shown.rgb.length !== width * height * 3) return null;
    return look === "paper" ? paperize(shown.rgb) : shown.rgb;
  }, [shown, width, height, look]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    canvas.width = width;
    canvas.height = height;
    const image = ctx.createImageData(width, height);
    if (pixels) {
      decodeFrame(pixels, IDENTITY_LUT, image.data);
    } else {
      image.data.fill(look === "paper" ? 220 : 0);
      for (let i = 3; i < image.data.length; i += 4) image.data[i] = 255;
    }
    ctx.putImageData(image, 0, 0);
  }, [pixels, width, height, look]);

  useImperativeHandle(
    ref,
    () => ({
      save: async (name) => {
        if (pixels) await saveRaw(pixels, width, height, name);
      },
    }),
    [pixels, width, height],
  );

  const sample = (event: PointerEvent<HTMLCanvasElement>): PointerSample => {
    const point = toDisplayPixels(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect(), width, height);
    return { ...point, t: event.timeStamp };
  };

  const glass = look === "panel";
  const filter = [
    glass && brightness < 1 ? `brightness(${Math.max(0.08, brightness)})` : "",
    dimmed ? "saturate(0.35) brightness(0.5)" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div
      className={`mx-auto w-full ${
        glass
          ? "rounded-[10px] border border-hairline-strong bg-[#050506] p-[clamp(6px,2.5%,22px)] shadow-[0_0_0_1px_#000,0_10px_30px_rgba(0,0,0,0.6)]"
          : "rounded-[6px] border border-[#9b978c] bg-[#cfcbc0] p-[clamp(5px,2%,18px)] shadow-[inset_0_0_0_1px_#e6e2d8,0_8px_24px_rgba(0,0,0,0.45)]"
      }`}
      style={maxHeight ? { maxWidth: `calc(${maxHeight} * ${width / height})` } : undefined}
    >
      <div className="relative" style={{ aspectRatio: `${width} / ${height}` }}>
        <canvas
          ref={canvasRef}
          role="img"
          aria-label={label}
          className={`absolute inset-0 block h-full w-full ${onGesture ? "cursor-crosshair touch-none" : ""}`}
          style={{ imageRendering: "pixelated", filter: filter || undefined }}
          onPointerDown={
            onGesture
              ? (event) => {
                  event.currentTarget.setPointerCapture(event.pointerId);
                  press.current = sample(event);
                }
              : undefined
          }
          onPointerUp={
            onGesture
              ? (event) => {
                  const start = press.current;
                  press.current = null;
                  if (!start) return;
                  const gesture = gestureFrom(start, sample(event));
                  if (gesture) onGesture(gesture);
                }
              : undefined
          }
        />
        {flashing && <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-[#202124]" />}
      </div>
    </div>
  );
}
