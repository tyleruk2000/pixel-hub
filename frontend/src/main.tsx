import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";

const root = document.getElementById("root");
if (!root) throw new Error("#root element missing from index.html");
const container = root;

function mount(node: ReactNode) {
  createRoot(container).render(<StrictMode>{node}</StrictMode>);
}

// Dashboards on wall screens load only their own runtime, not the management UI.
if (window.location.pathname.startsWith("/display/dashboard")) {
  void import("./dashboard/entry").then(({ DashboardEntry }) => {
    mount(<DashboardEntry />);
  });
} else {
  void import("./App").then(({ App }) => {
    mount(<App />);
  });
}
