import { useEffect, useState } from "react";
import { DEFAULT_STACK_INTERVAL_S, MAX_STACK_CHILDREN, MAX_STACK_INTERVAL_S, MIN_STACK_INTERVAL_S } from "../model";
import { option, type WidgetProps } from "./context";
import "./stack.css";

export function Stack({ widget, renderChild, childName }: WidgetProps) {
  const children = widget.children?.slice(0, MAX_STACK_CHILDREN) ?? [];
  const [activeId, setActiveId] = useState<string | null>(null);
  const [hovered, setHovered] = useState(false);
  const [touched, setTouched] = useState(false);
  const [focused, setFocused] = useState(false);
  const [paused, setPaused] = useState(() =>
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const index = Math.max(0, children.findIndex((child) => child.id === activeId));
  const active = children[index];
  const nextId = children[(index + 1) % children.length]?.id;
  const interval = option(widget.options, "interval_s", DEFAULT_STACK_INTERVAL_S);
  const seconds = Number.isInteger(interval) && interval >= MIN_STACK_INTERVAL_S && interval <= MAX_STACK_INTERVAL_S
    ? interval
    : DEFAULT_STACK_INTERVAL_S;
  const rotating = children.length > 1 && !paused && !hovered && !touched && !focused;

  useEffect(() => {
    if (!rotating || !nextId) return;
    const timer = window.setTimeout(() => { setActiveId(nextId); }, seconds * 1000);
    return () => { window.clearTimeout(timer); };
  }, [nextId, rotating, seconds]);

  if (!active || !renderChild) return <p className="w-empty">Add widgets to this stack in the designer.</p>;
  const name = (child: typeof active) => child.title || childName?.(child) || child.type;
  return (
    <div
      className="w-stack"
      role="group"
      aria-roledescription="carousel"
      aria-label={widget.title || "Stacked widgets"}
      onPointerEnter={(event) => { if (event.pointerType !== "touch") setHovered(true); }}
      onPointerLeave={() => { setHovered(false); setTouched(false); }}
      onPointerDown={(event) => { if (event.pointerType === "touch") setTouched(true); }}
      onPointerUp={() => { setTouched(false); }}
      onPointerCancel={() => { setTouched(false); }}
      onFocusCapture={(event) => { if (event.target.matches(":focus-visible")) setFocused(true); }}
      onBlurCapture={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
      }}
    >
      <div
        className="w-stack-pane"
        role="group"
        aria-roledescription="slide"
        aria-label={`${name(active)} (${index + 1} of ${children.length})`}
        aria-live={rotating ? "off" : "polite"}
      >
        {renderChild(active)}
      </div>
      {children.length > 1 && (
        <div className="w-stack-controls">
          <button
            type="button"
            className="w-stack-toggle"
            aria-label={paused ? "Resume stack rotation" : "Pause stack rotation"}
            onClick={() => {
              if (paused) setFocused(false);
              setPaused((previous) => !previous);
            }}
          >
            {paused ? "Play" : "Pause"}
          </button>
          <div className="w-stack-dots" role="group" aria-label="Choose a widget">
            {children.map((child, i) => (
              <button
                key={child.id}
                type="button"
                aria-label={`Show ${name(child)} (${i + 1} of ${children.length})`}
                aria-pressed={i === index}
                title={name(child)}
                onClick={() => { setActiveId(child.id); }}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

