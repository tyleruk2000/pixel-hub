import type { ReactNode } from "react";
import { stepZoom } from "../lib/layout";
import type { DisplayOptions } from "../lib/options";
import { PanelButton, PanelGroup } from "./panel";

export interface ControlBarProps {
  readonly options: DisplayOptions;
  readonly onChange: (patch: Partial<DisplayOptions>) => void;
  /** Effective CSS pixels per LED. */
  readonly cssZoom: number;
  readonly fullscreen: { readonly active: boolean; readonly toggle: () => void } | null;
  readonly onScreenshot: () => void;
  /** `null` while there is no frame to export. */
  readonly onRawScreenshot: (() => void) | null;
  readonly visible: boolean;
  readonly hold: (held: boolean) => void;
  /** Link readout shown at the left end of the bar. */
  readonly status: ReactNode;
}

function formatZoom(cssZoom: number): string {
  return `×${Number.isInteger(cssZoom) ? cssZoom : cssZoom.toFixed(1)}`;
}

/** The auto-hiding control strip of the display page. */
export function ControlBar(props: ControlBarProps) {
  const { options, onChange, cssZoom, fullscreen, onScreenshot, onRawScreenshot, visible, hold, status } = props;
  const fit = options.zoom === "fit";

  return (
    <div
      aria-label="Display controls"
      role="toolbar"
      onPointerEnter={() => {
        hold(true);
      }}
      onPointerLeave={() => {
        hold(false);
      }}
      onFocus={() => {
        hold(true);
      }}
      onBlur={() => {
        hold(false);
      }}
      className={`surface fixed inset-x-3 bottom-3 mx-auto flex w-fit max-w-[calc(100%-1.5rem)] flex-wrap items-end gap-x-5 gap-y-3 rounded-sm bg-panel-900/95 px-4 py-3 transition-[opacity,translate] duration-300 ${
        visible ? "translate-y-0 opacity-100" : "pointer-events-none translate-y-2 opacity-0"
      }`}
    >
      <div className="flex h-8 items-center pr-1">{status}</div>

      <PanelGroup label="Zoom">
        <PanelButton
          pressed={fit}
          onClick={() => {
            onChange({ zoom: "fit" });
          }}
          title="Largest whole-pixel zoom that fits (0)"
        >
          Fit
        </PanelButton>
        <PanelButton
          aria-label="Zoom out"
          title="Zoom out (−)"
          disabled={cssZoom <= 1}
          onClick={() => {
            onChange({ zoom: stepZoom(cssZoom, -1) });
          }}
        >
          −
        </PanelButton>
        <output aria-label="Current zoom" className="w-12 text-center font-mono text-xs text-ink tabular-nums">
          {formatZoom(cssZoom)}
        </output>
        <PanelButton
          aria-label="Zoom in"
          title="Zoom in (+)"
          onClick={() => {
            onChange({ zoom: stepZoom(cssZoom, 1) });
          }}
        >
          +
        </PanelButton>
      </PanelGroup>

      <PanelGroup label="LED">
        <PanelButton
          pressed={options.led === "square"}
          onClick={() => {
            onChange({ led: "square" });
          }}
        >
          Square
        </PanelButton>
        <PanelButton
          pressed={options.led === "round"}
          onClick={() => {
            onChange({ led: "round" });
          }}
        >
          Round
        </PanelButton>
      </PanelGroup>

      <PanelGroup label="Optics">
        <PanelButton
          pressed={options.gap}
          title="Dark gap between LEDs"
          onClick={() => {
            onChange({ gap: !options.gap });
          }}
        >
          Pitch
        </PanelButton>
        <PanelButton
          pressed={options.glow}
          onClick={() => {
            onChange({ glow: !options.glow });
          }}
        >
          Glow
        </PanelButton>
        <PanelButton
          pressed={options.grid}
          title="Mark 64-pixel panel boundaries (G)"
          onClick={() => {
            onChange({ grid: !options.grid });
          }}
        >
          Grid
        </PanelButton>
      </PanelGroup>

      <PanelGroup label="Brightness">
        <input
          type="range"
          min={0}
          max={100}
          step={5}
          value={options.brightness}
          aria-label="Preview brightness"
          aria-valuetext={`${options.brightness} percent`}
          onChange={(event) => {
            onChange({ brightness: Number(event.target.value) });
          }}
          className="h-8 w-28 cursor-pointer accent-amber"
        />
        <output className="w-10 text-right font-mono text-xs text-ink tabular-nums">{options.brightness}%</output>
      </PanelGroup>

      <PanelGroup label="Capture">
        <PanelButton onClick={onScreenshot} title="Save PNG as displayed (S)">
          PNG
        </PanelButton>
        <PanelButton
          onClick={onRawScreenshot ?? undefined}
          disabled={!onRawScreenshot}
          title="Save the raw framebuffer, one pixel per LED"
        >
          Raw
        </PanelButton>
      </PanelGroup>

      {fullscreen && (
        <PanelGroup label="View">
          <PanelButton pressed={fullscreen.active} onClick={fullscreen.toggle} title="Toggle fullscreen (F)">
            Fullscreen
          </PanelButton>
        </PanelGroup>
      )}
    </div>
  );
}
