import { useEffect, useImperativeHandle, useMemo, useRef, type Ref } from "react";
import { useDeviceSize } from "../hooks/useDeviceSize";
import { computeLayout, type Zoom } from "../lib/layout";
import type { LedShape } from "../lib/options";
import { MatrixRenderer } from "../lib/renderer";
import { saveDisplayed } from "../lib/screenshot";

export interface MatrixHandle {
  /** Downloads a PNG of the matrix exactly as currently displayed. */
  saveDisplayed(app: string): Promise<void>;
}

export interface MatrixCanvasProps {
  readonly rgb: Uint8Array | null;
  readonly columns: number;
  readonly rows: number;
  readonly zoom: Zoom;
  readonly led: LedShape;
  readonly gap: boolean;
  readonly grid: boolean;
  readonly glow: boolean;
  /** Combined brightness factor, 0–1. */
  readonly brightness: number;
  /** Shown dimmed, e.g. while the signal is lost. */
  readonly dimmed?: boolean;
  /** Reports the effective CSS pixels per LED after layout. */
  readonly onZoomChange?: (cssZoom: number) => void;
  readonly ref?: Ref<MatrixHandle>;
  readonly label: string;
}

const GLOW_OPACITY = 0.6;
/** Blur radius in LED cells. */
const GLOW_RADIUS = 0.9;

/**
 * The virtual LED matrix. Fills its parent, letterboxed on black, and only
 * redraws when the frame, geometry or a view option changes.
 */
export function MatrixCanvas(props: MatrixCanvasProps) {
  const { rgb, columns, rows, zoom, led, gap, grid, glow, brightness, dimmed = false, onZoomChange, ref, label } =
    props;
  const viewport = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const glowRef = useRef<HTMLCanvasElement>(null);
  const renderer = useRef<MatrixRenderer | null>(null);
  const size = useDeviceSize(viewport);

  const layout = useMemo(
    () =>
      size &&
      computeLayout({
        viewportWidth: size.width,
        viewportHeight: size.height,
        devicePixelRatio: size.devicePixelRatio,
        columns,
        rows,
        zoom,
      }),
    [size, columns, rows, zoom],
  );

  useEffect(() => {
    if (!layout || !canvasRef.current || !glowRef.current) return;
    renderer.current ??= new MatrixRenderer(canvasRef.current, glowRef.current);
    renderer.current.render({ rgb, columns, rows, layout, led, gap, grid, brightness });
  }, [layout, rgb, columns, rows, led, gap, grid, brightness]);

  useEffect(() => {
    if (layout) onZoomChange?.(layout.cssZoom);
  }, [layout, onZoomChange]);

  useImperativeHandle(
    ref,
    () => ({
      saveDisplayed: async (app) => {
        const canvas = canvasRef.current;
        const glowCanvas = glowRef.current;
        if (!canvas || !glowCanvas || !layout) return;
        const glowStyle = glow ? { blurPx: layout.cell * GLOW_RADIUS, opacity: GLOW_OPACITY } : null;
        await saveDisplayed(canvas, glowCanvas, glowStyle, app);
      },
    }),
    [glow, layout],
  );

  const placement = layout
    ? { left: layout.offsetX, top: layout.offsetY, width: layout.cssWidth, height: layout.cssHeight }
    : { visibility: "hidden" as const };

  return (
    <div ref={viewport} className="relative h-full w-full overflow-auto bg-black">
      <div
        className="absolute transition-[filter] duration-700"
        style={{ ...placement, filter: dimmed ? "brightness(0.38) saturate(0.35)" : undefined }}
      >
        <canvas
          ref={canvasRef}
          role="img"
          aria-label={label}
          className="block h-full w-full"
          style={{ imageRendering: "pixelated" }}
        />
        <canvas
          ref={glowRef}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 h-full w-full"
          style={{
            display: glow ? "block" : "none",
            opacity: GLOW_OPACITY,
            mixBlendMode: "screen",
            filter: layout ? `blur(${layout.cssZoom * GLOW_RADIUS}px) saturate(1.25)` : undefined,
          }}
        />
      </div>
    </div>
  );
}
