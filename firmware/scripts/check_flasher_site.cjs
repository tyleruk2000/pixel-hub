// Smoke-test the assembled flasher site in Chromium (Playwright).
//   node firmware/scripts/check_flasher_site.cjs [siteDir] [screenshotDir]
// Serves siteDir on http://localhost (a secure context) with Python's
// http.server and checks: cards rendered from boards.json, every manifest is
// valid JSON pointing at an existing merged image, the install buttons are
// active in a Web Serial browser, and the unsupported / not-secure paths show
// their messages. It cannot flash anything (no serial device).
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");
const { chromium } = require(require.resolve("playwright", {
  paths: [__dirname, path.resolve(__dirname, "../../frontend")],
}));

const site = path.resolve(process.argv[2] || path.join(__dirname, "..", "dist", "flasher"));
const shots = path.resolve(process.argv[3] || path.join(site, "..", "flasher-screenshots"));
const port = 8700 + Math.floor(Math.random() * 200);
const base = `http://localhost:${port}/`;
let failures = 0;
const check = (ok, msg) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${msg}`);
  if (!ok) failures += 1;
};

async function waitForServer() {
  for (let i = 0; i < 50; i++) {
    try {
      const r = await fetch(base);
      if (r.ok) return;
    } catch (_) {}
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("http.server did not start");
}

(async () => {
  fs.mkdirSync(shots, { recursive: true });
  const server = spawn("python3", ["-m", "http.server", String(port), "--bind", "127.0.0.1", "--directory", site], {
    stdio: "ignore",
  });
  try {
    await waitForServer();
    const boards = JSON.parse(fs.readFileSync(path.join(site, "boards.json"), "utf8")).boards;
    const installable = boards.filter((b) => b.manifest);
    const browser = await chromium.launch();

    // 1. Normal path (Chromium has Web Serial; localhost is a secure context).
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    await page.goto(base);
    await page.waitForSelector(".card");
    const cards = await page.$$eval(".card", (cs) => cs.map((c) => c.dataset.board));
    check(cards.length === boards.length, `one card per catalogue board (${cards.length}/${boards.length})`);
    const incorrect = await page.$$eval(".card", (cards) => cards
      .filter((card) => card.querySelector("esp-web-install-button") && ["planned", "unsupported"].includes(card.querySelector(".badge")?.textContent))
      .map((card) => card.dataset.board));
    check(!incorrect.length, `installable cards have supported catalogue status (${incorrect.join(", ") || "all"})`);
    const amoled = page.locator('[data-board="lilygo-t-display-s3-amoled"]');
    const revisions = await amoled.locator(".warn").allTextContents();
    check(revisions.some((warning) => warning.includes("V2.0")), "LilyGO shows the supported AMOLED board revision");
    const matrixPortal = page.locator('[data-board="adafruit-matrixportal-s3"]');
    check(await matrixPortal.locator(".badge").textContent() === "experimental", "MatrixPortal S3 has experimental status");
    const cautions = await matrixPortal.locator(".warn").allTextContents();
    check(cautions.some((warning) => warning.includes("UF2 bootloader")), "MatrixPortal S3 explains the bootloader change");
    check(cautions.some((warning) => warning.includes("Wi-Fi radio")), "MatrixPortal S3 explains the Wi-Fi risk");
    const buttons = await page.$$eval("esp-web-install-button", (bs) => bs.map((b) => b.getAttribute("manifest")));
    check(buttons.length === installable.length, `install buttons for built boards (${buttons.length})`);
    const supported = await page.$$eval("esp-web-install-button", (bs) => bs.every((b) => b.hasAttribute("install-supported")));
    check(supported, "ESP Web Tools reports the browser as supported (install-supported)");
    const banner = await page.isVisible("#status-banner");
    check(!banner, "no browser warning in a supported browser");
    const fw = await page.textContent("#fw-version");
    check(/^\d+\.\d+\.\d+/.test(fw), `firmware version shown (${fw})`);
    for (const m of new Set(buttons)) {
      const r = await page.request.get(base + m);
      let manifest = null;
      try {
        manifest = JSON.parse(await r.text());
      } catch (_) {}
      check(r.ok() && manifest && Array.isArray(manifest.builds), `${m}: valid JSON manifest`);
      if (!manifest) continue;
      const part = manifest.builds[0].parts[0];
      const url = new URL(part.path, base + m).toString();
      const bin = await page.request.get(url);
      const size = (await bin.body()).length;
      check(
        manifest.builds[0].chipFamily === "ESP32-S3" && part.offset === 0 && bin.ok() && size > 500000,
        `${m}: ESP32-S3 image at offset 0 exists (${size} bytes)`,
      );
    }
    const s5 = await page.textContent('[data-board="elecrow-crowpanel-50-hmi"]');
    check(/ESP32-S3/.test(s5) && /LX6/.test(s5), "5\" HMI card warns to check for ESP32-S3 (listing says LX6)");
    const hub = await page.textContent('[data-board="waveshare-esp32-s3-rgb-matrix"]');
    check(/own 5 V supply/.test(hub), "HUB75 card carries the panel power warning");
    check(errors.length === 0, `no page errors (${errors.join(" | ")})`);
    await page.screenshot({ path: path.join(shots, "desktop.png"), fullPage: true });

    // 2. Phone width.
    const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    await phone.goto(base);
    await phone.waitForSelector(".card");
    const overflow = await phone.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check(overflow <= 0, `no horizontal scroll at 390 px (overflow ${overflow})`);
    await phone.screenshot({ path: path.join(shots, "mobile-390.png"), fullPage: true });

    // 3. Browser without Web Serial / WebUSB (e.g. Safari, Firefox).
    const ctx = await browser.newContext();
    await ctx.addInitScript(() => {
      delete Navigator.prototype.serial;
      delete Navigator.prototype.usb;
    });
    const nos = await ctx.newPage();
    await nos.goto(base);
    await nos.waitForSelector(".card");
    const text = await nos.textContent("#status-banner");
    check((await nos.isVisible("#status-banner")) && /Chrome or Edge/.test(text), "unsupported browser: banner shown");
    check((await nos.$$("esp-web-install-button")).length === 0, "unsupported browser: no install buttons");
    await nos.screenshot({ path: path.join(shots, "unsupported.png") });

    // 4. Not a secure context (plain http on a LAN address).
    const ctx2 = await browser.newContext();
    await ctx2.addInitScript(() => Object.defineProperty(window, "isSecureContext", { get: () => false }));
    const ins = await ctx2.newPage();
    await ins.goto(base);
    await ins.waitForSelector(".card");
    check(/secure context/.test(await ins.textContent("#status-banner")), "non-secure context: banner explains https/localhost");

    await browser.close();
  } finally {
    server.kill();
  }
  console.log(failures ? `${failures} check(s) failed` : "all checks passed");
  console.log(`screenshots: ${shots}`);
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
