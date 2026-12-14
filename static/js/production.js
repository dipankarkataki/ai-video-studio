// How finished videos were made, and whether that is improving. A figure needs enough videos before it says anything.
let PROD = null;

function productionCard() {
  return `<div id="prodBox">${productionBody()}</div>`;
}

const prodValue = (key, x) => x == null ? "-" : key === "usd_per_minute" ? money(x) : key === "redraw_rate" ? `${Math.round(x * 100)}%` : key === "avg_pct" ? `${Math.round(x)}%` : String(x);
const PROD_PILL = { better: "ok", worse: "bad", "no clear change": "", "not enough data": "wait" };

function productionBody() {
  if (!PROD) return "";
  return `<div class="card"><h3>🏭 How your videos are made</h3>
    <div class="meta">${PROD.count} finished video${PROD.count === 1 ? "" : "s"}. The later ones are compared with the earlier ones; under ${PROD.claims[0]?.needed || 5} videos nothing is concluded.</div>
    ${PROD.claims.map((c) => `<div class="row prod-row"><span class="grow">${esc(c.label)} <span class="meta">${c.videos} video${c.videos === 1 ? "" : "s"}</span></span>
      ${c.state === "not enough data" ? "" : `<span class="meta">${prodValue(c.key, c.earlier)} → ${prodValue(c.key, c.later)} (last ${c.later_videos})</span>`}
      <span class="pill ${PROD_PILL[c.state]}">${esc(c.state)}</span></div>`).join("")}
    ${PROD.videos.length ? `<details><summary class="meta">Each video</summary>${PROD.videos.slice().reverse().map((v) => `<div class="prod-video"><a href="#p/${esc(v.slug)}">${esc(v.title || v.slug)}</a>
      <div class="meta">${v.minutes} min · ${v.shots} pictures, ${v.redrawn} redrawn, ${v.passed}/${v.inspected} passed inspection · ${money(v.usd)}${v.usd_uncertain ? ` (${money(v.usd_uncertain)} uncertain)` : ""} · ${v.hours ?? "-"} h${v.approved_by ? ` · approved by ${esc(v.approved_by)}` : ""}${v.avg_pct != null ? ` · ${Math.round(v.avg_pct)}% watched, ${v.views} views` : " · no YouTube figures"}</div></div>`).join("")}</details>` : ""}</div>`;
}

async function loadProduction() {
  if (!$("#prodBox")) return;
  try { PROD = await api("GET", "/api/production"); } catch (e) { return; }
  const box = $("#prodBox");
  if (box) box.innerHTML = productionBody();
}
