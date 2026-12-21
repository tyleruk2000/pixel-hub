/** Line pictograms for navigation and LED-pixel glyphs for apps. */

import { validArt } from "../lib/catalogue";
import type { Section } from "../lib/routes";

const PATHS: Record<Section, string> = {
  // A display bezel with a status rule.
  overview: "M3 5h18v11H3z M3 13h18 M9 20h6 M12 16v4",
  // Four modules.
  apps: "M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z",
  // A screen divided into widget cells.
  dashboards: "M2 4h20v16H2z M2 11h12 M14 4v16 M8 11v9",
  // An LED panel with pixel rows.
  displays: "M2 6h20v12H2z M5 9h1 M8 9h1 M11 9h1 M14 9h1 M17 9h1 M5 12h1 M8 12h1 M11 12h1 M14 12h1 M17 12h1 M5 15h1 M8 15h1 M11 15h1 M14 15h1 M17 15h1",
  // A tablet and a small screen: displays on the network.
  devices: "M3 5h12v14H3z M18 9h4v10h-4z M8 16h2 M19.5 17h1",
  // A cycle with a timing mark.
  automation: "M20 12a8 8 0 1 1-2.3-5.6 M20 4v4h-4 M12 8v4l3 2",
  // Adjustment sliders.
  settings: "M4 6h10 M18 6h2 M16 4v4 M4 12h4 M12 12h8 M10 10v4 M4 18h12 M20 18h0 M18 16v4",
};

export function NavIcon({ section, className = "size-5" }: { readonly section: Section; readonly className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square">
      <path d={PATHS[section]} />
    </svg>
  );
}

/** 7×7 LED bitmaps keyed by manifest icon name. */
const GLYPHS: Record<string, readonly string[]> = {
  clock: [".#####.", "#..#..#", "#..#..#", "#..##.#", "#.....#", "#.....#", ".#####."],
  grid: ["#.#.#.#", ".......", "#.#.#.#", ".......", "#.#.#.#", ".......", "#.#.#.#"],
  app: ["#######", "#.....#", "#.###.#", "#.#.#.#", "#.###.#", "#.....#", "#######"],
};

export function AppGlyph({
  icon,
  art,
  lit = true,
  className = "size-9",
}: {
  readonly icon: string;
  /** A manifest's own 7×7 pictogram; preferred over the named glyph. */
  readonly art?: readonly string[] | null | undefined;
  readonly lit?: boolean;
  readonly className?: string;
}) {
  const rows = validArt(art) ?? GLYPHS[icon] ?? GLYPHS.app ?? [];
  return (
    <svg viewBox="0 0 35 35" className={className} aria-hidden="true">
      <rect width="35" height="35" className="fill-black" />
      {rows.flatMap((row, y) =>
        Array.from(row).map((cell, x) => (
          <rect
            key={`${x}-${y}`}
            x={x * 5 + 1}
            y={y * 5 + 1}
            width="3"
            height="3"
            rx="0.6"
            className={cell === "#" ? (lit ? "fill-amber" : "fill-ink-faint") : "fill-panel-800"}
          />
        )),
      )}
    </svg>
  );
}
