import { useCallback, useEffect, useState } from "react";

import { confirmDiscard } from "./useUnsavedChanges";

const NAVIGATE = "pixelhub:navigate";

/** Client-side navigation without a router library. */
export function navigate(path: string): void {
  if (path === window.location.pathname + window.location.search) return;
  if (!confirmDiscard()) return;
  window.history.pushState(null, "", path);
  window.dispatchEvent(new Event(NAVIGATE));
  window.scrollTo({ top: 0 });
}

export function usePathname(): string {
  const [address, setAddress] = useState(window.location.href);
  useEffect(() => {
    let last = window.location.href;
    const sync = (event: Event) => {
      if (event.type === "popstate" && window.location.href.split("#")[0] !== last.split("#")[0] && !confirmDiscard()) {
        window.history.pushState(null, "", last);
        return;
      }
      last = window.location.href;
      setAddress(last);
    };
    window.addEventListener("popstate", sync);
    window.addEventListener(NAVIGATE, sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener(NAVIGATE, sync);
    };
  }, []);
  return new URL(address).pathname;
}

/** onClick for <a href>: same-tab clicks navigate in place; modified clicks behave normally. */
export function useLinkHandler(): (event: React.MouseEvent<HTMLAnchorElement>) => void {
  return useCallback((event) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const href = event.currentTarget.getAttribute("href");
    if (!href?.startsWith("/") || href.startsWith("/display/") || href.startsWith("/api")) return;
    event.preventDefault();
    navigate(href);
  }, []);
}
