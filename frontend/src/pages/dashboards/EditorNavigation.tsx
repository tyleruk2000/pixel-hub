import { Button } from "../../components/ui";
import { gridArea, pageLayout, readingOrder, type Layout } from "../../dashboard/grid";
import type { Orientation, Page } from "../../dashboard/model";
import { widgetSpec } from "../../dashboard/widgets/catalogue";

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
  page,
  rects,
  selection,
  onChoose,
  onMove,
}: {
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
          const name = widget.title || widgetSpec(widget.type)?.name || widget.type;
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
