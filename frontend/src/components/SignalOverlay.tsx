import type { DisplayStream } from "../hooks/useDisplayStream";
import { useNow } from "../hooks/useNow";
import { formatAge } from "../lib/format";

function retryText(stream: DisplayStream, now: number): string {
  if (stream.state.kind !== "waiting") return "Connecting";
  const seconds = Math.max(1, Math.ceil((stream.state.retryAt - now) / 1000));
  return `Retrying in ${seconds} s`;
}

interface OverlayProps {
  readonly stream: DisplayStream;
  /** Smaller type for embedded previews. */
  readonly compact?: boolean;
}

/**
 * Link-state annotations over the matrix: a centred "NO SIGNAL" plate before
 * the first frame, and a compact "SIGNAL LOST" tag (with frame age) while the
 * last frame is held. Renders nothing while live.
 */
export function SignalOverlay(props: OverlayProps) {
  // Mounted only while not live, so its clock starts fresh on every outage.
  return props.stream.link === "live" ? null : <Outage {...props} />;
}

function Outage({ stream, compact = false }: OverlayProps) {
  const { frame } = stream;
  const now = useNow(500);

  if (!frame) {
    return (
      <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-4">
        <div
          role="status"
          className={`surface flex flex-col items-center rounded-xs bg-panel-950/90 ${compact ? "gap-2 px-5 py-3.5" : "gap-3 px-8 py-6"}`}
        >
          <span className={`font-mono tracking-[0.4em] text-amber ${compact ? "text-base" : "text-2xl sm:text-3xl"}`}>
            NO&nbsp;SIGNAL
          </span>
          <span className="h-px w-full bg-hairline" />
          <span className="label-engraved text-ink-dim">{retryText(stream, now)} · /ws/display</span>
        </div>
      </div>
    );
  }

  return (
    <div
      role="status"
      className={`surface pointer-events-none absolute flex items-center gap-2.5 rounded-xs bg-panel-950/90 font-mono uppercase tracking-[0.14em] ${
        compact ? "left-2 top-2 px-2 py-1.5 text-[10px]" : "left-3 top-3 px-3 py-2 text-[11px]"
      }`}
    >
      <span aria-hidden="true" className="size-1.5 animate-pulse rounded-xs bg-red shadow-[0_0_6px_var(--color-red)]" />
      <span className="text-red">Signal lost</span>
      <span className="text-ink-faint">·</span>
      <span className="text-ink-dim">{retryText(stream, now)}</span>
      <span className="text-ink-faint">·</span>
      <span className="text-ink-dim tabular-nums">Frame {formatAge(now - frame.receivedAt)} old</span>
    </div>
  );
}
