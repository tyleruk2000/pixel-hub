import { useEffect, useState } from "react";
import type { SessionInfo } from "../api/types";
import { GeneralForm } from "../components/GeneralForm";
import { Button, Loading, Notice } from "../components/ui";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { SetupLayout } from "./SetupLayout";

export function SetupPage({ onDone }: { readonly onDone: (session: SessionInfo) => void }) {
  const { api } = useApi();
  const { resource, reload } = useResource(() => api.general(), "general");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => { document.title = "Set up · PixelHub"; }, []);
  const finish = () => {
    setBusy(true);
    api.completeSetup().then(onDone, (reason: unknown) => {
      setBusy(false);
      setFailure(reason instanceof Error ? reason.message : String(reason));
    });
  };
  return (
    <SetupLayout kicker="Welcome to PixelHub" title="Where is this display?">
      <p className="mb-4 text-sm leading-relaxed text-ink-dim">
        Set the time zone for your schedules. A location helps with weather and sunrise times.
        You can change both later in Settings.
      </p>
      <Notice tone="warn" className="mb-4">Anyone who can reach PixelHub can manage your screens. Use a trusted network.</Notice>
      {resource.data ? (
        <fieldset disabled={busy} className="min-w-0">
          <GeneralForm initial={resource.data} onSaved={finish} submitLabel="Finish"
            secondary={<Button type="button" variant="ghost" onClick={finish}>Skip for now</Button>} />
        </fieldset>
      ) : resource.error ? <Notice tone="error">{resource.error.message} <Button onClick={reload}>Retry</Button></Notice> : <Loading />}
      {failure && <Notice tone="error" className="mt-4">{failure} <Button onClick={finish}>Retry</Button></Notice>}
    </SetupLayout>
  );
}
