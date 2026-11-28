import { describe, expect, it } from "vitest";
import { brightnessFactor, brightnessLut, decodeFrame, IDENTITY_LUT } from "./frame";

describe("decodeFrame", () => {
  it("expands RGB888 to opaque RGBA, row-major, without altering values", () => {
    const rgb = Uint8Array.from([255, 0, 0, 0, 255, 0, 0, 0, 255, 1, 2, 3]);
    const out = new Uint8ClampedArray(16);
    decodeFrame(rgb, IDENTITY_LUT, out);
    expect([...out]).toEqual([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 1, 2, 3, 255]);
  });

  it("applies the brightness lookup table to every colour channel but not alpha", () => {
    const out = new Uint8ClampedArray(4);
    decodeFrame(Uint8Array.from([200, 100, 51]), brightnessLut(0.5), out);
    expect([...out]).toEqual([100, 50, 26, 255]);
  });

  it("rejects mismatched buffer sizes", () => {
    expect(() => {
      decodeFrame(new Uint8Array(6), IDENTITY_LUT, new Uint8ClampedArray(4));
    }).toThrow(RangeError);
    expect(() => {
      decodeFrame(new Uint8Array(5), IDENTITY_LUT, new Uint8ClampedArray(4));
    }).toThrow(RangeError);
  });

  it("decodes a full 128×64 frame", () => {
    const rgb = new Uint8Array(128 * 64 * 3).fill(7);
    const out = new Uint8ClampedArray(128 * 64 * 4);
    decodeFrame(rgb, IDENTITY_LUT, out);
    expect(out[out.length - 2]).toBe(7);
    expect(out[out.length - 1]).toBe(255);
  });
});

describe("brightness", () => {
  it("multiplies server and local percentages", () => {
    expect(brightnessFactor(100, 100)).toBe(1);
    expect(brightnessFactor(50, 80)).toBeCloseTo(0.4);
  });

  it("clamps out-of-range percentages", () => {
    expect(brightnessFactor(150, -10)).toBe(0);
    expect(brightnessFactor(150, 100)).toBe(1);
  });

  it("builds an identity table at full brightness and a black one at zero", () => {
    expect([...brightnessLut(1)]).toEqual(Array.from({ length: 256 }, (_, i) => i));
    expect(brightnessLut(0).every((v) => v === 0)).toBe(true);
  });
});
