import type { ReactNode } from "react";
import { Wordmark } from "../components/Wordmark";

/** Centred panel for setup and login: works one-handed on a phone. */
export function AuthLayout({ kicker, title, children }: { readonly kicker: string; readonly title: string; readonly children: ReactNode }) {
  return (
    <div className="graticule flex min-h-full flex-col">
      <header className="flex h-14 items-center border-b border-hairline bg-panel-900 px-4 sm:px-6">
        <Wordmark />
      </header>
      <main className="flex flex-1 items-start justify-center px-4 py-8 sm:items-center sm:py-12">
        <div className="surface w-full max-w-md rounded-sm">
          <div className="border-b border-hairline px-5 py-4">
            <p className="label-engraved text-amber-dim">{kicker}</p>
            <h1 className="mt-2 text-xl font-semibold tracking-tight text-ink">{title}</h1>
          </div>
          <div className="px-5 py-5">{children}</div>
        </div>
      </main>
    </div>
  );
}
