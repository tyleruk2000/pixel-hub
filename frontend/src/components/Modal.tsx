import { useEffect, useRef, type ReactNode } from "react";

/** A modal dialog (native <dialog>): Escape and the close button dismiss it. */
export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
}: {
  readonly open: boolean;
  readonly title: string;
  readonly onClose: () => void;
  readonly children: ReactNode;
  readonly footer?: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      aria-labelledby="modal-title"
      onClose={onClose}
      className="surface m-auto w-[min(36rem,calc(100vw-2rem))] max-h-[calc(100dvh-2rem)] overflow-y-auto rounded-sm p-0 text-ink backdrop:bg-black/70"
    >
      <header className="flex min-h-11 items-center justify-between gap-3 border-b border-hairline px-4 py-2">
        <h2 id="modal-title" className="label-engraved text-ink-dim">
          {title}
        </h2>
        <button type="button" onClick={onClose} aria-label="Close" className="px-1 font-mono text-sm text-ink-faint hover:text-ink">
          ✕
        </button>
      </header>
      <div className="p-4">{children}</div>
      {footer && <footer className="flex flex-wrap justify-end gap-2 border-t border-hairline px-4 py-3">{footer}</footer>}
    </dialog>
  );
}
