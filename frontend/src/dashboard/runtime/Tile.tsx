import { Component, type ReactNode } from "react";
import { freshness } from "../freshness";
import type { Appearance, Widget, WidgetContent } from "../model";
import type { SourceState } from "../stream";
import { useEnv, useServerNow } from "../widgets/context";
import { widgetSpec } from "../widgets/catalogue";

class Boundary extends Component<{ readonly children: ReactNode; readonly resetKey: unknown }, { failed: boolean; key: unknown }> {
  override state = { failed: false, key: undefined as unknown };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  static getDerivedStateFromProps(props: { resetKey: unknown }, state: { failed: boolean; key: unknown }) {
    return props.resetKey === state.key ? null : { failed: false, key: props.resetKey };
  }

  override render() {
    return this.state.failed ? <p className="w-empty">This widget could not draw the app's data.</p> : this.props.children;
  }
}

export interface TileProps {
  readonly widget: WidgetContent & Pick<Widget, "children">;
  readonly source: SourceState | undefined;
  readonly sources?: ReadonlyMap<string, SourceState> | undefined;
  readonly lastSeen: number | null;
  /** Page and dashboard appearance; the widget's own wins. */
  readonly inherited: Appearance;
}

/** One widget in its frame: title, data chips, the status rule, then the body. */
export function Tile({ widget, source, sources, lastSeen, inherited }: TileProps) {
  const env = useEnv();
  const now = useServerNow(30_000);
  const spec = widgetSpec(widget.type);
  const appearance = { ...inherited, ...stripNulls(widget.appearance ?? {}) };
  const title = widget.title ?? (spec?.bare ? null : (spec?.name ?? widget.type));
  const showTitle = appearance.title !== false && Boolean(title);
  const measured = freshness(source, env.link, now - env.offsetMs, lastSeen, Boolean(widget.app));
  // App screens draw their own SIM and age marks.
  const fresh = widget.type === "frame" ? { ...measured, chips: measured.chips.filter((c) => c.tone !== "sim") } : measured;
  const Body = spec?.component;
  const chips = fresh.chips.length > 0 && (
    <span className={`tile-chips ${showTitle ? "" : "tile-chips-float"}`}>
      {fresh.chips.map((chip) => (
        <span key={chip.text} className="chip" data-tone={chip.tone}>
          {chip.text}
        </span>
      ))}
    </span>
  );
  return (
    <section
      className="tile"
      aria-label={title ?? spec?.name ?? widget.type}
      data-data={fresh.mark === "live" || fresh.mark === "none" ? undefined : fresh.mark}
      data-frame={appearance.frame === false ? "false" : undefined}
      data-title={showTitle ? undefined : "false"}
      data-widget={widget.type}
      data-accent={appearance.accent ?? undefined}
    >
      {showTitle && (
        <>
          <header className="tile-head">
            <span className="tile-title">{title}</span>
            {chips}
          </header>
          <div className="tile-rule" aria-hidden="true" />
        </>
      )}
      {!showTitle && chips}
      <div className="tile-body">
        {Body ? (
          <Boundary resetKey={source?.rev}>
            <Body
              key={widget.type === "frame" ? widget.app : undefined}
              widget={widget}
              state={source?.state}
              meta={source?.meta}
              childName={widget.type === "stack" ? (child) => widgetSpec(child.type)?.name ?? child.type : undefined}
              renderChild={widget.type === "stack" ? (child) => (
                <Tile
                  key={child.id}
                  widget={child}
                  source={child.app ? sources?.get(child.app) : undefined}
                  lastSeen={lastSeen}
                  inherited={{ ...appearance, frame: false }}
                />
              ) : undefined}
            />
          </Boundary>
        ) : (
          <p className="w-empty">This kind of widget is not in this version of PixelHub.</p>
        )}
      </div>
    </section>
  );
}

function stripNulls(appearance: Appearance): Appearance {
  return Object.fromEntries(Object.entries(appearance).filter(([, v]) => v !== null && v !== undefined));
}
