import { useEffect, useMemo, useState } from "react";
import type { AppInfo, DisplayTarget } from "../api/types";
import { Attribution, DataLine } from "../components/DataStatus";
import { AppGlyph } from "../components/icons";
import { Loading, Notice, PageHeader, Select, StatusTag, TextInput, Toggle } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { appStatus } from "../lib/appStatus";
import { categoryCounts, groupApps, type CategoryFilter } from "../lib/catalogue";

export function AppsPage({ target }: { readonly target: DisplayTarget | null }) {
  const { api } = useApi();
  // Polled so the data-source lamps follow fetches while the page is open.
  const { resource, set } = useResource<AppInfo[]>(() => api.apps(), "apps", 20000);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<CategoryFilter>("all");

  useEffect(() => {
    document.title = "Applications · PixelHub";
  }, []);

  const apps = resource.data;
  const sections = useMemo(() => (apps ? groupApps(apps, filter, query) : []), [apps, filter, query]);
  const counts = useMemo(() => (apps ? categoryCounts(apps) : []), [apps]);

  const toggle = (app: AppInfo, enabled: boolean) => {
    setPending(app.id);
    setError(null);
    api
      .setAppEnabled(app.id, enabled)
      .then((updated) => {
        set((resource.data ?? []).map((a) => (a.id === updated.id ? updated : a)));
      })
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        setPending(null);
      });
  };

  return (
    <>
      <PageHeader kicker={target ? target.name : "Shared defaults"} title="Applications">
        <a href="/try" className="inline-flex min-h-10 items-center text-sm text-amber hover:underline">Try a display</a>
      </PageHeader>
      <p className="mb-4 text-sm text-ink-dim [overflow-wrap:anywhere]">{target
        ? `Choose an app to customise for ${target.name}. Apps use shared settings until you save a copy here.`
        : "Enabling an app makes it available to every screen. Disabling it stops it everywhere."}</p>
      {error && <Notice tone="error" className="mb-4">{error}</Notice>}
      {resource.status === "loading" && <Loading />}
      {resource.error && !apps && <Notice tone="error">{resource.error.message}</Notice>}
      {apps && (
        <>
          <div className="mb-5 flex flex-wrap items-center gap-2 sm:mb-3 sm:gap-3">
            <div className="w-full sm:max-w-sm">
              <TextInput type="search" aria-label="Find an app" placeholder="Find an app by name or description" value={query}
                onChange={(event) => { setQuery(event.target.value); }} />
            </div>
            <div className="min-w-0 flex-1 sm:hidden">
              <Select aria-label="Filter by category" value={filter} onChange={(event) => { setFilter(event.target.value as CategoryFilter); }}>
                <option value="all">All categories ({apps.length})</option>
                {counts.map(({ category, count }) => (
                  <option key={category.id} value={category.id}>{category.label} ({count})</option>
                ))}
              </Select>
            </div>
            {(query || filter !== "all") && (
              <button type="button" className="min-h-10 text-sm text-amber hover:underline" onClick={() => { setQuery(""); setFilter("all"); }}>
                Clear filters
              </button>
            )}
          </div>
          <div role="group" aria-label="Filter by category" className="mb-5 hidden flex-wrap gap-1.5 sm:flex">
            <FilterChip active={filter === "all"} onClick={() => { setFilter("all"); }} label="All" count={apps.length} />
            {counts.map(({ category, count }) => (
              <FilterChip
                key={category.id}
                active={filter === category.id}
                onClick={() => {
                  setFilter(category.id);
                }}
                label={category.label}
                count={count}
              />
            ))}
          </div>
          {sections.length === 0 && <p role="status" className="py-4 text-sm text-ink-dim">No matching apps.</p>}
          {/* A board: small categories sit side by side; a category with more apps spans the row. */}
          <div className="grid gap-x-3 gap-y-6 sm:grid-cols-2 xl:grid-cols-3">
            {sections.map((section) => (
              <section
                key={section.category.id}
                aria-labelledby={`cat-${section.category.id}`}
                className={section.apps.length > 1 || sections.length === 1 ? "sm:col-span-2 xl:col-span-3" : ""}
              >
                <h2 id={`cat-${section.category.id}`} className="label-engraved mb-2.5 flex items-center gap-3 text-ink-dim">
                  {section.category.label}
                  <span aria-hidden="true" className="h-px flex-1 bg-hairline" />
                </h2>
                <ul className={`grid gap-3 ${section.apps.length > 1 || sections.length === 1 ? "sm:grid-cols-2 xl:grid-cols-3" : ""}`}>
                  {section.apps.map((app) => (
                    <AppCard target={target} key={app.id} app={app} pending={pending === app.id} onToggle={toggle} />
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </>
      )}
      <p className="mt-8 max-w-2xl text-xs leading-relaxed text-ink-faint">
        Local plugins are loaded from the <code className="font-mono text-ink-dim">plugins</code> folder in the data
        directory at start-up. They run with PixelHub&apos;s privileges and are not sandboxed: install only code you trust.
      </p>
    </>
  );
}

function FilterChip({ active, onClick, label, count }: { readonly active: boolean; readonly onClick: () => void; readonly label: string; readonly count: number }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`inline-flex h-9 shrink-0 items-center gap-1.5 rounded-xs border px-2.5 font-mono text-[10.5px] uppercase tracking-widest transition-colors ${
        active ? "border-amber-dim bg-panel-700 text-amber" : "border-hairline bg-panel-800 text-ink-dim hover:border-hairline-strong hover:text-ink"
      }`}
    >
      {label}
      <span className={active ? "text-amber" : "text-ink-faint"}>{count}</span>
    </button>
  );
}

function AppCard({ target, app, pending, onToggle }: { readonly target: DisplayTarget | null; readonly app: AppInfo; readonly pending: boolean; readonly onToggle: (app: AppInfo, enabled: boolean) => void }) {
  const onLink = useLinkHandler();
  const status = appStatus(app);
  const usesData = (app.manifest.required_providers?.length ?? 0) > 0;
  return (
    <li className="surface flex h-full min-w-0 flex-col rounded-sm">
      <a href={`/apps/${app.id}`} onClick={onLink} className="group flex min-w-0 flex-1 gap-3 p-4 hover:bg-panel-850">
        <AppGlyph icon={app.manifest.icon} art={app.manifest.icon_art} lit={app.enabled} className="size-11 shrink-0" />
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="truncate font-medium text-ink group-hover:text-amber">{app.manifest.name}</h3>
            <span className="shrink-0 font-mono text-[10.5px] text-ink-faint">v{app.manifest.version}</span>
          </div>
          <p className="mt-1 line-clamp-2 text-sm leading-snug text-ink-dim">{app.manifest.description || "No description."}</p>
          {!target && usesData && (
            <div className="mt-2 flex min-w-0">
              {app.providers && app.providers.length > 0 ? (
                <DataLine statuses={app.providers} />
              ) : (
                <span className="font-mono text-[10.5px] uppercase tracking-[0.12em] text-ink-faint">Data fetched when shown</span>
              )}
            </div>
          )}
        </div>
      </a>
      {app.manifest.attribution && (
        <Attribution text={app.manifest.attribution} url={app.manifest.attribution_url} className="-mt-1 px-4 pb-3 pl-[4.5rem]" />
      )}
      <div className="flex items-center justify-between gap-2 border-t border-hairline px-4 py-2.5">
        {target ? <span className="text-xs text-ink-dim">{!app.enabled ? "Disabled on server" : target.app === app.id ? "Showing now" : "Available"}</span>
          : <StatusTag status={status.status}>{status.text}</StatusTag>}
        <div className="flex items-center gap-2">
          {app.source === "local" && <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-faint">Local</span>}
          {target ? <span className="font-mono text-xs text-amber">{target.configured_apps.includes(app.id) ? "Custom" : "Shared"}</span> : <Toggle
            checked={app.enabled}
            label={`${app.manifest.name} enabled`}
            disabled={pending}
            onChange={(next) => {
              onToggle(app, next);
            }}
          />}
        </div>
      </div>
    </li>
  );
}
