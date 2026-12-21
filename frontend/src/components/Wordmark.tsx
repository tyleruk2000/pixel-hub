/** Lit cells of the 5×5 logo glyph: a small "P" on an LED grid. */
const LIT = new Set([0, 1, 2, 3, 5, 9, 10, 11, 12, 13, 15, 20]);

/** Product mark: a tiny LED glyph and the engraved name. */
export function Wordmark() {
  return (
    <a href="/" className="flex items-center gap-3 rounded-xs" aria-label="PixelHub home">
      <svg viewBox="0 0 25 25" className="size-5" aria-hidden="true">
        {Array.from({ length: 25 }, (_, i) => (
          <rect
            key={i}
            x={(i % 5) * 5 + 0.75}
            y={Math.floor(i / 5) * 5 + 0.75}
            width="3.5"
            height="3.5"
            rx="0.6"
            className={LIT.has(i) ? "fill-amber" : "fill-panel-700"}
          />
        ))}
      </svg>
      <span className="font-mono text-sm font-medium tracking-[var(--tracking-wordmark)] text-ink">PIXELHUB</span>
    </a>
  );
}
