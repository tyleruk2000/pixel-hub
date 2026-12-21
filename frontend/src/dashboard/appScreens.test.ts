import { describe, expect, it } from "vitest";
import { defaultApp, editorName, paletteSpec, widgetSpec } from "./widgets/catalogue";
import { frameRenderSize } from "./adapters";

describe("dashboard app screens", () => {
  it("carries the requested app through placement without changing the generic picker", () => {
    const spec = paletteSpec("app:valley");
    if (!spec) throw new Error("No frame");
    expect(spec.type).toBe("frame");
    expect(spec.defaults).toEqual({ look: "screen" });
    expect(defaultApp(spec, ["weather","valley"])).toBe("valley");
    expect(widgetSpec("frame")?.binding.kind).toBe("any");
    expect(paletteSpec("note")).toBe(widgetSpec("note"));
    expect(paletteSpec("unknown")).toBeUndefined();
  });

  it("shows the app in the editor until the owner sets a title", () => {
    const apps = [{ id: "valley", name: "Tidevale" }];
    const frame = { type: "frame", app: "valley" };
    expect(editorName(frame, apps)).toBe("Tidevale");
    expect(editorName({ ...frame, title: "Islands" }, apps)).toBe("Islands");
    expect(editorName(frame, [])).toBe("valley");
    expect(editorName({ type: "note" }, apps)).toBe("Note");
  });

  it("uses a valid profile for small but visible cells without starting zero-size frames", () => {
    expect(frameRenderSize(38, 28)).toEqual({ w: 128, h: 64 });
    expect(frameRenderSize(0, 80)).toBeNull();
  });
});
