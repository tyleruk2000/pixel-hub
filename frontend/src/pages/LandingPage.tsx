import { useEffect } from "react";
import { LinkStatus } from "../components/LinkStatus";
import { MatrixCanvas } from "../components/MatrixCanvas";
import { SignalOverlay } from "../components/SignalOverlay";
import { Wordmark } from "../components/Wordmark";
import { useDisplayStream } from "../hooks/useDisplayStream";
import { brightnessFactor } from "../lib/frame";

const DEFAULT_COLUMNS = 128;
const DEFAULT_ROWS = 64;

const linkButton =
  "inline-flex h-10 items-center gap-3 rounded-xs border px-4 font-mono text-xs uppercase tracking-[0.16em] transition-colors";

function Readout({ label, value }: { readonly label: string; readonly value: string }) {
  return (
    <div className="flex flex-col gap-1.5 bg-panel-900 px-4 py-3">
      <dt className="label-engraved">{label}</dt>
      <dd className="truncate font-mono text-sm text-ink tabular-nums">{value}</dd>
    </div>
  );
}

/** Phase 1 front page: identity, live preview, and the way to the display. */
export function LandingPage() {
  const stream = useDisplayStream({});
  const { frame, hello } = stream;
  const columns = frame?.columns ?? hello?.width ?? DEFAULT_COLUMNS;
  const rows = frame?.rows ?? hello?.height ?? DEFAULT_ROWS;

  useEffect(() => {
    document.title = "PixelHub";
  }, []);

  return (
    <div className="flex min-h-full flex-col">
      <header className="border-b border-hairline bg-panel-900">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Wordmark />
          <LinkStatus link={stream.link} />
        </div>
      </header>

      <main className="graticule flex flex-1 items-center">
        <div className="mx-auto grid w-full max-w-6xl items-center gap-12 px-4 py-14 sm:px-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:py-24">
          <section className="flex flex-col gap-7">
            <p className="label-engraved text-amber-dim">Local-first LED matrix platform</p>
            <h1 className="text-4xl font-semibold leading-[1.05] tracking-tight text-ink text-balance sm:text-5xl">
              Your world, one pixel at a time.
            </h1>
            <p className="max-w-md text-[15px] leading-relaxed text-ink-dim">
              PixelHub drives a HUB75 LED matrix from a Raspberry Pi and mirrors it, pixel for pixel, on any screen
              in the house. Local-first: no cloud, no account, nothing leaves your network.
            </p>
            <div className="flex flex-wrap gap-3">
              <a
                href="/display/matrix"
                className={`${linkButton} border-amber-dim bg-panel-800 text-amber hover:border-amber hover:bg-panel-700`}
              >
                Open display <span aria-hidden="true">→</span>
              </a>
              <a
                href="/display/matrix?controls=0"
                className={`${linkButton} border-hairline text-ink-dim hover:border-hairline-strong hover:text-ink`}
              >
                Kiosk mode
              </a>
            </div>
          </section>

          <section aria-labelledby="preview-heading" className="surface rounded-sm">
            <div className="flex items-center justify-between border-b border-hairline px-4 py-2.5">
              <h2 id="preview-heading" className="label-engraved">
                Virtual matrix · Live preview
              </h2>
              <span className="label-engraved">{`${columns}×${rows}`}</span>
            </div>
            <div className="bg-panel-950 p-3 sm:p-4">
              <div className="relative border border-black shadow-[0_0_0_1px_var(--color-hairline)]" style={{ aspectRatio: `${columns} / ${rows}` }}>
                <MatrixCanvas
                  label={`Live preview of the LED matrix, ${columns} by ${rows} pixels`}
                  rgb={frame?.rgb ?? null}
                  columns={columns}
                  rows={rows}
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
            </div>
            <dl className="grid grid-cols-2 gap-px border-t border-hairline bg-hairline sm:grid-cols-4">
              <Readout label="App" value={hello?.app || "—"} />
              <Readout label="Geometry" value={hello ? `${hello.width} × ${hello.height}` : "—"} />
              <Readout label="Brightness" value={hello ? `${hello.brightness} %` : "—"} />
              <Readout label="Protocol" value={hello ? `v${hello.protocol}` : "—"} />
            </dl>
          </section>
        </div>
      </main>

      <footer className="border-t border-hairline">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-4 sm:px-6">
          <span className="label-engraved">Phase 1 · Read-only · Runs on your network</span>
          <span className="label-engraved">
            Display endpoint <span className="text-ink-dim">/display/matrix</span>
          </span>
        </div>
      </footer>
    </div>
  );
}
