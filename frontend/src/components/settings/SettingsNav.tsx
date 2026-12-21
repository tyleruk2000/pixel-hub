import { useEffect, useRef } from "react";

const GROUPS = [
  ["Preferences", [
    ["general", "Location, time & units"],
    ["data", "Data sources"],
    ["sources", "Custom sources"],
    ["credentials", "API credentials"],
  ]],
  ["Integrations", [
    ["mqtt", "MQTT"],
    ["homeassistant", "Home Assistant"],
    ["sim-bridge", "Sim bridge"],
  ]],
  ["Server", [
    ["about", "Software & diagnostics"],
    ["network", "Network"],
    ["https", "Security · HTTPS"],
    ["backup", "Backup & restore"],
  ]],
] as const;

export function SettingsNav() {
  const menu = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      if (menu.current?.open && event.target instanceof Node && !menu.current.contains(event.target)) {
        menu.current.open = false;
      }
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => { document.removeEventListener("pointerdown", closeOutside); };
  }, []);

  useEffect(() => {
    // Native fragment links move keyboard focus to the named panel, even on a repeat jump.
    const panels = GROUPS.flatMap(([, links]) => links.map(([id]) => document.getElementById(id)));
    for (const panel of panels) {
      if (panel) panel.tabIndex = -1;
    }

    // A direct link may arrive before the panels above it have loaded their forms.
    const target = panels.find((panel) => panel && window.location.hash === "#" + panel.id);
    if (!target) return;
    const align = () => { target.scrollIntoView({ block: "start" }); };
    align();
    const focus = target.id === "credentials" ? document.getElementById("secret-value") : target;
    focus?.focus({ preventScroll: true });
    const observer = new ResizeObserver(align);
    for (const panel of panels) {
      if (panel) observer.observe(panel);
    }
    const stop = () => { observer.disconnect(); };
    const events = ["pointerdown", "wheel", "keydown", "hashchange"];
    for (const event of events) window.addEventListener(event, stop, { once: true });
    return () => {
      stop();
      for (const event of events) window.removeEventListener(event, stop);
    };
  }, []);

  return (
    <nav aria-label="Settings sections" className="sticky top-14 z-20 mb-4 flex items-center justify-between gap-2 border-y border-hairline bg-panel-950 py-1.5 lg:mb-5">
      <details
        ref={menu}
        className="group"
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.currentTarget.open = false;
            event.currentTarget.querySelector("summary")?.focus();
          }
        }}
      >
        <summary className="flex min-h-11 cursor-pointer list-none items-center gap-3 rounded-xs border border-hairline-strong bg-panel-800 px-3 text-sm font-medium text-ink hover:border-amber group-open:border-amber [&::-webkit-details-marker]:hidden">
          Jump to section
          <svg aria-hidden="true" viewBox="0 0 12 8" className="w-3 text-amber group-open:rotate-180">
            <path d="m1 1 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.5" />
          </svg>
        </summary>
        <div className="absolute inset-x-0 top-full grid max-h-[max(6rem,calc(100dvh-17rem))] gap-3 overflow-y-auto overscroll-contain rounded-sm border border-hairline-strong bg-panel-900 p-3 shadow-xl sm:grid-cols-3">
          {GROUPS.map(([group, links]) => (
            <div key={group} className="grid grid-cols-2 content-start sm:block">
              <p className="label-engraved col-span-2 px-2 sm:px-3 py-2 text-amber">{group}</p>
              {links.map(([id, label]) => (
                <a
                  key={id}
                  href={`#${id}`}
                  className="flex min-h-11 items-center px-2 sm:px-3 text-sm text-ink hover:bg-panel-800 hover:text-amber focus-visible:bg-panel-800"
                  onClick={() => { if (menu.current) menu.current.open = false; }}
                >
                  {label}
                </a>
              ))}
            </div>
          ))}
        </div>
      </details>
      <a href="#settings" className="flex min-h-11 items-center gap-2 px-3 text-sm text-ink-dim hover:text-amber">
        <span aria-hidden="true">↑</span> Top
      </a>
    </nav>
  );
}
