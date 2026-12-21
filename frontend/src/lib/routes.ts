/** The client-side routes; small enough not to warrant a router library. */

export type Section = "overview" | "apps" | "dashboards" | "displays" | "devices" | "automation" | "settings";

export type Route =
  | {
      readonly page: "manage";
      readonly section: Section;
      readonly demo?: boolean;
      readonly app?: string | undefined;
      /** Devices: one display target's detail page. */
      readonly target?: string | undefined;
      /** Dashboards: the editor for one dashboard. */
      readonly dashboard?: string | undefined;
    }
  /** A browser dashboard; no id is the default one. */
  | { readonly page: "dashboard"; readonly id: string | undefined }
  | { readonly page: "display"; readonly app: string | undefined }
  /** The universal emulator: a managed display target. */
  | { readonly page: "device"; readonly target: string }
  | { readonly page: "not-found" };

const APP_ID = /^[a-z0-9][a-z0-9_.-]*$/i;
const TARGET_ID = /^(main|dev_[a-z0-9]{8,24}|virt_[a-z0-9]{8,24})$/;
const DASHBOARD_ID = /^db_[a-z0-9]{6,24}$/;
const SECTIONS: Readonly<Record<string, Section>> = {
  apps: "apps",
  dashboards: "dashboards",
  displays: "displays",
  devices: "devices",
  automation: "automation",
  settings: "settings",
};

export function matchRoute(pathname: string): Route {
  const segments = pathname.split("/").filter(Boolean);
  const [first, second, ...rest] = segments;
  if (first === undefined) return { page: "manage", section: "overview" };
  if (first === "display" && second === "dashboard") {
    const [id, ...extra] = rest;
    if (extra.length > 0 || (id !== undefined && !/^(?:db|br)_[a-z0-9]{6,24}$/.test(id))) return { page: "not-found" };
    return { page: "dashboard", id };
  }
  if (first === "display") {
    if (second === "device") {
      const [target, ...extra] = rest;
      return target !== undefined && extra.length === 0 && TARGET_ID.test(target) ? { page: "device", target } : { page: "not-found" };
    }
    if (rest.length > 0) return { page: "not-found" };
    if (second === undefined || second === "matrix") return { page: "display", app: undefined };
    // App ids are plain URL-safe tokens, so no percent-decoding is needed.
    return APP_ID.test(second) ? { page: "display", app: second } : { page: "not-found" };
  }
  if (first === "try" && second === undefined) return { page: "manage", section: "overview", demo: true };
  const section = SECTIONS[first];
  if (!section || rest.length > 0) return { page: "not-found" };
  if (second === undefined) return { page: "manage", section };
  if (section === "apps" && APP_ID.test(second)) return { page: "manage", section, app: second };
  if (section === "devices" && TARGET_ID.test(second)) return { page: "manage", section, target: second };
  if (section === "dashboards" && DASHBOARD_ID.test(second)) return { page: "manage", section, dashboard: second };
  return { page: "not-found" };
}

export function sectionPath(section: Section): string {
  return section === "overview" ? "/" : `/${section}`;
}
