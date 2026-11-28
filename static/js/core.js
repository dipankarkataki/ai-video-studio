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
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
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
  if (!res.ok) {
    const d = json.detail;
    const msg = Array.isArray(d)   // validation errors → readable text
      ? d.map((e) => `${(e.loc || []).filter((x) => x !== "body").join(" › ")}: ${e.msg}`).join("; ")
      : d;
    throw new Error(msg || res.statusText);
  }
  return json;
}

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

