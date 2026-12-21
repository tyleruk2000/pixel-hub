import { describe, expect, it } from "vitest";
import { record, redo, start, undo } from "./history";

describe("undo history", () => {
  it("undoes and redoes", () => {
    let h = record(record(start(1), 2), 3);
    h = undo(h);
    expect(h.present).toBe(2);
    h = redo(h);
    expect(h.present).toBe(3);
    expect(redo(h)).toBe(h);
  });
  it("drops the redo branch on a new edit", () => {
    const h = record(undo(record(start("a"), "b")), "c");
    expect(h.future).toEqual([]);
    expect(undo(h).present).toBe("a");
  });
  it("coalesces edits with the same key", () => {
    const h = record(record(record(start(""), "W", "title"), "Wi", "title"), "Wif", "title");
    expect(undo(h).present).toBe("");
  });
});
