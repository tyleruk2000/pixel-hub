import type { ReactNode } from "react";
import { Wordmark } from "../components/Wordmark";

/** Centred panel for the optional first-run preferences. */
export function SetupLayout({ kicker, title, children }: { readonly kicker: string; readonly title: string; readonly children: ReactNode }) {
  return (
    <div className="graticule flex min-h-full flex-col">
      <header className="flex h-12 items-center sm:h-14 border-b border-hairline bg-panel-900 px-4 sm:px-6">
        <Wordmark />
      </header>
      <main className="flex flex-1 items-start justify-center px-3 py-3 sm:items-center sm:py-6">
        <div className="surface min-w-0 w-full max-w-md rounded-sm">
          <div className="border-b border-hairline px-4 py-3 sm:px-5 sm:py-4">
            <p className="label-engraved text-amber-dim">{kicker}</p>
            <h1 className="mt-2 text-xl font-semibold tracking-tight text-ink">{title}</h1>
          </div>
          <div className="p-4 sm:p-5">{children}</div>
        </div>
      </main>
    </div>
  );
}
