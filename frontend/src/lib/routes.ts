/** The handful of client-side routes; small enough not to warrant a router library. */

export type Route =
  | { readonly page: "landing" }
  | { readonly page: "display"; readonly app: string | undefined }
  | { readonly page: "not-found" };

const APP_ID = /^[a-z0-9][a-z0-9_.-]*$/i;

export function matchRoute(pathname: string): Route {
  const segments = pathname.split("/").filter(Boolean);
  if (segments.length === 0) return { page: "landing" };
  if (segments[0] !== "display" || segments.length > 2) return { page: "not-found" };
  const app = segments[1];
  if (app === undefined || app === "matrix") return { page: "display", app: undefined };
  // App ids are plain URL-safe tokens, so no percent-decoding is needed.
  return APP_ID.test(app) ? { page: "display", app } : { page: "not-found" };
}
