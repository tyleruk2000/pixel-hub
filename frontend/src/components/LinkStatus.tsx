import type { Link } from "../hooks/useDisplayStream";
import { Lamp } from "./panel";

const TEXT: Record<Link, string> = { live: "Connected", lost: "Signal lost", connecting: "Connecting" };
const COLOUR = { live: "green", lost: "red", connecting: "amber" } as const;

/** Lamp plus label for the display link; announced politely to screen readers. */
export function LinkStatus({ link, detail }: { readonly link: Link; readonly detail?: string | undefined }) {
  return (
    <span role="status" className="inline-flex flex-wrap items-center gap-2 font-mono text-[11px] uppercase tracking-[0.14em]">
      <Lamp on colour={COLOUR[link]} />
      <span className={link === "live" ? "text-ink" : link === "lost" ? "text-red" : "text-amber"}>{TEXT[link]}</span>
      {detail && <span className="text-ink-faint">{detail}</span>}
    </span>
  );
}
