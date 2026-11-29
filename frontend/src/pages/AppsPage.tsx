import { useEffect, useState } from "react";
import type { AppInfo } from "../api/types";
import { AppGlyph } from "../components/icons";
import { Loading, Notice, PageHeader, StatusTag, Toggle } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { appStatus } from "../lib/appStatus";

export function AppsPage() {
  const { api } = useApi();
  const { resource, set } = useResource<AppInfo[]>(() => api.apps(), "apps");
  const onLink = useLinkHandler();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);

  useEffect(() => {
    document.title = "Applications · PixelHub";
  }, []);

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
      <PageHeader kicker="Catalogue" title="Applications" />
      {error && <Notice tone="error" className="mb-4">{error}</Notice>}
      {resource.status === "loading" && <Loading />}
      {resource.error && !resource.data && <Notice tone="error">{resource.error.message}</Notice>}
      {resource.data && (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {resource.data.map((app) => {
            const status = appStatus(app);
            return (
              <li key={app.id} className="surface flex min-w-0 flex-col rounded-sm">
                <a href={`/apps/${app.id}`} onClick={onLink} className="group flex min-w-0 flex-1 gap-3 p-4 hover:bg-panel-850">
                  <AppGlyph icon={app.manifest.icon} lit={app.enabled} className="size-11 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline justify-between gap-2">
                      <h2 className="truncate font-medium text-ink group-hover:text-amber">{app.manifest.name}</h2>
                      <span className="shrink-0 font-mono text-[10.5px] text-ink-faint">v{app.manifest.version}</span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-sm leading-snug text-ink-dim">{app.manifest.description || "No description."}</p>
                  </div>
                </a>
                <div className="flex items-center justify-between gap-2 border-t border-hairline px-4 py-2.5">
                  <StatusTag status={status.status}>{status.text}</StatusTag>
                  <div className="flex items-center gap-2">
                    {app.source === "local" && <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-ink-faint">Local</span>}
                    <Toggle
                      checked={app.enabled}
                      label={`${app.manifest.name} enabled`}
                      disabled={pending === app.id}
                      onChange={(next) => {
                        toggle(app, next);
                      }}
                    />
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-6 max-w-2xl text-xs leading-relaxed text-ink-faint">
        Local plugins are loaded from the <code className="font-mono text-ink-dim">plugins</code> folder in the data
        directory at start-up. They run with PixelHub&apos;s privileges and are not sandboxed: install only code you trust.
      </p>
    </>
  );
}
