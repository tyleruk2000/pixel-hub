/** Weather and moon pictograms: PixelHub's own line art, drawn with the theme's colours. */

import type { Sky } from "../adapters";
import { useEnv } from "./context";

const CLOUD = "M14 36h21a8 8 0 0 0 1-15.9A11 11 0 0 0 15.3 19 8.5 8.5 0 0 0 14 36z";
const SMALL_CLOUD = "M20 38h17a6.5 6.5 0 0 0 .8-13A9 9 0 0 0 21 23.6 7 7 0 0 0 20 38z";

function Sun({ cx, cy, r, rays }: { readonly cx: number; readonly cy: number; readonly r: number; readonly rays: boolean }) {
  return (
    <g stroke="var(--accent)" fill="none" strokeWidth="2.2" strokeLinecap="round">
      <circle cx={cx} cy={cy} r={r} />
      {rays &&
        Array.from({ length: 8 }, (_, i) => {
          const a = (i * Math.PI) / 4;
          const inner = r + 3.5;
          const outer = r + 7;
          return (
            <line
              key={i}
              x1={cx + Math.cos(a) * inner}
              y1={cy + Math.sin(a) * inner}
              x2={cx + Math.cos(a) * outer}
              y2={cy + Math.sin(a) * outer}
            />
          );
        })}
    </g>
  );
}

function Moon({ cx, cy, r }: { readonly cx: number; readonly cy: number; readonly r: number }) {
  return (
    <path
      d={`M${cx + r * 0.35} ${cy - r} a${r} ${r} 0 1 0 ${r * 0.65} ${r * 1.55} a${r * 0.8} ${r * 0.8} 0 0 1 -${r * 0.65} -${r * 1.55}z`}
      fill="none"
      stroke="var(--dim)"
      strokeWidth="2.2"
      strokeLinejoin="round"
    />
  );
}

function Drops({ snow }: { readonly snow: boolean }) {
  const xs = [17, 25, 33];
  return (
    <g stroke={snow ? "var(--ink)" : "var(--rain)"} strokeWidth="2.2" strokeLinecap="round" fill={snow ? "var(--ink)" : "none"}>
      {xs.map((x, i) =>
        snow ? <circle key={x} cx={x} cy={41 + (i % 2) * 3} r="1.4" stroke="none" /> : <line key={x} x1={x + 1} y1={40} x2={x - 1.5} y2={45} />,
      )}
    </g>
  );
}

export function WeatherIcon({ sky, day, className = "" }: { readonly sky: Sky; readonly day: boolean; readonly className?: string }) {
  const cloud = (d: string) => <path d={d} fill="var(--panel)" stroke="var(--ink)" strokeWidth="2.2" strokeLinejoin="round" />;
  let body;
  switch (sky) {
    case "clear":
      body = day ? <Sun cx={24} cy={24} r={8.5} rays /> : <Moon cx={22} cy={24} r={11} />;
      break;
    case "partly":
      body = (
        <>
          {day ? <Sun cx={17} cy={17} r={6.5} rays /> : <Moon cx={16} cy={16} r={8} />}
          {cloud(SMALL_CLOUD)}
        </>
      );
      break;
    case "fog":
      body = (
        <g stroke="var(--dim)" strokeWidth="2.2" strokeLinecap="round">
          <line x1="9" y1="18" x2="39" y2="18" />
          <line x1="6" y1="25" x2="36" y2="25" />
          <line x1="12" y1="32" x2="42" y2="32" />
        </g>
      );
      break;
    case "drizzle":
    case "rain":
    case "snow":
      body = (
        <>
          <g transform="translate(0 -5)">{cloud(CLOUD)}</g>
          <Drops snow={sky === "snow"} />
        </>
      );
      break;
    case "storm":
      body = (
        <>
          <g transform="translate(0 -5)">{cloud(CLOUD)}</g>
          <path d="M25 33l-5 8h6l-3 7" fill="none" stroke="var(--warn)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
        </>
      );
      break;
    default:
      body = cloud(CLOUD);
  }
  return (
    <svg viewBox="0 0 48 48" className={className} aria-hidden="true">
      {body}
    </svg>
  );
}

/** The lit part of the moon for an illumination (0–1), waxing on the right. */
export function MoonDisc({ illumination, waxing, size = 48 }: { readonly illumination: number; readonly waxing: boolean; readonly size?: number }) {
  const paper = useEnv().theme === "paper";
  const r = 20;
  // The input is the illuminated area fraction, already projected onto the disc.
  const k = 1 - 2 * Math.max(0, Math.min(1, illumination));
  const rx = Math.abs(k) * r;
  const outer = waxing ? 1 : 0;
  const inner = k > 0 ? (waxing ? 0 : 1) : waxing ? 1 : 0;
  const d = `M24 4 A${r} ${r} 0 0 ${outer} 24 44 A${rx} ${r} 0 0 ${inner} 24 4z`;
  return (
    <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden="true">
      <circle cx="24" cy="24" r={r} fill={paper ? "var(--ink)" : "var(--panel-2)"} />
      <path d={d} fill={paper ? "var(--panel)" : "var(--ink)"} opacity="0.95" />
      <circle cx="24" cy="24" r={r} fill="none" stroke={paper ? "var(--dim)" : "var(--line-strong)"} strokeWidth="1.4" />
    </svg>
  );
}
