import { describe, expect, it } from "vitest";
import { restoreSummary } from "./backup";

describe("restore summary", () => {
  it("names restored, skipped and unchanged parts and passes notes on", () => {
    const summary = restoreSummary({
      restored_apps: ["clock", "timers"],
      skipped_apps: ["someplugin"],
      restored_sections: ["mqtt", "tls"],
      unchanged_sections: [],
      notes: ["Set the MQTT broker password again"],
    });
    expect(summary.text).toBe("Restored settings for 2 app(s) and MQTT, HTTPS. Skipped (not installed): someplugin.");
    expect(summary.notes).toEqual(["Set the MQTT broker password again"]);
  });

  it("says which sections an older backup left alone", () => {
    const summary = restoreSummary({ restored_apps: [], skipped_apps: [], unchanged_sections: ["mqtt", "network"] });
    expect(summary.text).toContain("left as they were: MQTT, network.");
    expect(summary.notes).toEqual([]);
  });
});
