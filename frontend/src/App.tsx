import { matchRoute } from "./lib/routes";
import { DisplayPage } from "./pages/DisplayPage";
import { LandingPage } from "./pages/LandingPage";
import { NotFoundPage } from "./pages/NotFoundPage";

/** Routes are resolved once per page load; links between pages are plain navigations. */
export function App() {
  const route = matchRoute(window.location.pathname);
  switch (route.page) {
    case "landing":
      return <LandingPage />;
    case "display":
      return <DisplayPage app={route.app} />;
    case "not-found":
      return <NotFoundPage />;
  }
}
