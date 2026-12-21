import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { ApiClient } from "./api/client";
import { endpoints } from "./api/endpoints";
import type { SessionInfo } from "./api/types";
import { ScreenProvider, ScreenUnavailable } from "./components/ScreenProvider";
import { useScreens } from "./hooks/useScreens";
import { BrowserOverview } from "./dashboard/BrowserScreens";
import { TargetOverview } from "./pages/TargetOverview";
import { AppShell } from "./components/AppShell";
import { Button, Loading, Notice } from "./components/ui";
import { ApiContext } from "./hooks/useApi";
import { usePathname } from "./hooks/useLocation";
import { matchRoute, type Route } from "./lib/routes";
import { AppDetailPage } from "./pages/AppDetailPage";
import { AppsPage } from "./pages/AppsPage";
import { AutomationPage } from "./pages/AutomationPage";
import { DeviceDetailPage } from "./pages/DeviceDetailPage";
import { emulatorQuery } from "./lib/devices";
import { DeviceEmulatorPage } from "./pages/DeviceEmulatorPage";
import { DevicesPage } from "./pages/DevicesPage";
import { DisplayPage } from "./pages/DisplayPage";
import { DisplaysPage } from "./pages/DisplaysPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OverviewPage } from "./pages/OverviewPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SetupPage } from "./pages/SetupPage";

/** Display pages are public and chrome-less; everything else is the management UI. */
const TryDisplay = lazy(() => import("./pages/TryDisplay"));
const DashboardEntry = lazy(() => import("./dashboard/entry").then((m) => ({ default: m.DashboardEntry })));
const DashboardsPage = lazy(() => import("./pages/DashboardsPage").then((m) => ({ default: m.DashboardsPage })));
const DashboardEditorPage = lazy(() => import("./pages/DashboardEditorPage").then((m) => ({ default: m.DashboardEditorPage })));

export function App() {
  const route = matchRoute(usePathname());
  if (route.page === "dashboard") {
    return (
      <Suspense fallback={null}>
        <DashboardEntry key={window.location.href} />
      </Suspense>
    );
  }
  if (route.page === "device") return <DeviceEmulatorPage source={{ target: route.target }} />;
  if (route.page === "display") {
    const preview = emulatorQuery(window.location.search);
    if (preview) return <DeviceEmulatorPage source={{ ...preview, app: preview.app ?? route.app }} />;
    return <DisplayPage app={route.app} />;
  }
  if (route.page === "not-found") return <NotFoundPage />;
  return <Management route={route} />;
}

function managementClient(setSession: (value: SessionInfo) => void, setFailure: (error: string | null) => void) {
  const sessionApi = endpoints(new ApiClient());
  let opening = false;
  const refreshSession = () => {
    if (opening) return;
    opening = true;
    sessionApi.openSession().then(
      (next) => {
        setFailure(null);
        setSession(next);
      },
      (e: unknown) => { setFailure(e instanceof Error ? e.message : String(e)); },
    ).finally(() => { opening = false; });
  };
  return { api: endpoints(new ApiClient({ onUnauthorized: refreshSession })), refreshSession };
}

function Management({ route }: { readonly route: Extract<Route, { page: "manage" }> }) {
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  // Only management pages open a session. A wall display keeps its own access scope.
  const context = useMemo(() => managementClient(setSession, setFailure), []);
  const refresh = context.refreshSession;

  useEffect(refresh, [refresh]);

  let content;
  if (!session) {
    content = <div className="mx-auto max-w-md p-6">
      {failure ? <Notice tone="error">{failure} <Button onClick={refresh}>Try again</Button></Notice> : <Loading label="Connecting" />}
    </div>;
  } else if (route.demo) {
    content = <Suspense fallback={<Loading label="Opening samples" />}><TryDisplay setup={session.setup_required} /></Suspense>;
  } else if (session.setup_required) {
    content = <SetupPage onDone={setSession} />;
  } else {
    content = (
      <ScreenProvider route={route}>
        <AppShell section={route.section}>
          {failure && <Notice tone="error">Could not reconnect. Your changes have not been sent. <Button onClick={refresh}>Reconnect</Button></Notice>}
          <Workspace route={route} />
        </AppShell>
      </ScreenProvider>
    );
  }
  return <ApiContext value={context}>{content}</ApiContext>;
}

function Workspace({ route }: { readonly route: Extract<Route, { page: "manage" }> }) {
  const { selected, browsers } = useScreens();
  const browser = selected?.kind === "browser" ? selected : undefined;
  const { section } = route;
  if (section === "settings") return <SettingsPage />;
  if (section === "devices" && !route.target) return <DevicesPage />;
  if (section === "dashboards") {
    return <Suspense fallback={<Loading label="Loading dashboards" />}>
      {route.dashboard ? <DashboardEditorPage key={route.dashboard} dashboardId={route.dashboard} /> : <DashboardsPage {...(browser && { screen: browser })} />}
    </Suspense>;
  }
  if (!selected) return <ScreenUnavailable />;
  if (selected.kind === "browser") return (
    <Suspense fallback={<Loading />}>
      {section !== "overview" && <Notice className="mb-4">Browser screens show dashboard pages. Edit this layout in Dashboards. Select a physical or virtual display to configure its apps and weekly schedule.</Notice>}
      <BrowserOverview key={selected.id} screen={selected} onChanged={browsers.reload} />
    </Suspense>
  );
  const target = selected.kind === "main" ? null : selected;
  switch (section) {
    case "overview": return target ? <TargetOverview key={target.id} target={target} /> : <OverviewPage />;
    case "apps": return route.app
      ? <AppDetailPage key={`${selected.id}:${route.app}`} appId={route.app} target={target} />
      : <AppsPage target={target} />;
    case "displays": return <DisplaysPage />;
    case "devices": return <DeviceDetailPage key={selected.id} targetId={selected.id} />;
    case "automation": return <AutomationPage key={selected.id} target={target} />;
  }
}
