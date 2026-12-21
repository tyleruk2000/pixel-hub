import { describe, expect, it } from "vitest";
import type { PanelSettings } from "../api/types";
import { applyPreset, driverTone, matchingPreset, panelError, panelSize, PRESETS, restartSummary } from "./panel";

const BASE: PanelSettings = {
  enabled: true,
  hardware_mapping: "adafruit-hat",
  rows: 64,
  cols: 64,
  chain_length: 2,
  parallel: 1,
  gpio_slowdown: 2,
  panel_type: "",
  row_address_type: 0,
  multiplexing: 0,
  pwm_bits: 11,
  pwm_lsb_nanoseconds: 130,
  led_rgb_sequence: "RGB",
  disable_hardware_pulsing: false,
  colour: { red: 90, green: 100, blue: 80, gamma: 1.2 },
};

describe("panel presets", () => {
  it("the reference build is the server's default layout", () => {
    expect(matchingPreset(BASE)?.id).toBe("reference");
    expect(panelSize(BASE)).toEqual({ width: 128, height: 64 });
  });

  it("applying a preset keeps on/off and colour correction", () => {
    const single = PRESETS.find((p) => p.id === "single-64x32");
    if (!single) throw new Error("missing preset");
    const applied = applyPreset({ ...BASE, enabled: false }, single);
    expect(applied.enabled).toBe(false);
    expect(applied.colour).toEqual(BASE.colour);
    expect(panelSize(applied)).toEqual({ width: 64, height: 32 });
    expect(matchingPreset(applied)?.id).toBe("single-64x32");
    expect(matchingPreset({ ...applied, gpio_slowdown: 4 })).toBeNull();
  });

  it("every preset is valid", () => {
    for (const preset of PRESETS) expect(panelError(applyPreset(BASE, preset))).toBeNull();
  });
});

describe("panelError", () => {
  it.each([
    [{ rows: 63 }, "even"],
    [{ rows: 4 }, "Panel rows"],
    [{ cols: 8 }, "Panel columns"],
    [{ chain_length: 1.5 }, "Chained panels"],
    [{ parallel: 2 }, "drives 1 chain;"],
    [{ cols: 256, chain_length: 3 }, "768×64 is too large"],
    [{ pwm_lsb_nanoseconds: 10 }, "PWM LSB"],
  ] as const)("%o", (change, message) => {
    expect(panelError({ ...BASE, ...change })).toContain(message);
  });

  it("direct wiring allows three parallel chains", () => {
    expect(panelError({ ...BASE, hardware_mapping: "regular", parallel: 3 })).toBeNull();
    expect(panelSize({ ...BASE, parallel: 3 })).toEqual({ width: 128, height: 192 });
  });
});

describe("labels", () => {
  it("names restart reasons in words", () => {
    expect(restartSummary(["gpio_slowdown", "pwm_bits", "enabled", "new_thing"])).toBe("GPIO slowdown, PWM bits, output switched on, new thing");
  });

  it("maps driver states to status tones", () => {
    expect([driverTone("running"), driverTone("disabled"), driverTone("not_installed"), driverTone("error")]).toEqual(["ok", "off", "degraded", "failed"]);
  });
});
