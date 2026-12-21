import { useEffect } from "react";

export function NotFoundPage() {
  useEffect(() => {
    document.title = "Not found · PixelHub";
  }, []);

  return (
    <main className="graticule flex min-h-full items-center justify-center p-6">
      <div className="surface flex flex-col items-center gap-4 rounded-sm px-10 py-8">
        <p className="label-engraved">Error 404</p>
        <h1 className="font-mono text-xl tracking-[0.3em] text-amber">NO ROUTE</h1>
        <p className="text-sm text-ink-dim">
          <code className="font-mono text-ink">{window.location.pathname}</code> is not a PixelHub page.
        </p>
        <a href="/" className="font-mono text-xs uppercase tracking-[0.16em] text-ink-dim underline-offset-4 hover:text-ink hover:underline">
          Back to PixelHub
        </a>
      </div>
    </main>
  );
}
