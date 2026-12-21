import { useEffect, useState } from "react";
import type { GeneralSettings, SessionInfo } from "../api/types";
import { GeneralForm } from "../components/GeneralForm";
import { Button, Loading, Notice } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { SetupLayout } from "./SetupLayout";
import { StarterSchedule } from "./StarterSchedule";

export function SetupPage({ onDone }: { readonly onDone: (session: SessionInfo) => void }) {
  const { api } = useApi();
  const { resource, reload, set } = useResource(() => api.general(), "general");
  const [stage, setStage] = useState<"location" | "apps" | "finish">("location");
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    document.title = "Set up · PixelHub";
    window.scrollTo(0, 0);
  }, [stage]);

  const finish = () => {
    setStage("finish");
    setFailure(null);
    api.completeSetup().then(onDone, (reason: unknown) => {
      setFailure(reason instanceof Error ? reason.message : String(reason));
    });
  };
  const chooseApps = (saved: GeneralSettings) => {
    set(saved);
    setStage("apps");
  };

  if (stage === "finish") return (
    <SetupLayout kicker="PixelHub" title="Finishing setup">
      {failure ? <Notice tone="error">{failure} <Button onClick={finish}>Retry</Button></Notice> : <Loading label="Connecting" />}
    </SetupLayout>
  );
  if (stage === "apps" && resource.data) return (
    <SetupLayout kicker="02 / 02 · Main display" title="Choose a daily schedule">
      <StarterSchedule location={resource.data.location} onBack={() => { setStage("location"); }} onDone={finish} />
    </SetupLayout>
  );
  return (
    <SetupLayout kicker="01 / 02 · Welcome to PixelHub" title="Where is this display?">
      <p className="mb-4 text-sm leading-relaxed text-ink-dim">
        Set local time, then pick a schedule or finish here. Coordinates are optional.
      </p>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xs border border-amber-dim/60 bg-amber/5 p-3">
        <div className="text-sm"><strong>On this computer</strong><p className="mt-1 text-xs text-ink-dim">No hardware or keys needed.</p></div>
        <a href="/try" className="inline-flex min-h-10 items-center rounded-xs bg-amber px-3 text-sm font-semibold text-panel-950">Try a display</a>
      </div>
      <Notice tone="warn" className="mb-4">Use a trusted network. Anyone with access can manage your screens.</Notice>
      {resource.data ? (
        <GeneralForm initial={resource.data} onSaved={finish} onChooseApps={chooseApps} submitLabel="Finish"
          secondary={<Button variant="ghost" onClick={finish}>Skip for now</Button>} />
      ) : resource.error ? <Notice tone="error">{resource.error.message} <Button onClick={reload}>Retry</Button></Notice> : <Loading />}
    </SetupLayout>
  );
}
