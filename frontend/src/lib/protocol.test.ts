import { describe, expect, it } from "vitest";
import { displaySocketUrl, frameByteLength, parseHello } from "./protocol";

const hello = { type: "hello", protocol: 1, width: 128, height: 64, app: "clock", brightness: 100 };

describe("parseHello", () => {
  it("accepts the documented hello", () => {
    expect(parseHello(JSON.stringify(hello))).toEqual(hello);
  });

  it("rejects non-hello messages, other protocol versions and bad geometry", () => {
    expect(parseHello("not json")).toBeNull();
    expect(parseHello("null")).toBeNull();
    expect(parseHello(JSON.stringify({ ...hello, type: "frame" }))).toBeNull();
    expect(parseHello(JSON.stringify({ ...hello, protocol: 2 }))).toBeNull();
    expect(parseHello(JSON.stringify({ ...hello, width: 0 }))).toBeNull();
    expect(parseHello(JSON.stringify({ ...hello, height: 1.5 }))).toBeNull();
    expect(parseHello(JSON.stringify({ ...hello, width: "128" }))).toBeNull();
  });

  it("defaults or clamps optional fields", () => {
    expect(parseHello(JSON.stringify({ ...hello, brightness: undefined, app: undefined }))).toMatchObject({
      brightness: 100,
      app: "",
    });
    expect(parseHello(JSON.stringify({ ...hello, brightness: 140 }))?.brightness).toBe(100);
  });
});

describe("frameByteLength", () => {
  it("is width × height × 3", () => {
    expect(frameByteLength({ width: 128, height: 64 })).toBe(24_576);
  });
});

describe("displaySocketUrl", () => {
  it("uses the page origin and the matching scheme", () => {
    expect(displaySocketUrl({ protocol: "http:", host: "pi.local:8080" }, {})).toBe("ws://pi.local:8080/ws/display");
    expect(displaySocketUrl({ protocol: "https:", host: "pi.local" }, {})).toBe("wss://pi.local/ws/display");
  });

  it("adds app and preview size when given", () => {
    expect(displaySocketUrl({ protocol: "http:", host: "h" }, { app: "testpattern", width: 64, height: 32 })).toBe(
      "ws://h/ws/display?app=testpattern&w=64&h=32",
    );
  });

  it("marks management UI previews as monitors", () => {
    expect(displaySocketUrl({ protocol: "http:", host: "h" }, { monitor: true })).toBe("ws://h/ws/display?monitor=1");
  });
});
