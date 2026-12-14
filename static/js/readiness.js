// The production report on the review step: ready or not, and why.
let READY = { key: null, report: null };

const readyKey = () => JSON.stringify([data.slug, data.stage, data.final?.video, data.final?.stale, data.review?.at, data.speech_check?.at,
  data.job?.state]);

function readinessCard() {
  return `<div id="readyBox">${readinessBody()}</div>`;
}

function readinessBody() {
  const r = READY.report && READY.report.slug === data.slug ? READY.report : null;
  if (!r) return `<div class="card"><div class="meta">Checking the production…</div></div>`;
  const mark = { blocker: "✗", look: "!", ok: "✓" };
  const row = (i) => `<div class="ready-row ${i.state}"><span class="ready-mark">${mark[i.state]}</span><div>
      <b>${esc(i.area)}</b> ${esc(i.title)}${i.tab ? ` · <a href="#p/${esc(data.slug)}/${esc(i.tab)}">open</a>` : ""}
      ${i.details.length ? `<div class="meta">${i.details.map(esc).join("<br>")}</div>` : ""}</div></div>`;
  return `<div class="card"><div class="row" style="flex-wrap:wrap"><h3 style="margin:0">Production report</h3>
      <span class="pill ${r.ready ? (r.look ? "wait" : "ok") : "bad"}">${r.ready ? (r.look ? `Ready, ${r.look} to look at` : "Ready") : `Not ready: ${r.blockers} to fix`}</span></div>
    ${r.items.map(row).join("")}
    <div class="meta" style="margin-top:6px">Advice only: you decide whether to approve.</div></div>`;
}

async function loadReadiness() {
  if (!$("#readyBox")) return;
  const slug = data.slug, key = readyKey();
  if (READY.key === key) return;
  try {
    const report = await api("GET", `/api/projects/${encodeURIComponent(slug)}/readiness`);
    if (data.slug !== slug) return;
    READY = { key, report: { ...report, slug } };
  } catch (e) { return; }
  const box = $("#readyBox");
  if (box) box.innerHTML = readinessBody();
}
