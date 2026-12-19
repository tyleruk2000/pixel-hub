import type { LayoutPreset } from "../dashboard/model";

// Small, static diagrams of the first page. No provider requests or sample readings.
const palettes = {
  instrument: ["#090d0f", "#152027", "#cfe1e4", "#ffb000"],
  paper: ["#bebfb4", "#ebece2", "#172324", "#405c62"],
  oled: ["#000", "#0b171c", "#c3e3ed", "#54dbce"],
  amber: ["#100c06", "#261b0b", "#ffe0a1", "#ffac20"],
} as const;

export function TemplateThumb({ body }: { readonly body: Pick<LayoutPreset, "theme" | "pages"> }) {
  const page = body.pages[0];
  if (!page) return null;
  const [base, panel, ink, accent] = palettes[body.theme];
  return (
    <svg viewBox={`0 0 120 ${page.rows * 10}`} aria-hidden="true" className="w-full rounded-xs" style={{ background: base }}>
      {page.widgets.map(({ type, landscape: box }) => {
        const w = box.w * 10 - 1.8;
        const h = box.h * 10 - 1.8;
        return (
          <g key={`${box.x}-${box.y}`} transform={`translate(${box.x * 10 + 0.9} ${box.y * 10 + 0.9})`}>
            <rect width={w} height={h} rx="1" fill={panel} stroke={ink} strokeOpacity=".2" strokeWidth=".4" />
            <svg x="2" y="2" width={w - 4} height={h - 4} viewBox="0 0 60 36" color={ink} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round">
              <SymbolFor type={type} accent={accent} />
            </svg>
          </g>
        );
      })}
    </svg>
  );
}

function SymbolFor({ type, accent }: { readonly type: string; readonly accent: string }) {
  switch (type) {
    case "clock.analog":
      return <>
        <circle cx="30" cy="18" r="16" opacity=".45" />
        <path d="M30 3v3m15 12h-3M30 33v-3M15 18h3" />
        <path d="M22 13l8 5 9-9" stroke={accent} strokeWidth="2.5" />
      </>;
    case "clock.word":
      return <>{Array.from({ length: 56 }, (_, i) => (
        <rect key={i} x={4 + (i % 8) * 7} y={2 + Math.floor(i / 8) * 5} width="4" height="2.5" stroke="none"
          fill={i < 5 || (i > 25 && i < 31) || i > 51 ? accent : "currentColor"} opacity={i < 5 || (i > 25 && i < 31) || i > 51 ? 1 : .24} />
      ))}</>;
    case "clock.digital":
      return <>
        <path d="M4 5h14m2 0h6M4 31h52" opacity=".4" />
        <path d="M3 18h10m3 0h10m8 0h10m3 0h10M30 13v3m0 4v3" strokeWidth="3.5" stroke={accent} />
      </>;
    case "weather.now":
      return <>
        <circle cx="35" cy="14" r="8" fill={accent} stroke="none" />
        <path d="M35 0v4m0 20v4M21 14h4m20 0h4M25 4l3 3m14 14 3 3m0-20-3 3" strokeWidth="2" stroke={accent} />
        <path d="M15 30a6 6 0 0 1-1-12 10 10 0 0 1 19 1 6 6 0 0 1 2 11Z" fill="currentColor" />
      </>;
    case "sun.moon":
      return <>
        <path d="M4 27h52M8 27a22 22 0 0 1 44 0" strokeDasharray="2 2" opacity=".65" />
        <path d="M8 27A22 22 0 0 1 38 6.5" stroke={accent} strokeWidth="3" />
        <circle cx="38" cy="6.5" r="4.5" stroke="none" fill={accent} />
      </>;
    case "aircraft":
      return <>
        <g stroke={accent} opacity=".4" strokeWidth=".65">
          <circle cx="30" cy="18" r="16" /><circle cx="30" cy="18" r="10" />
          <path d="M0 18h60M30 0v36M8 34 52 2M8 2l44 32" />
        </g>
        <path d="M1 34Q14 34 26 23" strokeDasharray="2 2" stroke={accent} />
        <path transform="rotate(38 30 18)" d="M29 7q1-5 2 0l.7 8 10 6v2l-10-3-.5 7 3 2v1.5L30 30l-4 .5V29l3-2-.6-7-10 3v-2l10-6Z" fill="currentColor" stroke="none" />
      </>;
    case "satellite.passes":
      return <>
        <path d="M0 35Q30 14 60 35M3 27Q22-7 57 10" strokeDasharray="3 2" stroke={accent} />
        <g transform="rotate(-32 30 14)">
          <path d="M10 9h12v10H10zM38 9h12v10H38zM10 14h40M16 9v10m28-10v10" stroke={accent} />
          <path d="M26 7h8v14h-8z" fill="currentColor" />
        </g>
      </>;
    case "f1":
      return <>
        <path d="M1 9h24l12-5q4-2 5 1l-5 7q-1 3 2 3l14-1q6 0 4 5l-6 11q-2 4-6 2L24 20l-7 4-9-1 4-6-9-4Z" strokeWidth="2.5" stroke={accent} />
        <path d="M4 4h14M6 6v6" />
      </>;
    case "hf.bands":
    case "tiles.grid":
      return <>{Array.from({ length: 20 }, (_, i) => (
        <rect key={i} x={2 + (i % 5) * 11.5} y={3 + Math.floor(i / 5) * 8} width="9" height="5" fill={accent} opacity={[1, .5, .25, .7, .3, .8, .6][i % 7]} stroke="none" />
      ))}</>;
    case "weather.days":
    case "weather.hourly":
      return <>
        <path d="M0 30h60M0 20h60M0 10h60" opacity=".24" strokeDasharray="2 2" />
        <path d="M0 23 8 20 14 21 24 11 33 7 41 13 47 13 59 22" stroke={accent} strokeWidth="2.5" />
        <path d="M2 34h56" strokeDasharray="1 6" strokeWidth="4" />
      </>;
    case "timer":
      return <>
        <circle cx="30" cy="18" r="14" opacity=".3" strokeWidth="3" />
        <path d="M30 4a14 14 0 1 1-14 14" stroke={accent} strokeWidth="3" />
        <path d="M30 9v9l7 3" />
      </>;
    default:
      return <>{[5, 13, 21, 29].map((y, i) => (
        <g key={y} transform={`translate(3 ${y})`} strokeWidth="3">
          <path d="M0 0h9m33 0h11" stroke={accent} />
          <path d={`M14 0h${i % 2 ? 17 : 23}`} opacity=".7" />
        </g>
      ))}</>;
  }
}
