import type { NetworkInfo } from "../api/types";
import { useApi } from "../hooks/useApi";
import { useLinkHandler } from "../hooks/useLocation";
import { useResource } from "../hooks/useResource";
import { secureForFlashing } from "../lib/https";
import { Panel } from "./ui";

/** "Flash a display": prefer a configured installer, then use the bundled one on secure origins. */
export function FlasherPanel() {
  const { api } = useApi();
  const onLink = useLinkHandler();
  const network = useResource<NetworkInfo>(() => api.network(), "network");
  const info = network.resource.data;
  const local = info?.local_flasher;
  const secure = secureForFlashing(window.location.protocol, window.location.hostname);
  const url = info?.settings.flasher_url || (local && secure ? "/flasher/" : "");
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
            {url === "/flasher/" ? "Open local installer" : "Open the web flasher"} ↗
          </a>
          <p className="mt-3 text-xs leading-relaxed text-ink-faint">
            Connect the display over USB to this computer. Flashing in the browser (Web Serial) works in Chrome and Edge
            on https:// pages or localhost.
          </p>
        </>
      ) : local ? (
        <p className="text-sm leading-relaxed text-ink-dim">
          This hub includes the USB installer. Open PixelHub over HTTPS or on localhost in Chrome or Edge to use it.{" "}
          <a href="/settings#network" onClick={onLink} className="text-amber hover:underline">
            Set up HTTPS
          </a>
        </p>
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
