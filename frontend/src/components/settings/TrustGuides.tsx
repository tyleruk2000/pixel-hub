import { useState } from "react";
import { CA_CERT_URL } from "../../api/endpoints";
import { guessPlatform, TRUST_GUIDES, type PlatformId } from "../../lib/trust";

/** Step-by-step instructions to trust the local CA, one tab per platform. */
export function TrustGuides({ fingerprint }: { readonly fingerprint: string | null }) {
  const [active, setActive] = useState<PlatformId>(() => guessPlatform(navigator.userAgent));
  const guide = TRUST_GUIDES.find((g) => g.id === active) ?? TRUST_GUIDES[0];
  if (!guide) return null;
  return (
    <section aria-labelledby="trust-title" className="border-t border-hairline pt-4">
      <h3 id="trust-title" className="label-engraved mb-1 text-ink-dim">Trust the certificate on your devices</h3>
      <p className="mb-3 text-xs leading-relaxed text-ink-faint">
        Once per device and browser. Before trusting, check that the SHA-256 fingerprint matches
        {fingerprint ? " the one above" : ""}: then nobody swapped the file on the way.{" "}
        <a href={CA_CERT_URL} download className="text-amber underline-offset-4 hover:underline">Download it here</a>.
      </p>
      <div role="tablist" aria-label="Platform" className="mb-3 flex flex-wrap gap-1">
        {TRUST_GUIDES.map((g) => (
          <button
            key={g.id}
            type="button"
            role="tab"
            id={`trust-tab-${g.id}`}
            aria-selected={g.id === guide.id}
            aria-controls="trust-panel"
            onClick={() => { setActive(g.id); }}
            className={`h-8 rounded-xs border px-2.5 font-mono text-[10.5px] uppercase tracking-[0.12em] transition-colors ${
              g.id === guide.id ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-800 text-ink-dim hover:text-ink"
            }`}
          >
            {g.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="trust-panel" aria-labelledby={`trust-tab-${guide.id}`} className="flex flex-col gap-3">
        <ol className="flex list-decimal flex-col gap-1.5 pl-5 text-sm leading-relaxed text-ink-dim marker:font-mono marker:text-ink-faint">
          {guide.steps.map((step) => <li key={step}>{step}</li>)}
        </ol>
        {guide.commands && (
          <div className="flex flex-col gap-1">
            <p className="label-engraved text-ink-faint">Or from a terminal</p>
            {guide.commands.map((command) => (
              <pre key={command} className="whitespace-pre-wrap break-all border border-hairline bg-panel-950 px-3 py-2 font-mono text-[11px] text-ink">{command}</pre>
            ))}
          </div>
        )}
        {guide.note && <p className="text-xs leading-relaxed text-ink-faint">{guide.note}</p>}
      </div>
    </section>
  );
}
