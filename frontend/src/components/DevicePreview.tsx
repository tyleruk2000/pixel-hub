import type { ReactNode, Ref } from "react";
import type { OperatorEvent } from "../api/types";
import { useDisplayStream, type DisplayStream } from "../hooks/useDisplayStream";
import { screenLook, technologyLabel } from "../lib/devices";
import { brightnessFactor } from "../lib/frame";
import { DeviceScreen, type DeviceScreenHandle } from "./DeviceScreen";
import { MatrixCanvas } from "./MatrixCanvas";
import { SignalOverlay } from "./SignalOverlay";

export interface ScreenOptions {
  readonly flash?: boolean;
  readonly latency?: boolean;
  readonly onGesture?: ((event: OperatorEvent) => void) | undefined;
  readonly maxHeight?: string;
  readonly screen?: Ref<DeviceScreenHandle>;
}

/** The right screen for what the stream's hello says the display is (LED, paper or panel). */
export function StreamScreen({ stream, label, options = {} }: { readonly stream: DisplayStream; readonly label: string; readonly options?: ScreenOptions }) {
  const { frame, hello } = stream;
  const display = hello?.display;
  const width = frame?.columns ?? hello?.width ?? 128;
  const height = frame?.rows ?? hello?.height ?? 64;
  const look = display ? screenLook(display.technology) : "led";
  const showing = hello?.app ?? "display";
  const description = `${label}: ${showing}, ${width} by ${height} pixels`;
  if (look === "led") {
    return (
      <div className="relative mx-auto bg-black" style={{ aspectRatio: `${width} / ${height}`, maxWidth: options.maxHeight ? `calc(${options.maxHeight} * ${width / height})` : undefined }}>
        <MatrixCanvas
          label={description}
          rgb={frame?.rgb ?? null}
          columns={width}
          rows={height}
          zoom="fit"
          led="round"
          gap
          grid={false}
          glow={false}
          brightness={brightnessFactor(hello?.brightness ?? 100, 100)}
          dimmed={stream.link === "lost"}
        />
        <SignalOverlay stream={stream} compact />
      </div>
    );
  }
  return (
    <div className="relative">
      <DeviceScreen
        rgb={frame?.rgb ?? null}
        width={width}
        height={height}
        look={look}
        label={description}
        minRefreshS={options.latency ? (display?.min_refresh_interval_s ?? 0) : 0}
        flash={options.flash ?? false}
        brightness={(hello?.brightness ?? 100) / 100}
        dimmed={stream.link === "lost"}
        onGesture={options.onGesture}
        {...(options.maxHeight !== undefined && { maxHeight: options.maxHeight })}
        {...(options.screen !== undefined && { ref: options.screen })}
      />
      <SignalOverlay stream={stream} compact />
    </div>
  );
}

/** A framed live preview of one display target, exactly as its pixels show it. */
export function DevicePreview({
  target,
  label,
  footer,
  options,
}: {
  readonly target: string;
  readonly label: string;
  readonly footer?: ReactNode;
  readonly options?: ScreenOptions;
}) {
  const stream = useDisplayStream({ target, monitor: true });
  const { frame, hello } = stream;
  const display = hello?.display;
  const width = frame?.columns ?? hello?.width;
  const height = frame?.rows ?? hello?.height;
  return (
    <figure className="flex min-w-0 flex-col">
      <div className="bg-panel-950 p-3 sm:p-4">
        <StreamScreen stream={stream} label={label} options={{ maxHeight: "52vh", ...options }} />
      </div>
      <figcaption className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline px-3 py-2 font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-faint">
        <span className="min-w-0 truncate">
          <span className={stream.link === "live" ? "text-green" : stream.link === "lost" ? "text-red" : "text-amber"}>
            {stream.link === "live" ? "● Connected" : stream.link === "lost" ? "● Lost" : "● Linking"}
          </span>
          {" · "}
          {hello?.app ?? "—"}
          {width && height ? ` · ${width}×${height}` : ""}
          {display ? ` · ${technologyLabel(display.technology)} · ${display.pixel_format}` : ""}
        </span>
        {footer}
      </figcaption>
    </figure>
  );
}
