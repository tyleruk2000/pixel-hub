// PixelHub flasher page: renders one card per board from boards.json, which
// build_flasher_site.py generates from hardware/catalogue/*.yaml. Data is
// inserted with textContent only.

const el = (tag, props = {}, ...children) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else n.setAttribute(k, v);
  }
  for (const c of children) if (c) n.append(c);
  return n;
};

function browserProblem() {
  if (!window.isSecureContext) {
    return "This page is not a secure context. Open it over https:// (or on http://localhost) to install firmware.";
  }
  if (!("serial" in navigator) && !("usb" in navigator)) {
    return "This browser cannot talk to USB serial ports. Use Chrome or Edge on a desktop computer.";
  }
  return null;
}

function spec(rows) {
  const dl = el("dl", { class: "spec" });
  for (const [k, v] of rows) {
    if (!v) continue;
    dl.append(el("dt", { text: k }), el("dd", { text: v }));
  }
  return dl;
}

function installControl(board, problem) {
  const wrap = el("div", { class: "actions" });
  if (!board.manifest) {
    wrap.append(el("span", { class: "unsupported", text: "No firmware build for this board yet." }));
    return wrap;
  }
  if (problem) {
    wrap.append(el("span", { class: "unsupported", text: "Install needs Chrome or Edge over https." }));
  } else {
    const btn = el("esp-web-install-button", { manifest: board.manifest });
    btn.append(
      el("button", { slot: "activate", class: "btn", text: "Install" }),
      el("span", { slot: "unsupported", class: "unsupported", text: "This browser cannot flash boards; use Chrome or Edge on a desktop." }),
      el("span", { slot: "not-allowed", class: "unsupported", text: "Open this page over https:// or on localhost to flash." }),
    );
    wrap.append(btn);
  }
  if (board.binary) {
    wrap.append(el("a", { href: board.binary, download: "", text: "Download image" }));
  }
  return wrap;
}

function card(board, problem) {
  const c = el("article", { class: "card" + (board.manifest ? "" : " planned"), "data-board": board.id });
  const status = el("span", {
    class: "badge " + (board.status === "experimental" ? "badge-amber" : "badge-faint"),
    text: board.status,
  });
  c.append(
    el("div", {}, status),
    el("h3", { text: board.name }),
    el("div", { class: "maker", text: board.manufacturer }),
    spec([
      ["MCU", board.mcu],
      ["Display", board.display],
      ["Transport", board.transport],
      ["USB", board.usb],
      ["Firmware", board.env],
    ]),
  );
  for (const w of board.warnings || []) c.append(el("p", { class: "warn", text: w }));
  if (board.download_mode) {
    const d = el("details", {}, el("summary", { text: "Download mode" }), el("p", { text: board.download_mode }));
    c.append(d);
  }
  c.append(installControl(board, problem));
  return c;
}

async function main() {
  const problem = browserProblem();
  if (problem) {
    const banner = document.getElementById("status-banner");
    document.getElementById("status-text").textContent = problem;
    banner.hidden = false;
  }
  const list = document.getElementById("boards");
  try {
    const res = await fetch("boards.json", { cache: "no-store" });
    if (!res.ok) throw new Error(`boards.json: HTTP ${res.status}`);
    const data = await res.json();
    document.getElementById("fw-version").textContent = data.firmware_version;
    if (data.source_url) document.getElementById("source-link").href = data.source_url;
    const boards = [...data.boards].sort((a, b) => (b.manifest ? 1 : 0) - (a.manifest ? 1 : 0));
    for (const b of boards) list.append(card(b, problem));
  } catch (err) {
    const e = document.getElementById("boards-error");
    e.textContent = `Could not load the board list (${err.message}).`;
    e.hidden = false;
  }
}

main();
