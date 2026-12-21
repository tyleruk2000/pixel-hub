/** Dashboard-wide settings: look, display care, and who can open it. */

import { useState } from "react";
import { Button, CopyField, Field, Notice, Select, TextInput, Toggle } from "../../components/ui";
import type { DashboardApi } from "../../dashboard/api";
import type { DashboardBody, DashboardLink, Page, Theme } from "../../dashboard/model";
import { DENSITIES, THEMES } from "../../dashboard/themes";
import { useLinkHandler } from "../../hooks/useLocation";
import { useScreens } from "../../hooks/useScreens";
import { AccentPicker } from "./Inspector";

type Change = (change: (body: DashboardBody) => DashboardBody, key: string) => void;

const THEME_SWATCH: Readonly<Record<Theme, readonly [string, string, string]>> = {
  instrument: ["#050607", "#0b0d0e", "#ffb000"],
  oled: ["#000000", "#000000", "#f0a400"],
  paper: ["#e8eae5", "#f8f8f5", "#9a5800"],
  amber: ["#000000", "#060400", "#ffb000"],
};

export function LookPanel({ body, onChange }: { readonly body: DashboardBody; readonly onChange: Change }) {
  return (
    <div className="grid gap-4">
      <Field label="Name" htmlFor="dash-name">
        <TextInput
          id="dash-name"
          value={body.name}
          maxLength={60}
          onChange={(event) => {
            const name = event.target.value;
            onChange((b) => ({ ...b, name }), "name");
          }}
        />
      </Field>
      <fieldset>
        <legend className="mb-2 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Theme</legend>
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label="Theme">
          {THEMES.map((theme) => {
            const [bg, panel, accent] = THEME_SWATCH[theme.id];
            const selected = body.theme === theme.id;
            return (
              <button
                key={theme.id}
                type="button"
                role="radio"
                aria-checked={selected}
                title={theme.description}
                onClick={() => {
                  onChange((b) => ({ ...b, theme: theme.id }), "theme");
                }}
                className={`flex items-center gap-2 rounded-xs border p-2 text-left text-xs ${selected ? "border-amber text-ink" : "border-hairline text-ink-dim hover:border-hairline-strong"}`}
              >
                <svg viewBox="0 0 24 16" className="h-4 w-6 shrink-0" aria-hidden="true">
                  <rect width="24" height="16" fill={bg} stroke="#3a4448" strokeWidth="0.6" />
                  <rect x="2" y="2" width="9" height="12" fill={panel} stroke="#3a4448" strokeWidth="0.4" />
                  <rect x="13" y="2" width="9" height="5" fill={panel} stroke="#3a4448" strokeWidth="0.4" />
                  <rect x="3" y="4" width="3" height="0.8" fill={accent} />
                </svg>
                {theme.name}
              </button>
            );
          })}
        </div>
      </fieldset>
      <div className="grid gap-2">
        <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Accent</span>
        <AccentPicker
          value={body.appearance.accent ?? null}
          onChange={(accent) => {
            onChange((b) => ({ ...b, appearance: { ...b.appearance, accent } }), "accent");
          }}
        />
      </div>
      <Field label="Density" htmlFor="dash-density">
        <Select
          id="dash-density"
          value={body.appearance.density ?? "comfortable"}
          onChange={(event) => {
            const density = event.target.value === "compact" ? "compact" : null;
            onChange((b) => ({ ...b, appearance: { ...b.appearance, density } }), "density");
          }}
        >
          {DENSITIES.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </Select>
      </Field>
    </div>
  );
}

function Switch({ label, hint, checked, onChange }: { readonly label: string; readonly hint?: string; readonly checked: boolean; readonly onChange: (on: boolean) => void }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <div>
        <p className="text-sm text-ink">{label}</p>
        {hint && <p className="mt-0.5 text-xs leading-relaxed text-ink-faint">{hint}</p>}
      </div>
      <Toggle label={label} checked={checked} onChange={onChange} />
    </div>
  );
}

export function DisplayPanel({ body, onChange }: { readonly body: DashboardBody; readonly onChange: Change }) {
  const display = body.display;
  const set = (patch: Partial<DashboardBody["display"]>, key: string) => {
    onChange((b) => ({ ...b, display: { ...b.display, ...patch } }), key);
  };
  const care = (patch: Partial<DashboardBody["display"]["burn_in"]>, key: string) => {
    onChange((b) => ({ ...b, display: { ...b.display, burn_in: { ...b.display.burn_in, ...patch } } }), key);
  };
  return (
    <div className="grid gap-4">
      <Switch label="Header" hint="The name, the time and the link lamp along the top." checked={display.header} onChange={(on) => {
        set({ header: on }, "header");
      }} />
      <Field label="Seconds per page" htmlFor="dash-dwell" hint="The default time per page when Rotate pages is on. Set a different time in the page settings.">
        <TextInput
          id="dash-dwell"
          type="number"
          min={5}
          max={3600}
          value={display.dwell_s}
          onChange={(event) => {
            const n = Number(event.target.value);
            if (Number.isFinite(n) && n >= 5 && n <= 3600) set({ dwell_s: Math.round(n) }, "dwell");
          }}
        />
      </Field>
      <Switch label="Drift against burn-in" hint="Moves the page by a few pixels every two minutes." checked={display.burn_in.shift} onChange={(on) => {
        care({ shift: on }, "shift");
      }} />
      <Field label="Dim when idle" htmlFor="dash-dim" hint="Minutes without a touch before the screen dims; 0 never dims.">
        <TextInput
          id="dash-dim"
          type="number"
          min={0}
          max={240}
          value={display.burn_in.dim_after_min}
          onChange={(event) => {
            const n = Number(event.target.value);
            if (Number.isFinite(n) && n >= 0 && n <= 240) care({ dim_after_min: Math.round(n) }, "dim");
          }}
        />
      </Field>
      <Switch
        label="Night screen"
        hint="During night mode (Automation), show only a dim clock that moves once a minute on black."
        checked={display.burn_in.night_screen}
        onChange={(on) => {
          care({ night_screen: on }, "night");
        }}
      />
    </div>
  );
}

export function PagePanel({
  page,
  onRename,
  onRows,
  onDwell,
  onPortrait,
  rowsProblem,
}: {
  readonly page: Page;
  readonly onRename: (name: string) => void;
  readonly onRows: (rows: number) => void;
  readonly onDwell: (seconds: number | null) => void;
  readonly onPortrait: (mode: "auto" | "custom") => void;
  readonly rowsProblem: string | null;
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Page name" htmlFor="page-name">
        <TextInput
          id="page-name"
          value={page.name}
          maxLength={60}
          onChange={(event) => {
            onRename(event.target.value);
          }}
        />
      </Field>
      <Field label="Rows" htmlFor="page-rows" hint={rowsProblem ?? "Landscape grid height: 12 columns by this many rows."} error={rowsProblem ?? undefined}>
        <TextInput
          id="page-rows"
          type="number"
          min={2}
          max={24}
          value={page.rows}
          onChange={(event) => {
            const n = Number(event.target.value);
            if (Number.isFinite(n) && event.target.value !== "") onRows(n);
          }}
        />
      </Field>
      <Field label="Seconds on this page" htmlFor="page-dwell" hint="Empty uses the dashboard's time.">
        <TextInput
          id="page-dwell"
          type="number"
          min={5}
          max={3600}
          value={page.dwell_s ?? ""}
          onChange={(event) => {
            const raw = event.target.value;
            const n = Number(raw);
            if (raw === "") onDwell(null);
            else if (Number.isFinite(n) && n >= 5 && n <= 3600) onDwell(Math.round(n));
          }}
        />
      </Field>
      <Field label="Upright layout" htmlFor="page-portrait" hint="Automatic packs the widgets in reading order; moving one upright makes it your own.">
        <Select
          id="page-portrait"
          value={page.portrait}
          onChange={(event) => {
            onPortrait(event.target.value === "custom" ? "custom" : "auto");
          }}
        >
          <option value="auto">Automatic</option>
          <option value="custom">My own arrangement</option>
        </Select>
      </Field>
    </div>
  );
}

export interface AccessProps {
  readonly dashboardId: string;
  readonly body: DashboardBody;
  readonly published: DashboardBody;
  readonly link: DashboardLink | null;
  readonly api: DashboardApi;
  readonly onChange: Change;
  readonly onLink: (link: DashboardLink | null) => void;
}

export function AccessPanel({ dashboardId, body, published, link, api, onChange, onLink }: AccessProps) {
  const [token, setToken] = useState<string | null>(null);
  const [control, setControl] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [kiosk, setKiosk] = useState(true);
  const { browsers, selected } = useScreens();
  const handleLink = useLinkHandler();
  const destinations = (browsers.resource.data ?? []).filter((screen) => screen.dashboard_id === dashboardId);
  const [destinationId, setDestinationId] = useState<string | null>(null);
  const destination = destinations.find((screen) => screen.id === (destinationId ?? selected?.id));
  const [startPageId, setStartPageId] = useState(() => published.pages[0]?.id ?? "");
  const [themeOverride, setThemeOverride] = useState<Theme | "">("");
  const origin = window.location.origin;

  const run = (task: () => Promise<void>) => {
    setBusy(true);
    setProblem(null);
    task().then(
      () => {
        setBusy(false);
      },
      (error: unknown) => {
        setBusy(false);
        setProblem(error instanceof Error ? error.message : String(error));
      },
    );
  };

  const params = new URLSearchParams();
  const startPage = Math.max(1, published.pages.findIndex((page) => page.id === startPageId) + 1);
  if (token) params.set("token", token);
  if (kiosk) params.set("kiosk", "1");
  if (!destination && startPage > 1) params.set("page", String(startPage));
  if (themeOverride) params.set("theme", themeOverride);
  const query = params.toString();
  const url = `${origin}/display/dashboard/${destination?.id ?? dashboardId}${query ? `?${query}` : ""}`;
  const unpublishedAccess = body.access !== published.access || body.public_control !== published.public_control;

  return (
    <div className="grid gap-5">
      <fieldset className="grid gap-2">
        <legend className="mb-1 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Who can open it</legend>
        {(
          [
            ["private", "Private", "Open in a management browser or with this dashboard’s display link."],
            ["public", "Public on my network", "Anyone who can reach PixelHub. Personal app data and PixelHub's health stay hidden."],
          ] as const
        ).map(([value, label, hint]) => (
          <label key={value} className={`flex cursor-pointer items-start gap-3 rounded-xs border p-3 ${body.access === value ? "border-amber-dim bg-panel-800" : "border-hairline"}`}>
            <input
              type="radio"
              name="dash-access"
              className="mt-1 accent-amber"
              checked={body.access === value}
              onChange={() => {
                onChange((b) => ({ ...b, access: value }), "access");
              }}
            />
            <span>
              <span className="block text-sm text-ink">{label}</span>
              <span className="block text-xs leading-relaxed text-ink-faint">{hint}</span>
            </span>
          </label>
        ))}
        {body.access === "public" && (
          <Switch label="Public screens may press buttons" hint="Timer and other action buttons. Management browsers can always use them." checked={body.public_control} onChange={(on) => {
            onChange((b) => ({ ...b, public_control: on }), "public_control");
          }} />
        )}
        {unpublishedAccess && <Notice tone="warn">Access changes apply when you publish.</Notice>}
      </fieldset>

      <fieldset className="grid gap-3">
        <legend className="mb-1 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Display link</legend>
        <p className="text-xs leading-relaxed text-ink-faint">
          A display link opens just this dashboard. Replacing or revoking it disconnects screens using the old link.
        </p>
        <p className="text-sm text-ink-dim">
          {link ? `A link exists (${link.control ? "can press buttons" : "watch only"}), made ${new Date(link.created_at).toLocaleString()}.` : "No display link."}
          {link && !token && " Its address was shown once; make a new one to copy it again."}
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-ink-dim">
            <Toggle label="Link can press buttons" checked={control} onChange={setControl} />
            Can press buttons
          </label>
          <Button
            size="sm"
            variant="primary"
            busy={busy}
            onClick={() => {
              run(() =>
                api.createLink(dashboardId, control).then((created) => {
                  setToken(created.token);
                  onLink(created.link);
                }),
              );
            }}
          >
            {link ? "New link" : "Make a link"}
          </Button>
          {link && (
            <Button
              size="sm"
              variant="danger"
              busy={busy}
              onClick={() => {
                run(() =>
                  api.revokeLink(dashboardId).then(() => {
                    setToken(null);
                    onLink(null);
                  }),
                );
              }}
            >
              Revoke
            </Button>
          )}
        </div>
        {problem && <Notice tone="error">{problem}</Notice>}
      </fieldset>

      <fieldset className="grid gap-3">
        <legend className="mb-1 font-mono text-[11px] uppercase tracking-[0.12em] text-ink-dim">Screen address</legend>
        <p className="text-xs leading-relaxed text-ink-dim">Choose where this browser screen starts, then copy the address to open it on another device. Screens show the published dashboard.</p>
        {destinations.length > 0 && (
          <Field label="Destination" htmlFor="dash-destination" hint={destination ? "This address follows the screen. Its access link only works for this layout." : "A direct address always opens this layout."}>
            <Select id="dash-destination" value={destination?.id ?? ""} onChange={(event) => { setDestinationId(event.target.value); }}>
              <option value="">This dashboard</option>
              {destinations.map((screen) => (
                <option key={screen.id} value={screen.id}>
                  {screen.name}{screen.group && ` · ${screen.group}`}{destinations.some((s) => s.id !== screen.id && s.name === screen.name && s.group === screen.group) && ` · ${screen.id.slice(-6)}`}
                </option>
              ))}
            </Select>
          </Field>
        )}
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-xs text-ink-dim">
            <Toggle label="Kiosk" checked={kiosk} onChange={setKiosk} />
            Kiosk: no header, keep the screen awake
          </label>
          {destination ? (
            <p className="break-words text-xs text-ink-dim">Starts on {destination.page_name}.{" "}
              <a href={`/?screen=${destination.id}`} onClick={handleLink} className="text-amber hover:underline">Manage {destination.name}</a></p>
          ) : <label className="flex items-center gap-2 text-xs text-ink-dim">
            Start page
            <select className="h-8 max-w-44 rounded-xs border border-hairline bg-panel-950 px-2 text-ink" value={published.pages[startPage - 1]?.id ?? ""} onChange={(event) => {
              setStartPageId(event.target.value);
            }}>
              {published.pages.map((page) => (
                <option key={page.id} value={page.id}>
                  {page.name}
                </option>
              ))}
            </select>
          </label>}
          <label className="flex items-center gap-2 text-xs text-ink-dim">
            Theme here
            <select className="h-8 rounded-xs border border-hairline bg-panel-950 px-2 text-ink" value={themeOverride} onChange={(event) => {
              setThemeOverride(event.target.value as Theme | "");
            }}>
              <option value="">Dashboard's</option>
              {THEMES.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <CopyField value={url} label="Screen address" id="dash-url" />
        {published.access === "private" && !token && <p className="text-xs text-ink-dim">Open PixelHub management in that browser first or create a display link above.</p>}
        <div>
          <a className="inline-flex h-8 items-center rounded-xs border border-hairline px-2.5 font-mono text-[10.5px] uppercase tracking-[0.14em] text-ink-dim hover:text-ink" href={url} target="_blank" rel="noreferrer">
            Open on this screen
          </a>
        </div>
      </fieldset>
    </div>
  );
}
