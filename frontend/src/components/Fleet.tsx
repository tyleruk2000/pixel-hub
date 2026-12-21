import { useMemo, useState } from "react";
import { ApiClient } from "../api/client";
import type { AppInfo, Playlist } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useResource } from "../hooks/useResource";
import { useScreens } from "../hooks/useScreens";
import { confirmDiscard } from "../hooks/useUnsavedChanges";
import FleetDoctor from "./FleetDoctor";
import FleetGroups from "./FleetGroups";
import type { Settings } from "./FleetModel";
import FloorPlan from "./FloorPlan";
import { Button, Loading, Notice, Panel } from "./ui";

export default function Fleet({ tool, apps, playlists, onClose }: {
  readonly tool: "Floor plan" | "Display groups" | "Screen Doctor";
  readonly apps: readonly AppInfo[];
  readonly playlists: readonly Playlist[];
  readonly onClose: () => void;
}) {
  const { refreshSession } = useApi();
  const { targets } = useScreens();
  const client = useMemo(() => new ApiClient({ onUnauthorized: refreshSession }), [refreshSession]);
  const saved = useResource(() => client.get<Settings>("/api/fleet/settings"), "fleet");
  const [error, report] = useState("");
  const [busy, setBusy] = useState(false);
  const settings = saved.resource.data;
  const save = async (next: Settings) => {
    report("");
    setBusy(true);
    try {
      saved.set(await client.request<Settings>("PUT", "/api/fleet/settings", next));
      return true;
    } catch (cause) {
      report(cause instanceof Error ? cause.message : "Could not save these changes.");
      return false;
    } finally {
      setBusy(false);
    }
  };
  const problem = error || saved.resource.error?.message || targets.resource.error?.message;
  return (
    <Panel id="display-tools" title={tool} className="mb-5"
      aside={<Button size="sm" variant="ghost" disabled={busy} onClick={onClose}>Close</Button>}>
      {problem && <Notice tone="error" className="mb-3">
        {problem} <Button size="sm" onClick={() => {
          if (!confirmDiscard()) return;
          report("");
          targets.reload();
          saved.reload();
        }}>Reload</Button>
      </Notice>}
      {tool === "Screen Doctor" ? <FleetDoctor client={client} /> : settings && targets.resource.data ? (
        <fieldset className="min-w-0" disabled={busy}>
          {tool === "Floor plan" ? <FloorPlan settings={settings} save={save} /> :
            <FleetGroups settings={settings} save={save} report={report} client={client} apps={apps} playlists={playlists} />}
        </fieldset>
      ) : problem ? null : <Loading />}
    </Panel>
  );
}
