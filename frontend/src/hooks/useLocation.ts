import { useCallback, useEffect, useState } from "react";

const NAVIGATE = "pixelhub:navigate";

/** Client-side navigation without a router library. */
export function navigate(path: string): void {
  if (path === window.location.pathname + window.location.search) return;
  window.history.pushState(null, "", path);
  window.dispatchEvent(new Event(NAVIGATE));
  window.scrollTo({ top: 0 });
}

export function usePathname(): string {
  const [pathname, setPathname] = useState(window.location.pathname);
  useEffect(() => {
    const sync = () => {
      setPathname(window.location.pathname);
    };
    window.addEventListener("popstate", sync);
    window.addEventListener(NAVIGATE, sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener(NAVIGATE, sync);
    };
  }, []);
  return pathname;
}

/** onClick for <a href>: same-tab clicks navigate in place; modified clicks behave normally. */
export function useLinkHandler(): (event: React.MouseEvent<HTMLAnchorElement>) => void {
  return useCallback((event) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const href = event.currentTarget.getAttribute("href");
    if (!href?.startsWith("/") || href.startsWith("/display") || href.startsWith("/api")) return;
    event.preventDefault();
    navigate(href);
  }, []);
}
