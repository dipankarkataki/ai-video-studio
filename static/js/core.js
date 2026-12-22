// Shared helpers: API calls, DOM shortcuts, escaping, toasts, busy actions.
// Hindi Video Studio - single-page UI (no build step)
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
// a video can mix genres: "horror+mystery" (the first is the main genre - pace, narrator, research default)
const genreIds = (id) => [...new Set(String(id || "").split("+").filter((x) => (SYS.genres || []).some((g) => g.id === x)))];
function genreInfo(id) {
  const ids = genreIds(id);
  const all = ids.map((x) => SYS.genres.find((g) => g.id === x));
  const m = all[0] || SYS.genres[0];
  return { ...m, id: ids.join("+") || m.id, main: m.id, mix: ids, label: all.length > 1 ? all.map((g) => g.label).join(" + ") : m.label };
}
// A link from an AI reply or a web page: only an ordinary web address or a place in this app - never "javascript:".
const safeUrl = (u) => /^\s*(https?:\/\/|#|\/(?!\/))/i.test(String(u ?? "")) ? String(u).trim() : "#";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// HTML templates that escape by default: html`<b>${title}</b>` escapes every value (a list's items each), so text from
// the web, YouTube or a model can never become markup. raw(s) marks HTML that is already safe, and what html`` returns
// is such HTML, so templates nest. Use it for new templates: tests/test_html_escaping.py counts the ones that don't.
class RawHTML { constructor(s) { this.s = String(s); } toString() { return this.s; } }
const raw = (s) => (s instanceof RawHTML ? s : new RawHTML(s ?? ""));
const htmlPart = (v) => (v instanceof RawHTML ? v.s : Array.isArray(v) ? v.map(htmlPart).join("") : esc(v));
function html(strings, ...values) {
  return raw(strings.reduce((out, s, i) => out + htmlPart(values[i - 1]) + s));
}
const STAGES = [
  ["research", "1 · Research"],
  ["script", "2 · Script"],
  ["voice", "3 · Voice"],
  ["test_image", "4 · Test image"],
  ["images", "5 · All images"],
  ["test_video", "6 · Test video"],
  ["clips", "7 · All clips"],
  ["review", "8 · Final review"],
  ["done", "9 · Done"],
];
const STAGE_INDEX = Object.fromEntries(STAGES.map(([k], i) => [k, i]));

let SYS = null;
let current = null;      // slug
let data = null;         // project json
let lastSig = "";
let pollTimer = null;

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await res.json().catch(() => ({}));
  if (res.status === 409 && json.confirm && !path.includes(`${json.confirm}=`)) {    // approved work: ask, then send your yes
    if (confirm(json.detail)) return api(method, `${path}${path.includes("?") ? "&" : "?"}${json.confirm}=true`, body);
    throw new Error("Nothing was replaced.");
  }
  if (!res.ok) {
    const d = json.detail;
    const msg = Array.isArray(d)   // validation errors → readable text
      ? d.map((e) => `${(e.loc || []).filter((x) => x !== "body").join(" › ")}: ${e.msg}`).join("; ")
      : d;
    throw new Error(msg || res.statusText);
  }
  return json;
}

// Errors the page hits are reported to the studio itself (this computer only) so the Studio Doctor can point out
// what breaks on screen. At most 20 reports per page load, each distinct error once.
const _reported = new Set();
function reportError(kind, message, where) {
  const key = `${kind}|${message}|${where}`;
  if (_reported.has(key) || _reported.size >= 20) return;
  _reported.add(key);
  fetch("/api/telemetry/error", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind, message: String(message).slice(0, 300), where: String(where || "").slice(0, 200), page: location.hash.split("/")[0] || "#" }) })
    .catch(() => {});
}
window.addEventListener("error", (e) => reportError("js", e.message, `${(e.filename || "").split("/").pop()}:${e.lineno}`));
window.addEventListener("unhandledrejection", (e) => reportError("promise", e.reason?.message || e.reason, (e.reason?.stack || "").split("\n")[1] || ""));

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), 3500);
}

async function act(fn, okMsg) {
  try {
    const r = await fn();
    if (okMsg) toast(okMsg);
    await refresh(true);
    return r;
  } catch (e) {
    toast("⚠️ " + e.message);
  }
}

const file = (p) => `/files/${encodeURIComponent(data.slug)}/${esc(p)}`;
const money = (x) => `$${Number(x).toFixed(2)}`;


// On phones a table row is shown as a block, so each cell needs its column's name. One place for every table.
function labelTableCells(root) {
  for (const table of root.querySelectorAll("table.tbl, table.grid")) {
    const heads = [...(table.querySelector("tr:has(> th)")?.children || [])].map((th) => th.textContent.trim());
    if (!heads.length) continue;
    for (const tr of table.querySelectorAll("tr")) {
      [...tr.children].forEach((td, i) => {
        if (td.tagName === "TD" && i > 0 && td.colSpan === 1 && heads[i] && !td.dataset.label) td.dataset.label = heads[i];
      });
    }
  }
}
// Only where the labels show (the width at which responsive.css turns table rows into blocks), only when what was added
// holds a table part, and once per burst of changes: toasts, chat streaming and progress ticks change the page constantly.
const NARROW_TABLES = window.matchMedia("(max-width: 1100px)");
const TABLE_PARTS = new Set(["TABLE", "THEAD", "TBODY", "TFOOT", "TR", "TD", "TH"]);
let labelsQueued = false;
function queueTableLabels() {
  if (labelsQueued) return;
  labelsQueued = true;
  setTimeout(() => { labelsQueued = false; labelTableCells(document.body); }, 0);
}
new MutationObserver((mutations) => {
  if (!NARROW_TABLES.matches) return;
  for (const m of mutations) {
    for (const n of m.addedNodes) {
      if (n.nodeType === 1 && (TABLE_PARTS.has(n.tagName) || n.querySelector("table"))) return queueTableLabels();
    }
  }
}).observe(document.documentElement, { childList: true, subtree: true });
NARROW_TABLES.addEventListener("change", (e) => { if (e.matches) queueTableLabels(); });    // the window was made narrow
if (NARROW_TABLES.matches) queueTableLabels();

// Background refreshes rest while the tab is hidden (no requests, no disk scans on the studio, no battery) and catch up
// the moment it is shown again.
function everyVisible(fn, ms) {
  setInterval(() => { if (!document.hidden) fn(); }, ms);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) fn(); });
}

// On a phone the keyboard's Enter makes a new line and the Send button sends (all of BHIM's message boxes).
const TOUCH = window.matchMedia("(pointer: coarse)").matches;
