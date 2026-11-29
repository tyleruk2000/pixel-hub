import type { ReactNode } from "react";
import { gridArea, NARROW_PX, pageLayout, type PageLayout } from "../grid";
import type { Appearance, Orientation, Page } from "../model";
import type { SourceState } from "../stream";
import { useSize } from "../widgets/useSize";
import { Tile } from "./Tile";

/** Rows in portrait are about as tall as a column is wide, and the page scrolls. */
const PORTRAIT_ROW_RATIO = 0.82;

export function PageGrid({
  page,
  orientation,
  sources,
  lastSeen,
  appearance,
  layout: override,
  children,
}: {
  readonly page: Page;
  readonly orientation: Orientation;
  readonly sources: ReadonlyMap<string, SourceState>;
  readonly lastSeen: number | null;
  readonly appearance: Appearance;
  /** The editor's layout while dragging (widgets reflow live). */
  readonly layout?: PageLayout;
  /** Extra grid items over the tiles (the editor's handles). */
  readonly children?: ReactNode;
}) {
  const [ref, size] = useSize();
  const layout = override ?? pageLayout(page, orientation, size.width > 0 && size.width < NARROW_PX);
  const rowHeight = orientation === "portrait" ? Math.max(56, (size.width / layout.columns) * PORTRAIT_ROW_RATIO) : null;
  const inherited = { ...appearance, ...Object.fromEntries(Object.entries(page.appearance ?? {}).filter(([, v]) => v != null)) };
  return (
    <div
      ref={ref}
      className="dash-grid"
      style={{
        gridTemplateColumns: `repeat(${layout.columns}, minmax(0, 1fr))`,
        gridTemplateRows: rowHeight ? `repeat(${layout.rows}, ${rowHeight.toFixed(1)}px)` : `repeat(${layout.rows}, minmax(0, 1fr))`,
      }}
    >
      {page.widgets.map((widget) => {
        const rect = layout.rects.get(widget.id);
        if (!rect) return null;
        return (
          <div
            key={widget.id}
            style={{ ...gridArea(rect), display: "grid", minWidth: 0, minHeight: 0 }}
          >
            <Tile
              widget={widget}
              source={widget.app ? sources.get(widget.app) : undefined}
              sources={widget.type === "stack" ? sources : undefined}
              lastSeen={lastSeen}
              inherited={inherited}
            />
          </div>
        );
      })}
      {children}
    </div>
  );
}
