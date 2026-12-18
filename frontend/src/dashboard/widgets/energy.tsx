import { isObj } from "../adapters";
import type { WidgetProps } from "./context";
import "./energy.css";

function reading(value: unknown, signed = false) {
  return typeof value === "number" && Number.isFinite(value) && (signed || value >= 0) ? value : null;
}

function watts(value: number | null) {
  if (value === null) return "--";
  const n = Math.abs(value);
  if (n > 0 && n < 1) return "<1 W";
  if (n < 1000) return String(Math.round(n)) + " W";
  if (n >= 1e9) return ">999 MW";
  const unit = n >= 1e6 ? "MW" : "kW";
  return String(Number((n / (unit === "MW" ? 1e6 : 1e3)).toFixed(2))) + " " + unit;
}

/** The bus sits between the left and right columns. A zero reading has no arrow. */
export function EnergyFlow({ state, meta }: WidgetProps) {
  if (!isObj(state)) return <p className="w-empty">Waiting for energy readings</p>;
  const grid = reading(state.grid_w, true);
  const battery = reading(state.battery_w, true);
  const soc = reading(state.battery_percent);
  const charge = soc !== null && soc <= 100 ? String(Math.round(soc)) + "%" : "--";
  const ports = [
    { name: "Solar", watts: reading(state.solar_w), detail: "Generation", intoBus: true },
    { name: "Load", watts: reading(state.load_w), detail: "Consumption", intoBus: false },
    { name: "Grid", watts: grid, detail: !grid ? "Grid power" : grid > 0 ? "Import" : "Export", intoBus: (grid ?? 0) > 0 },
    { name: "Battery", watts: battery, detail: !battery ? "Power" : battery > 0 ? "Charging" : "Discharging", intoBus: (battery ?? 0) < 0 },
  ];
  return <div className="w-energy">
    {state.simulated === true && !meta?.simulated && <span className="chip" data-tone="sim">SIM</span>}
    {ports.map((port, index) => {
      const right = index % 2 === 1;
      return <div className="w-energy-port" key={port.name} data-port={port.name}>
        <span>{port.name}{index === 3 && " " + charge}</span>
        <strong>{watts(port.watts)}</strong>
        <small>{port.detail}</small>
        <svg aria-hidden="true" viewBox="0 0 48 20" preserveAspectRatio="none"
          data-direction={port.watts ? (port.intoBus ? "supply" : "draw") : undefined}>
          <path d="M0 10H48" stroke="currentColor" strokeWidth="2" />
          {port.watts ? <path d={port.intoBus === right ? "M17 10L31 2V18Z" : "M31 10L17 2V18Z"} fill="currentColor" /> : null}
        </svg>
      </div>;
    })}
  </div>;
}
