import type { NetworkInfo } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { Panel } from "./ui";

/** "Flash a display": a link to the hosted web flasher set under Settings → Network. */
export function FlasherPanel() {
  const { api } = useApi();
  const onLink = useLinkHandler();
  const network = useResource<NetworkInfo>(() => api.network(), "network");
  const url = network.resource.data?.settings.flasher_url ?? "";
  return (
    <Panel title="Flash a display">
      {url ? (
        <>
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-10 items-center rounded-xs border border-amber-dim bg-panel-800 px-4 font-mono text-[11px] uppercase tracking-[0.14em] text-amber hover:border-amber hover:bg-panel-700"
          >
            Open the web flasher ↗
          </a>
          <p className="mt-3 text-xs leading-relaxed text-ink-faint">
            Connect the display over USB to this computer. Flashing in the browser (Web Serial) works in Chrome and Edge
            on https:// pages or localhost.
          </p>
        </>
      ) : (
        <p className="text-sm leading-relaxed text-ink-dim">
          Install firmware on an ESP32 display from the browser: add your web flasher’s address under{" "}
          <a href="/settings#network" onClick={onLink} className="text-amber underline-offset-4 hover:underline">
            Settings → Network
          </a>
          . The flasher page must be served over https:// (or from localhost) for USB access.
        </p>
      )}
    </Panel>
  );
}
