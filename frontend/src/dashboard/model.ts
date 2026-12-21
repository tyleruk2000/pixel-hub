/** Dashboard documents, mirroring src/pixelhub/dashboards/model.py. */

export const COLUMNS = 12;
export const PORTRAIT_COLUMNS = 6;
export const MIN_ROWS = 2;
export const MAX_ROWS = 24;
export const MAX_PORTRAIT_ROWS = 96;
export const MAX_WIDGETS = 48;
export const MAX_PAGES = 12;
export const MAX_STACK_CHILDREN = 8;
export const MIN_STACK_INTERVAL_S = 3;
export const MAX_STACK_INTERVAL_S = 300;
export const DEFAULT_STACK_INTERVAL_S = 15;
export const SYSTEM_SOURCE = "@system";

export type Theme = "instrument" | "oled" | "paper" | "amber";
export type Accent = "amber" | "green" | "cyan" | "red" | "violet" | "ink";
export type Density = "comfortable" | "compact";
export type Access = "private" | "public";
export type Orientation = "landscape" | "portrait";

export type Json = string | number | boolean | null | readonly Json[] | { readonly [key: string]: Json };
export type Options = Readonly<Record<string, Json>>;

export interface Rect {
  readonly x: number;
  readonly y: number;
  readonly w: number;
  readonly h: number;
}

export interface Appearance {
  readonly accent?: Accent | null;
  readonly density?: Density | null;
  readonly frame?: boolean | null;
  readonly title?: boolean | null;
}

/** Both page widgets and stack children have the same editable content. */
export interface WidgetContent {
  readonly id: string;
  readonly type: string;
  readonly app?: string | null;
  readonly title?: string | null;
  readonly options: Options;
  readonly appearance?: Appearance;
}

export interface Widget extends WidgetContent {
  readonly landscape: Rect;
  readonly portrait?: Rect | null;
  readonly children?: readonly WidgetContent[];
}

export interface Page {
  readonly id: string;
  readonly name: string;
  readonly rows: number;
  readonly portrait: "auto" | "custom";
  readonly dwell_s?: number | null;
  readonly appearance?: Appearance;
  readonly widgets: readonly Widget[];
}

export interface BurnIn {
  readonly shift: boolean;
  readonly dim_after_min: number;
  readonly night_screen: boolean;
}

export interface DisplayOptions {
  readonly rotate: boolean;
  readonly dwell_s: number;
  readonly header: boolean;
  readonly burn_in: BurnIn;
}

/** What the editor edits and publishes. */
export interface DashboardBody {
  readonly name: string;
  readonly theme: Theme;
  readonly appearance: Appearance;
  readonly display: DisplayOptions;
  readonly access: Access;
  readonly public_control: boolean;
  readonly pages: readonly Page[];
}

export interface Dashboard extends DashboardBody {
  readonly id: string;
  readonly updated_at: string;
  readonly revision: number;
}

export interface DashboardLink {
  readonly control: boolean;
  readonly created_at: string;
}

export interface DashboardSummary {
  readonly id: string;
  readonly name: string;
  readonly theme: Theme;
  readonly access: Access;
  readonly pages: number;
  readonly widgets: number;
  readonly updated_at: string;
  readonly has_draft: boolean;
  readonly link: DashboardLink | null;
}

export interface DashboardDetail {
  readonly dashboard: Dashboard;
  readonly draft: DashboardBody | null;
  readonly draft_saved_at: string | null;
  readonly link: DashboardLink | null;
  readonly default: boolean;
}

export interface DashboardTemplate {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly apps: readonly string[];
  readonly dashboard: DashboardBody;
}

export interface LinkCreated {
  readonly token: string;
  readonly path: string;
  readonly link: DashboardLink;
}

/** The editable part of a published dashboard. */
export function bodyOf(dashboard: Dashboard | DashboardBody): DashboardBody {
  const { name, theme, appearance, display, access, public_control, pages } = dashboard;
  return { name, theme, appearance, display, access, public_control, pages };
}

/** Every app (or the system source) a dashboard reads. */
export function sourcesOf(body: Pick<DashboardBody, "pages">): string[] {
  const found = new Set<string>();
  for (const page of body.pages) {
    for (const widget of page.widgets) {
      if (widget.app) found.add(widget.app);
      for (const child of widget.children ?? []) if (child.app) found.add(child.app);
    }
  }
  return [...found].sort();
}

/** A saved browser destination. Its address follows an assignment, never an access grant. */
export interface BrowserAssignment {
  readonly name: string;
  readonly group: string;
  readonly dashboard_id: string;
  readonly page_id: string | null;
}

export interface BrowserScreen extends BrowserAssignment {
  readonly id: string;
  readonly kind: "browser";
  readonly revision: number;
  readonly dashboard_name: string;
  readonly page_name: string;
}

/** Only published layouts received from the local hub may be drawn before review. */
export interface LayoutPreset {
  readonly format: "pixelhub-layout";
  readonly version: 1;
  readonly theme: Theme;
  readonly pages: readonly {
    readonly rows: number;
    readonly widgets: readonly Pick<Widget, "type" | "landscape" | "portrait">[];
  }[];
}

export interface GalleryEntry {
  readonly name: string;
  readonly description: string;
  readonly preset: LayoutPreset;
}
