import { useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { BACKUP_URL } from "../../api/endpoints";
import type { BackupContents, RestoreResult } from "../../api/types";
import { useApi } from "../../hooks/useApi";
import { restoreSummary } from "../../lib/backup";
import { Modal } from "../Modal";
import { Button, Loading, Notice, Panel } from "../ui";

type Message = { readonly tone: "ok" | "error"; readonly text: string; readonly notes?: readonly string[] };

export function BackupPanel({ onRestored }: { readonly onRestored: () => void }) {
  const { api } = useApi();
  const file = useRef<HTMLInputElement>(null);
  const [message, setMessage] = useState<Message | null>(null);
  const [busy, setBusy] = useState(false);
  const [contents, setContents] = useState<BackupContents | null>(null);
  const [open, setOpen] = useState(false);

  const showContents = () => {
    setOpen(true);
    if (!contents) api.backupContents().then(setContents, () => undefined);
  };

  const restore = (selected: File | undefined) => {
    if (!selected) return;
    setMessage(null);
    if (selected.size > 1_000_000) {
      setMessage({ tone: "error", text: "That file is too large to be a PixelHub backup." });
      return;
    }
    selected
      .text()
      .then((text) => {
        let parsed: unknown;
        try {
          parsed = JSON.parse(text);
        } catch {
          throw new ApiError(400, "That file is not JSON.");
        }
        if (!window.confirm("Replace the settings in this backup? Credentials and certificates are kept.")) return null;
        setBusy(true);
        return api.restore(parsed);
      })
      .then((result: RestoreResult | null) => {
        if (!result) return;
        const summary = restoreSummary(result);
        setMessage({ tone: "ok", text: summary.text, notes: summary.notes });
        onRestored();
      })
      .catch((e: unknown) => {
        const detail = e instanceof ApiError && Object.keys(e.fieldErrors).length ? ` ${Object.entries(e.fieldErrors).slice(0, 3).map(([k, v]) => `${k}: ${v}`).join("; ")}` : "";
        setMessage({ tone: "error", text: `Nothing was changed. ${e instanceof Error ? e.message : String(e)}${detail}` });
      })
      .finally(() => {
        setBusy(false);
        if (file.current) file.current.value = "";
      });
  };

  return (
    <Panel title="Backup & restore" id="backup">
      <p className="mb-4 text-sm leading-relaxed text-ink-dim">
        Back up your displays, apps, schedules and integrations in one JSON file. PixelHub leaves out stored
        credentials and validates the whole file before restoring settings.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={showContents}>
          Download backup…
        </Button>
        <input ref={file} id="restore-file" type="file" accept="application/json,.json" className="sr-only" onChange={(e) => { restore(e.target.files?.[0]); }} />
        <Button busy={busy} onClick={() => file.current?.click()}>
          Restore from file…
        </Button>
      </div>
      {message && (
        <Notice tone={message.tone} className="mt-3">
          {message.text}
          {message.notes && message.notes.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-amber">
              {message.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          )}
        </Notice>
      )}
      <Modal
        open={open}
        title="Download a backup"
        onClose={() => { setOpen(false); }}
        footer={
          <>
            <Button variant="ghost" onClick={() => { setOpen(false); }}>
              Cancel
            </Button>
            <a
              href={BACKUP_URL}
              download
              onClick={() => { setOpen(false); }}
              className="inline-flex h-10 items-center rounded-xs border border-amber-dim bg-panel-800 px-4 font-mono text-[11px] uppercase tracking-[0.14em] text-amber hover:border-amber hover:bg-panel-700"
            >
              Download
            </a>
          </>
        }
      >
        {!contents ? (
          <Loading />
        ) : (
          <div className="grid gap-5 sm:grid-cols-2">
            <p className="text-sm leading-relaxed text-ink sm:col-span-2">
              <strong>Keep this file private.</strong> It includes your location, URLs and plain header values.
              Use named credentials for secret headers and keep secrets out of URLs.
            </p>
            <section aria-labelledby="backup-included">
              <h3 id="backup-included" className="label-engraved mb-2 text-green">Included</h3>
              <ul className="flex flex-col gap-1.5 text-sm text-ink-dim">
                {contents.included.map((line) => (
                  <li key={line} className="flex gap-2"><span aria-hidden="true" className="text-green">+</span>{line}</li>
                ))}
              </ul>
            </section>
            <section aria-labelledby="backup-excluded">
              <h3 id="backup-excluded" className="label-engraved mb-2 text-amber">Never included</h3>
              <ul className="flex flex-col gap-1.5 text-sm text-ink-dim">
                {contents.excluded.map((line) => (
                  <li key={line} className="flex gap-2"><span aria-hidden="true" className="text-amber">−</span>{line}</li>
                ))}
              </ul>
            </section>
            <p className="text-xs leading-relaxed text-ink-faint sm:col-span-2">
              Backup format version {contents.version}. Restoring an older backup leaves missing settings unchanged.
              To move stored credentials too, stop PixelHub and copy the data directory securely.
            </p>
          </div>
        )}
      </Modal>
    </Panel>
  );
}
