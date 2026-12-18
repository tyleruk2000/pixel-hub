/** Keep subscriptions on this machine. Only selected RSS sources enter the settings draft. */
import { useRef, useState } from "react";
import type { CustomSource, RssSource } from "../../api/integrations";
import { MAX_SOURCES, isPrivateHost, sourceId } from "../../lib/integrations";
import { Button, Notice } from "../ui";

const MAX_BYTES = 1_000_000;
const MAX_OUTLINES = 2_000;
type Feed = Pick<RssSource, "name" | "url">;

function feedUrl(raw: string): string | null {
  if (!/^https?:\/\//i.test(raw) || /[\s\\]/.test(raw) || raw.length > 2048) return null;
  try {
    const url = new URL(raw);
    if (url.username || url.password || isPrivateHost(url.href)) return null;
    url.hash = "";
    return url.href.length <= 2048 ? url.href : null;
  } catch {
    return null;
  }
}

function parse(xml: string): { feeds: Feed[]; skipped: number } {
  // Refuse DTDs, entities and stylesheets before XML parsing. Never attach document nodes.
  if (/<!DOCTYPE|<!ENTITY|<\?xml-stylesheet/i.test(xml)) {
    throw new Error("Choose an OPML export without a DTD, custom entities or stylesheets.");
  }
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  const body = doc.querySelector("opml > body");
  if (doc.documentElement.localName !== "opml" || !body || doc.querySelector("parsererror")) {
    throw new Error("Choose a valid OPML subscription list.");
  }
  const outlines = body.querySelectorAll("outline");
  if (outlines.length > MAX_OUTLINES) throw new Error("Choose an export with at most 2,000 outlines.");
  const feeds = new Map<string, Feed>();
  let skipped = 0;
  for (const outline of outlines) {
    const raw = outline.getAttribute("xmlUrl") ?? outline.getAttribute("xmlurl");
    if (raw === null) continue;
    const url = feedUrl(raw.trim());
    if (!url || feeds.has(url)) {
      skipped++;
      continue;
    }
    const name = outline.getAttribute("title")?.trim() || outline.getAttribute("text")?.trim() || new URL(url).hostname;
    feeds.set(url, { name: Array.from(name).slice(0, 40).join(""), url });
  }
  return { feeds: Array.from(feeds.values()), skipped };
}

export function OpmlImport({ sources, onImport }: {
  readonly sources: readonly CustomSource[];
  readonly onImport: (added: readonly RssSource[]) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [review, setReview] = useState<ReturnType<typeof parse> | null>(null);
  const [selected, setSelected] = useState<readonly string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const remaining = MAX_SOURCES - sources.length;
  const existing = new Set(sources.flatMap((source) => source.kind === "rss" ? [feedUrl(source.url)] : []));
  const feeds = review?.feeds.filter((feed) => !existing.has(feed.url)) ?? [];
  const skipped = review ? review.skipped + review.feeds.length - feeds.length : 0;
  const chosen = feeds.filter((feed) => selected.includes(feed.url));

  const read = async (file: File) => {
    setBusy(true);
    setReview(null);
    setSelected([]);
    setError("");
    try {
      if (file.size > MAX_BYTES) throw new Error("Choose an OPML file up to 1 MB.");
      setReview(parse(await file.text()));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not read this OPML file.");
    } finally {
      setBusy(false);
    }
  };

  const apply = () => {
    const taken = sources.map((source) => source.id);
    const additions = chosen.map(({ name, url }): RssSource => {
      const id = sourceId(name, taken);
      taken.push(id);
      return { kind: "rss", id, name, url, allow_private: false, interval_s: 900, max_items: 10 };
    });
    onImport(additions);
    setReview(null);
  };

  return (
    <div className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <input ref={input} type="file" className="hidden" aria-label="OPML file" accept=".opml,.xml"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void read(file);
            event.target.value = "";
          }} />
        <Button size="sm" busy={busy} disabled={!remaining} onClick={() => { input.current?.click(); }}>Import OPML</Button>
        <span className="text-xs text-ink-dim">{remaining ? "Review RSS and Atom feeds before saving." : "All 32 source slots are in use."}</span>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {review && (feeds.length === 0 ? <Notice tone="info">No new public feeds in this file. Check for duplicates or local URLs.</Notice> : (
        <fieldset className="min-w-0 rounded-xs border border-hairline bg-panel-950/40 p-3">
          <legend className="label-engraved px-1 text-ink">Review feeds</legend>
          <p className="text-xs leading-relaxed text-ink-dim">Choose up to {remaining}. URLs are saved in plain text. Skip private links and tokens.</p>
          <div className="my-3 max-h-64 overflow-y-auto">
            {feeds.map(({ name, url }) => (
              <label key={url} className="flex cursor-pointer items-start gap-3 border-t border-hairline py-2">
                <input type="checkbox" checked={selected.includes(url)} className="mt-1 size-4 shrink-0 accent-amber"
                  disabled={chosen.length >= remaining && !selected.includes(url)}
                  onChange={(e) => { setSelected(e.target.checked ? [...selected, url] : selected.filter((v) => v !== url)); }} />
                <span className="min-w-0 text-sm text-ink [overflow-wrap:anywhere]">
                  <bdi>{name}</bdi>
                  <span dir="ltr" className="block font-mono text-xs text-ink-dim">{url}</span>
                </span>
              </label>
            ))}
          </div>
          {skipped > 0 && <p className="mb-3 text-xs text-ink-dim">Skipped {skipped} duplicate or unsupported {skipped === 1 ? "link" : "links"}.</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" size="sm" disabled={!chosen.length || chosen.length > remaining} onClick={apply}>Import selected</Button>
            <Button size="sm" variant="ghost" onClick={() => { setReview(null); }}>Cancel</Button>
            <span className="ml-auto font-mono text-xs text-ink-dim" aria-live="polite">{chosen.length} selected</span>
          </div>
        </fieldset>
      ))}
    </div>
  );
}
