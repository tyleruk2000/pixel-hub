import { useRef } from "react";
import { Button } from "./ui";

export function InstallHelp() {
  const dialog = useRef<HTMLDialogElement>(null);
  if (window.matchMedia("(display-mode: standalone)").matches) return null;
  return <>
    <Button className="min-h-11" onClick={() => { dialog.current?.showModal(); }}>Install help</Button>
    <dialog ref={dialog} aria-labelledby="install-title"
      className="surface m-auto w-[calc(100%-2rem)] max-w-sm rounded-sm text-sm leading-relaxed text-ink-dim backdrop:bg-black/75">
      <h2 id="install-title" className="border-b border-hairline p-4 text-lg font-semibold text-ink">Install PixelHub</h2>
      <div className="flex flex-col gap-4 p-4">
        {!window.isSecureContext && <p className="text-amber">
          Open PixelHub over trusted HTTPS first. <a className="underline" href="/settings#https">Set up HTTPS</a>
        </p>}
        <p><strong className="text-ink">iPhone or iPad</strong><br />In Safari, tap Share → Add to Home Screen. Turn on Open as Web App if offered, then tap Add.</p>
        <p><strong className="text-ink">Android or desktop</strong><br />Open your browser menu and choose Install or Add to Home Screen, if available.</p>
        <p>Keep your hub on a trusted network. Controls need a live connection.</p>
        <Button variant="primary" onClick={() => { dialog.current?.close(); }}>Close</Button>
      </div>
    </dialog>
  </>;
}
