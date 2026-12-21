/** Run after the production build. The wheel gate follows the link in index.html. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

interface Notice {
  name: string;
  version: string;
  identifier: string;
  text: string;
}

const output = "../src/pixelhub/web/static/";

await test("the served frontend includes the complete runtime licence texts", () => {
  const index = readFileSync(output + "index.html", "utf8");
  assert.match(index, /href="\/third-party-licenses.json"/);
  const notices = JSON.parse(readFileSync(output + "third-party-licenses.json", "utf8")) as Notice[];
  for (const name of ["react", "react-dom", "scheduler"]) {
    const source = readFileSync("node_modules/" + name + "/LICENSE", "utf8");
    const bundled = notices.find((item) => item.name === name);
    assert.ok(bundled, name);
    assert.equal(bundled.identifier, "MIT");
    assert.equal(bundled.text, source.trim());
  }
});
