import { useState, type ReactNode } from "react";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { sectionPath, type Section } from "../lib/routes";
import { NavIcon } from "./icons";
import { Wordmark } from "./Wordmark";

const NAV: readonly { section: Section; label: string; short: string }[] = [
  { section: "overview", label: "Overview", short: "Overview" },
  { section: "apps", label: "Applications", short: "Apps" },
  { section: "dashboards", label: "Dashboards", short: "Boards" },
  { section: "displays", label: "Main display", short: "Main" },
  { section: "devices", label: "Devices", short: "Devices" },
  { section: "automation", label: "Automation", short: "Auto" },
  { section: "settings", label: "Settings", short: "Settings" },
];

/** Header, a side rail on wide screens and a bottom tab bar on phones. */
export function AppShell({ section, children }: { readonly section: Section; readonly children: ReactNode }) {
  const onLink = useLinkHandler();
  const { api, signedOut } = useApi();
  const [leaving, setLeaving] = useState(false);

  const logout = () => {
    setLeaving(true);
    api.logout().then(signedOut, signedOut);
  };

  return (
    <div className="min-h-full bg-panel-950">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:bg-panel-800 focus:px-3 focus:py-2">
        Skip to content
      </a>
      <header className="sticky top-0 z-30 border-b border-hairline bg-panel-900/95 backdrop-blur-none">
        <div className="flex h-14 items-center justify-between gap-4 px-4 lg:px-6">
          <Wordmark />
          <div className="flex items-center gap-3">
            <a
              href="/display/matrix"
              target="_blank"
              rel="noreferrer"
              className="hidden font-mono text-[11px] uppercase tracking-[0.14em] text-ink-dim hover:text-ink sm:inline"
            >
              Preview main ↗
            </a>
            <button
              type="button"
              onClick={logout}
              disabled={leaving}
              className="h-8 rounded-xs border border-hairline px-2.5 font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-dim hover:border-hairline-strong hover:text-ink disabled:opacity-40"
            >
              Log out
            </button>
          </div>
        </div>
      </header>

      <div className="lg:flex lg:min-h-[calc(100vh-3.5rem)]">
        <div className="hidden w-56 shrink-0 border-r border-hairline bg-panel-900 lg:block">
        <nav aria-label="Sections" className="sticky top-14">
          <ul className="flex flex-col gap-px py-4">
            {NAV.map((item) => {
              const current = item.section === section;
              return (
                <li key={item.section}>
                  <a
                    href={sectionPath(item.section)}
                    onClick={onLink}
                    aria-current={current ? "page" : undefined}
                    className={`relative flex h-11 items-center gap-3 px-5 font-mono text-[11.5px] uppercase tracking-[0.14em] transition-colors ${
                      current ? "bg-panel-800 text-amber" : "text-ink-dim hover:bg-panel-850 hover:text-ink"
                    }`}
                  >
                    {current && <span aria-hidden="true" className="absolute inset-y-2 left-0 w-0.5 bg-amber" />}
                    <NavIcon section={item.section} className="size-[18px]" />
                    {item.label}
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>
        </div>

        <main id="main" className="min-w-0 flex-1 px-4 pb-28 pt-5 sm:px-6 lg:px-8 lg:pb-12 lg:pt-7">
          <div className="mx-auto max-w-6xl">{children}</div>
        </main>
      </div>

      <nav
        aria-label="Sections"
        className="fixed inset-x-0 bottom-0 z-30 border-t border-hairline bg-panel-900 pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        <ul className="grid grid-cols-7">
          {NAV.map((item) => {
            const current = item.section === section;
            return (
              <li key={item.section}>
                <a
                  href={sectionPath(item.section)}
                  onClick={onLink}
                  aria-current={current ? "page" : undefined}
                  className={`relative flex h-16 flex-col items-center justify-center gap-1 font-mono text-[9px] uppercase tracking-[0.06em] ${
                    current ? "text-amber" : "text-ink-faint"
                  }`}
                >
                  {current && <span aria-hidden="true" className="absolute inset-x-4 top-0 h-0.5 bg-amber" />}
                  <NavIcon section={item.section} />
                  {item.short}
                </a>
              </li>
            );
          })}
        </ul>
      </nav>
    </div>
  );
}
