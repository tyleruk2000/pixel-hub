import { useCallback, useEffect, useState } from "react";

/** Older iPadOS Safari only ships the prefixed Fullscreen API. */
interface PrefixedDocument {
  webkitFullscreenElement?: Element | null;
  webkitExitFullscreen?: () => void;
}
interface PrefixedElement {
  webkitRequestFullscreen?: () => void;
}

const doc = document as Document & PrefixedDocument;
const root = document.documentElement as HTMLElement & PrefixedElement;

function fullscreenElement(): Element | null {
  return doc.fullscreenElement ?? doc.webkitFullscreenElement ?? null;
}

export const fullscreenSupported =
  typeof root.requestFullscreen === "function" || typeof root.webkitRequestFullscreen === "function";

export function useFullscreen(): { active: boolean; toggle: () => void } {
  const [active, setActive] = useState(() => fullscreenElement() !== null);

  useEffect(() => {
    const sync = () => {
      setActive(fullscreenElement() !== null);
    };
    document.addEventListener("fullscreenchange", sync);
    document.addEventListener("webkitfullscreenchange", sync);
    return () => {
      document.removeEventListener("fullscreenchange", sync);
      document.removeEventListener("webkitfullscreenchange", sync);
    };
  }, []);

  const toggle = useCallback(() => {
    if (fullscreenElement()) {
      if (typeof doc.exitFullscreen === "function") void doc.exitFullscreen();
      else doc.webkitExitFullscreen?.();
    } else if (typeof root.requestFullscreen === "function") {
      root.requestFullscreen().catch(() => undefined);
    } else {
      root.webkitRequestFullscreen?.();
    }
  }, []);

  return { active, toggle };
}
