import { useMemo, useState } from "react";
import { arrangePage, type Arrangement } from "../../dashboard/edit";
import { Button } from "../../components/ui";
import { gridArea, pageLayout, readingOrder, type Layout } from "../../dashboard/grid";
import type { Orientation, Page } from "../../dashboard/model";
import type { AppChoice } from "./WidgetFields";
import { editorName } from "../../dashboard/widgets/catalogue";

export function PageOverview({
  pages,
  currentPage,
  orientation,
  narrow,
  onOpen,
}: {
  readonly pages: readonly Page[];
  readonly currentPage: string;
  readonly orientation: Orientation;
  readonly narrow: boolean;
  readonly onOpen: (id: string) => void;
}) {
  return (
    <section id="ed-page-overview" aria-label="Page overview" className="surface mb-4 rounded-sm p-3">
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5" role="list">
        {pages.map((page) => {
          const layout = pageLayout(page, orientation, narrow);
          const count = page.widgets.length;
          const summary = count === 0 ? "Empty" : `${count} widget${count === 1 ? "" : "s"}`;
          return (
            <li key={page.id} className="min-w-0">
              <button
                type="button"
                className="ed-overview-card grid w-full gap-2 rounded-xs border border-hairline bg-panel-850 p-2 text-left hover:border-hairline-strong"
                aria-current={page.id === currentPage ? "page" : undefined}
                aria-label={`Open ${page.name}, ${summary}`}
                onClick={() => {
                  onOpen(page.id);
                }}
              >
                <span
                  aria-hidden="true"
                  className="ed-overview-preview"
                  data-orientation={orientation}
                  style={{
                    gridTemplateColumns: `repeat(${layout.columns}, minmax(0, 1fr))`,
                    gridTemplateRows: `repeat(${layout.rows}, minmax(0, 1fr))`,
                  }}
                >
                  {[...layout.rects].map(([id, rect]) => <span key={id} style={gridArea(rect)} />)}
                </span>
                <span className="min-w-0">
                  <span className="block truncate text-sm text-ink">{page.name}</span>
                  <span className="block font-mono text-[10px] text-ink-dim">{summary}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function WidgetOrder({
  apps,
  page,
  rects,
  selection,
  onChoose,
  onMove,
}: {
  readonly apps: readonly AppChoice[];
  readonly page: Page;
  readonly rects: Layout;
  readonly selection: ReadonlySet<string>;
  readonly onChoose: (id: string) => void;
  readonly onMove: (id: string, direction: -1 | 1) => void;
}) {
  const widgets = new Map(page.widgets.map((widget) => [widget.id, widget]));
  const order = readingOrder(rects);
  if (order.length === 0) return null;

  return (
    <section className="ed-phone-order surface mb-3 rounded-sm" aria-labelledby="ed-widget-order-title">
      <h2 id="ed-widget-order-title" className="label-engraved border-b border-hairline px-3 py-2.5 text-ink-dim">Widget order</h2>
      <ol className="ed-order-list" role="list">
        {order.map((id, index) => {
          const widget = widgets.get(id);
          if (!widget) return null;
          const name = editorName(widget, apps);
          return (
            <li key={id} className="ed-order-row" data-selected={selection.has(id) || undefined}>
              <button
                type="button"
                className="min-w-0 truncate px-3 text-left text-sm text-ink"
                aria-pressed={selection.has(id)}
                onClick={() => {
                  onChoose(id);
                }}
              >
                {name}
              </button>
              <Button size="sm" className="ed-order-arrow" aria-label={`Move ${name} up`} aria-disabled={index === 0} onClick={() => {
                if (index > 0) onMove(id, -1);
              }}>
                <span aria-hidden="true">↑</span>
              </Button>
              <Button size="sm" className="ed-order-arrow" aria-label={`Move ${name} down`} aria-disabled={index === order.length - 1} onClick={() => {
                if (index < order.length - 1) onMove(id, 1);
              }}>
                <span aria-hidden="true">↓</span>
              </Button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

const presets: ReadonlyArray<[Arrangement, string]> = [
  ["columns", "Two columns"], ["grid", "Three columns"], ["rows", "Rows"], ["feature", "Feature left"],
];

export function ArrangePage({ page, orientation, narrow, onApply }: {
  readonly page: Page;
  readonly orientation: Orientation;
  readonly narrow: boolean;
  readonly onApply: (next: Page) => void;
}) {
  const [open, setOpen] = useState(false);
  const layouts = useMemo(() => open ? presets.filter(([preset]) => preset !== "grid" || page.widgets.length >= 3).map(([preset, label]) => ({
    preset, label, next: arrangePage(page, preset, orientation, narrow),
  })) : [], [open, page, orientation, narrow]);
  return (
    <>
      <Button size="sm" aria-expanded={open} onClick={() => { setOpen(!open); }}>Arrange page</Button>
      {open && (
        <section aria-label="Arrange page" className="surface order-last mt-1 basis-full rounded-sm p-3">
          <p className="mb-2 text-xs text-ink-dim">
            Fit all {page.widgets.length} widgets in reading order. This changes the {orientation === "portrait" ? "upright" : "landscape"} layout. Undo restores it.
          </p>
          <div className={layouts.length === 3 ? "grid grid-cols-3 gap-2" : "grid grid-cols-2 gap-2 sm:grid-cols-4"}>
            {layouts.map(({ preset, label, next }) => {
              const layout = next && pageLayout(next, orientation, narrow);
              return (
                <button key={preset} type="button" disabled={!next}
                  onClick={() => { if (next) { onApply(next); setOpen(false); } }}
                  className="group rounded-xs border border-hairline p-2 text-xs text-ink-dim hover:border-amber-dim hover:text-amber disabled:opacity-60">
                  {layout ? (
                    <span aria-hidden="true" className="mb-1.5 grid h-14"
                      style={{ gridTemplateColumns: `repeat(${layout.columns}, 1fr)`, gridTemplateRows: `repeat(${layout.rows}, 1fr)` }}>
                      {[...layout.rects].map(([id, rect]) => (
                        <span key={id} style={gridArea(rect)} className="bg-panel-700 outline-1 -outline-offset-1 outline-panel-950 first:bg-amber-dim group-hover:first:bg-amber" />
                      ))}
                    </span>
                  ) : <span className="mb-1.5 grid h-14 place-items-center">Needs more rows</span>}
                  {label}
                </button>
              );
            })}
          </div>
        </section>
      )}
    </>
  );
}
