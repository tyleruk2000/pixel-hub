import { useCallback, useEffect, useMemo, useState } from "react";
import type { DisplayTarget } from "../api/types";
import { DeviceSchedule } from "../components/automation/DeviceSchedule";
import { useScreens } from "../hooks/useScreens";
import { useUnsavedChanges } from "../hooks/useUnsavedChanges";
import { ApiError } from "../api/client";
import type { AppInfo, Automation, AutomationSettings, DisplaySettings } from "../api/types";
import { BrightnessPanel, NightPanel } from "../components/automation/LightPanels";
import { Briefing } from "../components/Briefing";
import { PlaylistsPanel } from "../components/automation/PlaylistsPanel";
import { RulesPanel } from "../components/automation/RulesPanel";
import { TestEventPanel } from "../components/automation/TestEventPanel";
import { TriggersPanel } from "../components/automation/TriggersPanel";
import { WhyStrip } from "../components/automation/WhyStrip";
import { Button, Loading, Notice, PageHeader } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { reduce, type Action } from "../lib/automation/form";
import { appName } from "../lib/automation/status";

export function AutomationPage({ target }: { readonly target: DisplayTarget | null }) {
  const { updated } = useScreens();
  useEffect(() => { document.title = "Automation · PixelHub"; }, []);
  if (!target) return <MainAutomation />;
  return <>
    <PageHeader kicker="Automation · This screen only" title={target.name} />
    <DeviceSchedule target={target} onSaved={updated} />
  </>;
}

function MainAutomation() {
  const { api } = useApi();
  const automation = useResource<Automation>(() => api.automation(), "automation", 5000);
  const apps = useResource<AppInfo[]>(() => api.apps(), "apps");

  useEffect(() => {
    if (automation.resource.status === "ready" && apps.resource.status === "ready" && window.location.hash === "#playlists") {
      document.getElementById("playlists")?.scrollIntoView();
    }
  }, [automation.resource.status, apps.resource.status]);

  if (!automation.resource.data || !apps.resource.data) {
    const error = automation.resource.error ?? apps.resource.error;
    return (
      <>
        <PageHeader kicker="Scheduling" title="Automation" />
        {error ? <Notice tone="error">{error.message}</Notice> : <Loading />}
      </>
    );
  }
  return <Editor automation={automation.resource.data} apps={apps.resource.data} onSaved={automation.set} reload={automation.reload} />;
}

function Editor({
  automation,
  apps,
  onSaved,
  reload,
}: {
  readonly automation: Automation;
  readonly apps: readonly AppInfo[];
  readonly onSaved: (a: Automation) => void;
  readonly reload: () => void;
}) {
  const { api } = useApi();
  const display = useResource<DisplaySettings>(() => api.displaySettings(), "display-settings");
  // Only edits are held locally; until then the page follows the server.
  const [draft, setDraft] = useState<AutomationSettings | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [openRule, setOpenRule] = useState<number | null>(null);
  const [openTrigger, setOpenTrigger] = useState<number | null>(null);
  const settings = draft ?? automation.settings;
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(automation.settings);
  useUnsavedChanges(dirty);
  const byId = useMemo(() => new Map(apps.map((a) => [a.id, a])), [apps]);
  const name = useCallback((id: string) => appName(byId, id), [byId]);
  const { status } = automation;

  const dispatch = useCallback(
    (action: Action) => {
      setDraft((current) => reduce(current ?? automation.settings, action));
      setMessage(null);
    },
    [automation.settings],
  );

  const save = () => {
    setBusy(true);
    api.putAutomation(settings).then(
      (result) => {
        setBusy(false);
        onSaved(result);
        setDraft(null);
        setErrors({});
        setMessage({ tone: "ok", text: "Saved and applied." });
      },
      (e: unknown) => {
        setBusy(false);
        setErrors(e instanceof ApiError ? { ...e.fieldErrors } : {});
        setMessage({ tone: "error", text: e instanceof Error ? e.message : String(e) });
      },
    );
  };

  const revert = () => {
    setDraft(null);
    setErrors({});
    setMessage(null);
  };

  return (
    <>
      <PageHeader kicker="Scheduling" title="Automation" />
      <div className="flex flex-col gap-4 lg:gap-5">
        <WhyStrip status={status} name={name} onChanged={reload} />
        <fieldset disabled={busy} aria-label="Automation settings" className="flex min-w-0 flex-col gap-4 lg:gap-5">
          <RulesPanel settings={settings} dispatch={dispatch} apps={apps} name={name} errors={errors} status={status} timeZone={automation.timezone} sun={automation.sun} open={openRule} onOpen={setOpenRule} />
          <div className="grid gap-4 lg:grid-cols-12 lg:gap-5">
            <div className="flex min-w-0 flex-col gap-4 lg:col-span-8 lg:gap-5">
              <Briefing settings={settings} apps={apps} onChange={setDraft} hasLocation={!!automation.sun} />
              <PlaylistsPanel settings={settings} dispatch={dispatch} apps={apps} errors={errors} status={status} />
              <TriggersPanel hasLocation={!!automation.sun} settings={settings} dispatch={dispatch} apps={apps} name={name} errors={errors} open={openTrigger} onOpen={setOpenTrigger} />
            </div>
            <div className="flex min-w-0 flex-col gap-4 lg:col-span-4 lg:gap-5">
              <NightPanel settings={settings} dispatch={dispatch} apps={apps} errors={errors} active={status.night} />
              <BrightnessPanel settings={settings} dispatch={dispatch} errors={errors} sun={automation.sun} timeZone={automation.timezone} fallback={display.resource.data?.brightness ?? 100} current={status.brightness} />
              <TestEventPanel apps={apps} dirty={dirty} onSent={reload} />
            </div>
          </div>
        </fieldset>
      </div>
      {(dirty || message) && (
        <div className="sticky bottom-20 z-20 mt-5 lg:bottom-4">
          <div className="surface flex flex-wrap items-center gap-3 rounded-sm border-amber-dim/60 px-4 py-3 shadow-[0_8px_24px_rgb(0_0_0/0.6)]">
            <span className={`min-w-0 flex-1 text-sm ${message?.tone === "error" ? "text-red" : message ? "text-green" : "text-amber"}`} role={message?.tone === "error" ? "alert" : "status"}>
              {message ? message.text : "Unsaved changes"}
            </span>
            {dirty && (
              <>
                <Button variant="ghost" disabled={busy} onClick={revert}>
                  Revert
                </Button>
                <Button variant="primary" busy={busy} onClick={save}>
                  Save and apply
                </Button>
              </>
            )}
          </div>
        </div>
      )}
    </>
  );
}
