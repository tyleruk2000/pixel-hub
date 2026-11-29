import { useMemo } from "react";
import { matchRoute } from "../lib/routes";
import { DisplayApp } from "./DisplayApp";
import { displayParams } from "./params";

/** The dashboard display page, loaded on its own (see main.tsx). */
export function DashboardEntry() {
  const params = useMemo(() => {
    const route = matchRoute(window.location.pathname);
    const id = route.page === "dashboard" ? route.id : undefined;
    return displayParams(id, window.location.search);
  }, []);
  return <DisplayApp params={params} />;
}
