import type { ReactNode } from "react";
import { useDisplayStream } from "../hooks/useDisplayStream";
import { brightnessFactor } from "../lib/frame";
import { MatrixCanvas } from "./MatrixCanvas";
import { SignalOverlay } from "./SignalOverlay";

const DEFAULT_COLUMNS = 128;
const DEFAULT_ROWS = 64;

/**
 * A framed live emulator: the main display (no `app`) or a preview of one app.
 * `brightness` previews a local value (e.g. while a slider is dragged).
 */
export function MatrixPreview({
  app,
  label,
  footer,
  brightness,
}: {
  readonly app?: string;
  readonly label: string;
  readonly footer?: ReactNode;
  readonly brightness?: number;
}) {
  const stream = useDisplayStream({ app, monitor: true });
  const { frame, hello } = stream;
  const columns = frame?.columns ?? hello?.width ?? DEFAULT_COLUMNS;
  const rows = frame?.rows ?? hello?.height ?? DEFAULT_ROWS;
  const showing = hello?.app ?? app ?? "display";
  return (
    <figure className="flex min-w-0 flex-col">
      <div className="bg-panel-950 p-2 sm:p-3">
        <div
          className="relative mx-auto max-h-[60vh] bg-black"
          style={{ aspectRatio: `${columns} / ${rows}`, maxWidth: `calc(60vh * ${columns / rows})` }}
        >
          <MatrixCanvas
            label={`${label}: ${showing}, ${columns} by ${rows} pixels`}
            rgb={frame?.rgb ?? null}
            columns={columns}
            rows={rows}
            zoom="fit"
            led="round"
            gap
            grid={false}
            glow={false}
            brightness={brightnessFactor(brightness ?? hello?.brightness ?? 100, 100)}
            dimmed={stream.link === "lost"}
          />
          <SignalOverlay stream={stream} compact />
        </div>
      </div>
      <figcaption className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline px-3 py-2 font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-faint">
        <span className="truncate">
          <span className={stream.link === "live" ? "text-green" : stream.link === "lost" ? "text-red" : "text-amber"}>
            {stream.link === "live" ? "● Connected" : stream.link === "lost" ? "● Lost" : "● Linking"}
          </span>{" "}
          · {showing} · {columns}×{rows}
        </span>
        {footer}
      </figcaption>
    </figure>
  );
}
