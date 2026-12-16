// Openable insights: every point on the Grow page opens to show its reasoning, the data behind it and its sources.
// Accordions keep the page short; a closed one shows how many items wait inside.

function openDetail(title, html) {
  let m = $("#detailModal");
  if (!m) {
    m = document.createElement("div");
    m.id = "detailModal";
    m.className = "dmodal";
    m.innerHTML = `<div class="dmodal-shade"></div><div class="dmodal-box" role="dialog" aria-modal="true">
      <div class="row dmodal-head"><b id="dmTitle" class="grow"></b><button class="small ghost" id="dmClose" aria-label="Close">✕</button></div>
      <div id="dmBody"></div></div>`;
    document.body.appendChild(m);
    const close = () => { m.hidden = true; };
    $(".dmodal-shade", m).onclick = close;
    $("#dmClose", m).onclick = close;
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  }
  $("#dmTitle").innerHTML = title;
  $("#dmBody").innerHTML = html;
  m.hidden = false;
  return $("#dmBody");
}

function evHtml(ev) {
  // the evidence block: reasoning, the numbers (with their source) and how sure we are
  if (!ev) return `<div class="meta">No evidence recorded (made by an older analysis - run it again for full evidence).</div>`;
  if (typeof ev === "string") return `<div class="ev"><div>${esc(ev)}</div></div>`;
  const conf = { high: "ok", medium: "wait", low: "bad" }[ev.confidence] || "";
  return `<div class="ev"><div class="row"><b>Why</b><span class="pill ${conf}">${esc(ev.confidence || "?")} confidence</span></div>
    <div style="margin:6px 0 10px">${esc(ev.reasoning || "")}</div>
    ${(ev.data || []).length ? `<table class="tbl ev-tbl"><thead><tr><th>Data</th><th>Value</th><th>Source</th></tr></thead><tbody>
      ${ev.data.map((d) => `<tr><td>${esc(d.metric)}</td><td><b>${esc(d.value)}</b></td><td class="meta">${/^https?:/.test(d.source) ? `<a href="${esc(d.source)}" target="_blank" rel="noopener">${esc(cut(d.source, 50))}</a>` : esc(d.source)}</td></tr>`).join("")}
    </tbody></table>` : `<div class="meta">No numbers attached.</div>`}</div>`;
}

function acc(key, title, count, body, extra = "") {
  const open = localStorage.getItem("acc-" + key);
  const isOpen = open === null ? true : open === "1";
  return `<details class="card acc" data-acc="${key}" ${isOpen ? "open" : ""}><summary><span class="acc-title">${title}</span>
      ${count != null ? `<span class="acc-count ${count ? "" : "zero"}" title="${count} waiting">${count}</span>` : ""}<span class="grow"></span>${extra}<span class="acc-caret">▾</span></summary>
    <div class="acc-body">${body}</div></details>`;
}

function bindAccordions() {
  $$("details.acc").forEach((d) => d.addEventListener("toggle", () => localStorage.setItem("acc-" + d.dataset.acc, d.open ? "1" : "0")));
}

// ---------------------------------------------------------------- the three blocks

// an agent is busy only for its own button - the others stay usable (agents run side by side)
const growBusy = (...kinds) => (GROW?.job?.tasks || []).some((t) => kinds.includes(t.kind) && ["queued", "running"].includes(t.state));
const rescanBtn = (id) => `<button class="small" id="${id}" ${growBusy("sync", "analyze") ? "disabled" : ""}
  title="Fresh YouTube data and a fresh analysis (rebuilds Channel health and Fix next)">${growBusy("sync", "analyze") ? "⏳ Scanning…" : "↻ Rescan"}</button>`;

function growHealth2(ins) {
  const h = ins.health;
  if (!h) return acc("health", "🩺 Channel health", null, `<div class="meta">No analysis yet. ${GROW.youtube.connected ? "Click Rescan." : "Connect YouTube, or find stories without it."}</div>`, rescanBtn("healthRescan"));
  const cls = h.score >= 70 ? "ok" : h.score >= 45 ? "wait" : "bad";
  const row = (x, kind, i) => `<div class="fix-row tip ${kind === "w" ? "ok" : "warn"}">
    <button class="tip-btn grow fix-open" data-ins="${kind}${i}"><span class="tip-icon">${kind === "w" ? "✓" : "✕"}</span>
      <span class="grow">${esc(cut(x.insight, 140))}</span><span class="open-hint">why ›</span></button>
    ${kind === "n" ? `<button class="small primary" data-hfix="${i}" title="Open the fix for this and apply it">⚡ Fix</button>` : ""}</div>`;
  return acc("health", `🩺 Channel health <span class="pill ${cls}">${h.score}/100</span>`, (ins.not_working || []).length || null,
    `<div title="${esc(h.summary)}">${esc(cut(h.summary, 260))}</div>
     ${(ins.working || []).slice(0, 3).map((x, i) => row(x, "w", i)).join("")}
     ${(ins.not_working || []).slice(0, 4).map((x, i) => row(x, "n", i)).join("")}
     <div class="meta" style="margin-top:6px">Analysed ${ins.at ? new Date(ins.at * 1000).toLocaleString() : ""} · ${ins.videos_analyzed || 0} videos</div>`,
    `<span class="meta">${{ up: "↗ growing", down: "↘ slowing", flat: "→ steady", new: "new" }[h.trend] || ""}</span> ${rescanBtn("healthRescan")}`);
}

function growNext2(ins) {
  const stories = (GROW.stories || {}).ideas || [];
  const busyJob = growBusy("stories");
  const body = stories.length
    ? stories.map((s) => `<a class="story-row" href="#story/${esc(s.id)}"><div class="grow"><b>${esc(s.title_hinglish || s.title_hi)}</b>
        <div class="meta">${storyBadge(s.crowding?.level)} · ${esc(genreInfo(s.genre).label)}${s.region ? " · 📍 " + esc(s.region) : ""}</div>
        <div class="meta">${esc(cut(s.logline, 140))}</div>${scoreLine(s.opportunity)}</div><span class="story-go">Read the brief ›</span></a>`).join("")
    : `<div class="meta">No researched stories yet.</div>`;
  return acc("next", "🎯 Make next", stories.length, body + `<div class="row" style="margin-top:8px">
    <button class="small ${stories.length ? "" : "primary"}" id="growStories" ${busyJob ? "disabled" : ""}>🔎 ${stories.length ? "Find more" : "Find"} unique stories</button>
    <span class="meta">${GROW.stories?.at ? "found " + new Date(GROW.stories.at * 1000).toLocaleDateString() : "web research + YouTube check"}</span></div>`);
}

function growFix2(ins) {
  const fx = GROW.fixes || [];
  const body = fx.length ? fx.map((f) => `<div class="fix-row tip ${f.priority === "now" ? "warn" : "info"}">
      <button class="tip-btn grow fix-open" data-fix="${esc(f.id)}"><span class="tip-icon">${f.priority === "now" ? "❗" : "💡"}</span><span class="grow"><b>${esc(f.title)}</b>
      <span class="meta" style="display:block">${esc(cut(f.detail, 110))}</span></span><span class="open-hint">open ›</span></button>
      ${f.plan?.auto_fixable ? `<button class="small primary" data-fixnow="${esc(f.id)}" title="Apply it for good: ${f.plan.rules} rule(s) every video follows${f.plan.settings ? `, ${f.plan.settings} setting(s)` : ""}">⚡ Fix</button>`
        : `<button class="small" data-fixcopy="${esc(f.id)}" title="This needs a code change or a person - copy the instructions for Claude Code">📋 Copy</button>`}</div>`).join("")
    : `<div class="meta">Nothing to fix right now 🎉</div>`;
  const done = GROW.fixed_recent || [];
  const exp = (ins.experiments || [])[0];
  return acc("fix", "🛠 Fix next", fx.length, body + (exp ? `<button class="tip info tip-btn" data-exp="0"><span class="tip-icon">🧪</span>
      <span class="grow"><b>Try next:</b> ${esc(cut(exp.idea, 110))}</span><span class="open-hint">why ›</span></button>` : "")
    + (done.length ? `<details class="fixed-list"><summary class="meta">Fixed recently (${done.length})</summary>${done.map((f) => `<div class="row meta">
        <span class="grow">✓ ${esc(cut(f.title, 90))}<br><span>${(f.applied.rules || []).length} rule(s)${Object.keys(f.applied.settings || {}).length ? ", " + Object.entries(f.applied.settings).map(([k, [a, b]]) => `${k} ${a} → ${b}`).join(", ") : ""} · ${new Date(f.applied.at * 1000).toLocaleDateString()}</span></span>
        <button class="small ghost" data-fixundo="${esc(f.id)}">Undo</button></div>`).join("")}</details>` : ""),
    rescanBtn("fixRescan"));
}

async function copyText(text, okMsg = "📋 Copied - paste it into Claude Code") {
  try { await navigator.clipboard.writeText(text); toast(okMsg); return true; } catch { /* fall back below */ }
  const ta = document.createElement("textarea");
  ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  toast(ok ? okMsg : "Select the brief and copy it");
  return ok;
}

async function fixApply(id, body = {}) {
  try {
    await api("POST", `/api/fixes/${encodeURIComponent(id)}/apply`, body);
    toast("✓ Fixed for good - every new video follows it (Undo under Fixed recently)");
    if ($("#detailModal")) $("#detailModal").hidden = true;
    growLoad();
  } catch (e) { toast("⚠️ " + e.message); }
}

async function fixDetail(f) {
  const b = openDetail(esc(f.title), `<div class="meta">Loading what Fix will do…</div>`);
  let p;
  try { p = f.plan?.brief ? f.plan : await api("GET", `/api/fixes/${encodeURIComponent(f.id)}/plan`); }
  catch (e) { b.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  const sets = Object.entries(p.settings || {});
  b.innerHTML = `<div class="row" style="margin-bottom:8px"><span class="pill ${f.priority === "now" ? "bad" : "wait"}">${esc(f.priority || "")}</span>
      ${f.area ? `<span class="tag">${esc(f.area)}</span>` : ""}</div>
    <div>${esc(f.detail || "")}</div>
    ${(f.steps || []).length ? `<h4>What to do</h4><ol>${f.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}
    ${f.expected_impact ? `<h4>Expected impact</h4><div>${esc(f.expected_impact)}</div>` : ""}
    ${f.how_to_verify ? `<h4>How we'll know it worked</h4><div>${esc(f.how_to_verify)}</div>` : ""}
    <div class="card fix-plan"><h4 style="margin-top:0">⚡ What Fix does - permanently, for every new video</h4>
      ${p.rules.length ? `<label class="check"><input type="checkbox" id="fpRules" checked> Add ${p.rules.length} rule(s) to this channel's playbook
        <span class="meta">(every script, picture, title and edit follows them)</span></label>
        <ul>${p.rules.map((r) => `<li><span class="tag">${esc(r.area)}</span> ${esc(r.rule)}</li>`).join("")}</ul>` : ""}
      ${sets.length ? `<label class="check"><input type="checkbox" id="fpSets" checked> Change ${sets.length} setting(s) <span class="meta">(studio-wide)</span></label>
        <ul>${sets.map(([k, v]) => `<li><code>${esc(k)}</code>: ${esc(String(p.settings_now[k]))} → <b>${esc(String(v))}</b></li>`).join("")}</ul>` : ""}
      ${!p.auto_fixable ? `<div class="meta">This one can't be applied by the studio itself - it needs a person or a code change. Copy it for Claude Code below.</div>` : ""}
      ${p.manual.length ? `<h4>Only you can do</h4><ol>${p.manual.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}
      ${p.code ? `<h4>Code change</h4><div>${esc(p.code)}</div>` : ""}
      <details><summary class="meta">The instructions for Claude Code (terminal)</summary><pre class="doc-brief">${esc(p.brief)}</pre></details></div>
    <h4>Evidence</h4>${evHtml(f.evidence)}
    <div class="row" style="margin-top:14px;flex-wrap:wrap;gap:8px">
      ${p.auto_fixable ? `<button class="primary" id="fxApply">⚡ Fix permanently</button>` : ""}
      <button class="${p.auto_fixable ? "" : "primary"}" id="fxCopy">📋 Copy for Claude Code</button>
      <span class="grow"></span><button class="ghost" id="fxDone" title="You fixed it another way">✓ Mark as fixed</button><button class="ghost" id="fxDrop">Dismiss</button></div>`;
  const set = async (status) => {
    try { await api("POST", `/api/fixes/${f.id}`, { status }); $("#detailModal").hidden = true; toast(status === "fixed" ? "Marked fixed" : "Dismissed"); growLoad(); }
    catch (e) { toast("⚠️ " + e.message); }
  };
  const ap = $("#fxApply", b);
  if (ap) ap.onclick = () => { ap.disabled = true; fixApply(f.id, { rules: $("#fpRules", b)?.checked ?? false, settings: $("#fpSets", b)?.checked ?? false }); };
  $("#fxCopy", b).onclick = () => copyText(p.brief);
  $("#fxDone", b).onclick = () => set("fixed");
  $("#fxDrop", b).onclick = () => set("dismissed");
}

// ---------------------------------------------------------------- what India watches (YouTube demand map)

const DSTAT = { rising: ["ok", "↗ rising"], open: ["ok", "○ open"], steady: ["", "→ steady"], saturated: ["bad", "■ saturated"], declining: ["wait", "↘ declining"] };

function growDemand2() {
  const d = GROW.demand || {};
  const an = d.analysis || {};
  const busyJob = growBusy("demand");
  const btn = `<button class="small" id="demandScan" ${busyJob || !GROW.youtube.connected ? "disabled" : ""}>↻ ${d.at ? "Refresh" : "Read YouTube now"}</button>`;
  if (!d.at) {
    return acc("demand", "📊 What India watches", null, `<div class="meta">The demand map reads YouTube's own data: videos of the last 30 days per genre ranked by views,
      vs the month before, plus India's most-popular chart and emerging formats (AI dramas, micro-dramas…).
      ${GROW.youtube.connected ? "" : "Connect YouTube first."}</div><div style="margin-top:8px">${btn}</div>`);
  }
  const byG = Object.fromEntries((an.genres || []).map((g) => [g.genre, g]));
  const rows = Object.entries(d.genres || {}).map(([gid, s]) => {
    const a = byG[gid] || {};
    const [cls, lab] = DSTAT[a.status] || ["", a.status || "-"];
    return `<tr class="click" data-dg="${esc(gid)}"><td>${esc(genreInfo(gid).label)}</td><td><span class="pill ${cls}">${esc(lab)}</span></td>
      <td>${fmtN(s.median_per_day)}</td><td>${s.momentum != null ? (s.momentum >= 1 ? "+" : "") + Math.round((s.momentum - 1) * 100) + "%" : "-"}</td>
      <td><span class="pill ${s.saturation === "open" ? "ok" : s.saturation === "crowded" ? "bad" : ""}">${esc(s.saturation || "-")}</span> <span class="meta">${fmtN(s.supply_30d)} videos</span></td>
      <td>${Math.round((s.shorts_share || 0) * 100)}%</td><td class="open-hint">why ›</td></tr>`;
  }).join("");
  const em = (an.emerging || []).map((e, i) => `<button class="tip info tip-btn" data-em="${i}"><span class="tip-icon">✨</span>
      <span class="grow"><b>${esc(e.format)}</b> <span class="meta">${esc(cut(e.why_it_works, 110))}</span></span><span class="open-hint">open ›</span></button>`).join("");
  return acc("demand", "📊 What India watches", null, `<div class="meta">${esc(cut(an.summary || "", 300))}</div>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Genre</th><th>Demand</th><th>Demand (views/day)</th><th>vs last month</th><th>Competition</th><th>Shorts</th><th></th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    ${em ? `<h4>Emerging formats</h4>${em}` : ""}
    <div class="row" style="margin-top:8px">${btn}<span class="meta">YouTube data from ${new Date(d.at * 1000).toLocaleDateString()} · last 30 days, India, Hindi</span></div>`);
}

function demandDetail(gid) {
  const d = GROW.demand, s = d.genres[gid], a = (d.analysis?.genres || []).find((g) => g.genre === gid) || {};
  openDetail(`${esc(genreInfo(gid).label)} - ${esc(a.status || "")}`, `
    <div class="kpis">${[["median views/day", fmtN(s.median_per_day)], ["median views", fmtN(s.median_views)], ["videos published (30 days)", fmtN(s.supply_30d)], ["competition", s.saturation || "-"], ["top 3 share of views", Math.round((s.top3_share || 0) * 100) + "%"],
      ["vs last month", s.momentum != null ? Math.round((s.momentum - 1) * 100) + "%" : "-"], ["Shorts share", Math.round((s.shorts_share || 0) * 100) + "%"],
      ["typical long video", s.median_long_minutes ? s.median_long_minutes + " min" : "-"]].map(([l, n]) => `<div class="kpi"><div class="n">${n}</div><div class="l">${l}</div></div>`).join("")}</div>
    ${(a.overdone || []).length ? `<h4>Overdone - viewers have seen these too often</h4><ul>${a.overdone.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${(a.fresh_angles || []).length ? `<h4>Fresh angles that would stand out</h4><ul>${a.fresh_angles.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    <h4>Evidence</h4>${evHtml(a.evidence)}
    <h4>Top videos of the last 30 days ("${esc(s.query)}")</h4>
    ${(s.top || []).map((v) => `<a class="sim" href="https://youtu.be/${esc(v.id)}" target="_blank" rel="noopener"><div><div>${esc(v.title)}</div>
      <div class="meta">${esc(v.channel)} · ${fmtN(v.views)} views · ${fmtN(v.per_day)}/day · ${v.short ? "Short" : v.minutes + " min"} · ${esc(v.published)}</div></div></a>`).join("")}`);
}

function emergingDetail(i) {
  const e = GROW.demand.analysis.emerging[i];
  const key = Object.keys(GROW.demand.formats || {}).find((k) => (GROW.demand.formats[k].query || "").toLowerCase().includes(e.format.toLowerCase().split(" ")[0]));
  const s = key ? GROW.demand.formats[key] : null;
  openDetail(`✨ ${esc(e.format)}`, `<div>${esc(e.what_it_is)}</div><h4>Why it works</h4><div>${esc(e.why_it_works)}</div>
    <h4>How we could do it</h4><div>${esc(e.how_we_could_do_it)}</div><h4>Evidence</h4>${evHtml(e.evidence)}
    ${s ? `<h4>On YouTube now ("${esc(s.query)}")</h4>${(s.top || []).slice(0, 6).map((v) => `<a class="sim" href="https://youtu.be/${esc(v.id)}" target="_blank" rel="noopener"><div><div>${esc(v.title)}</div>
      <div class="meta">${esc(v.channel)} · ${fmtN(v.views)} views · ${fmtN(v.per_day)}/day</div></div></a>`).join("")}` : ""}`);
}

// ---------------------------------------------------------------- how BHIM gets smarter

let SMART = null;

function growSmarter() {
  const s = SMART?.last, f = SMART?.facts;
  const busyJob = growBusy("selfcheck");
  if (!f) return acc("smart", "🧠 How BHIM gets smarter", null, `<div class="meta" id="smartLoading">Loading…</div>`);
  const d = f.data, l = f.learned, sy = f.system, c = f.cost;
  const chip = (label, val, warn) => `<span class="fact-chip ${warn ? "warn" : ""}"><b>${val ?? "-"}</b> ${label}</span>`;
  const recs = (s?.recommendations || []).map((r, i) => `<button class="tip ${r.priority === "now" ? "warn" : "info"} tip-btn" data-rec="${i}">
      <span class="tip-icon">${{ data: "📈", learning: "🧠", quality: "🎯", cost: "💰", system: "🖥", workflow: "🔁" }[r.kind] || "💡"}</span>
      <span class="grow"><b>${esc(r.title)}</b><span class="meta" style="display:block">${esc(cut(r.expected_impact, 110))}</span></span><span class="open-hint">why ›</span></button>`).join("");
  return acc("smart", "🧠 How BHIM gets smarter", (s?.recommendations || []).filter((r) => r.priority === "now").length || null, `
    ${s?.stage ? `<div class="row"><span class="pill">Level ${s.stage.level}/5</span><b>${esc(s.stage.name)}</b></div>
      <div class="meta" style="margin:4px 0 8px">${esc(s.stage.summary)} <b>Next level:</b> ${esc(s.stage.next_level_needs)}</div>` : ""}
    <div class="facts">${chip("videos on YouTube", d.videos_on_youtube)}${chip("with retention curves", d.with_retention_curve, d.with_retention_curve < 5)}
      ${chip("with click-through", d.with_click_through, !d.with_click_through)}${chip("linked to studio videos", d.linked_to_studio_videos, !d.linked_to_studio_videos)}
      ${chip("predictions checked", d.predictions_checked, !d.predictions_checked)}${chip("playbook lessons", l.playbook_lessons)}
      ${chip("finished videos", l.finished_videos)}${chip("$ this month", c.month_usd != null ? Math.round(c.month_usd) : null)}
      ${chip("GB free disk", sy.disk_free_gb, sy.disk_free_gb < 30)}${chip("GB RAM", sy.ram_gb)}${chip("subtitle burning", sy.can_burn_subtitles ? "✓" : "✕", !sy.can_burn_subtitles)}</div>
    ${recs || `<div class="meta" style="margin-top:8px">Run the check to get recommendations based on these facts.</div>`}
    <div class="row" style="margin-top:8px"><button class="small" id="smartRun" ${busyJob ? "disabled" : ""}>🧠 ${s?.at ? "Check again" : "Run the check"}</button>
      <span class="meta">${s?.at ? "checked " + new Date(s.at * 1000).toLocaleDateString() : "measured facts → recommendations with reasons"}</span></div>`);
}

function recDetail(i) {
  const r = SMART.last.recommendations[i];
  openDetail(esc(r.title), `<div class="row"><span class="pill ${r.priority === "now" ? "bad" : "wait"}">${esc(r.priority)}</span><span class="tag">${esc(r.kind)}</span></div>
    <h4>Steps</h4><ol>${r.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
    <h4>What it needs</h4><div>${r.needs.map((n) => `<span class="tag">${esc(n)}</span>`).join(" ")}</div>
    <h4>Expected impact</h4><div>${esc(r.expected_impact)}</div><h4>Evidence</h4>${evHtml(r.evidence)}`);
}

async function loadSmarter() {
  try { SMART = await api("GET", "/api/selfcheck"); } catch { SMART = null; return; }
  const box = $('details[data-acc="smart"]');
  if (box) { const tmp = document.createElement("div"); tmp.innerHTML = growSmarter(); box.replaceWith(tmp.firstElementChild); bindInsight(); }
}

function bindInsight() {
  const ins = GROW.insights || {};
  $$("[data-ins]").forEach((b) => (b.onclick = () => {
    const k = b.dataset.ins, list = k[0] === "w" ? ins.working : ins.not_working, x = list[+k.slice(1)];
    openDetail(`${k[0] === "w" ? "✓ Working" : "✕ Not working"}`, `<div style="font-size:15px">${esc(x.insight)}</div><h4>Evidence</h4>${evHtml(x.evidence)}`);
  }));
  $$("[data-fix]").forEach((b) => (b.onclick = () => fixDetail(GROW.fixes.find((f) => f.id === b.dataset.fix))));
  $$("[data-fixnow]").forEach((b) => (b.onclick = () => { b.disabled = true; fixApply(b.dataset.fixnow); }));
  $$("[data-fixcopy]").forEach((b) => (b.onclick = async () => {
    try { const p = await api("GET", `/api/fixes/${encodeURIComponent(b.dataset.fixcopy)}/plan`); copyText(p.brief); } catch (e) { toast("⚠️ " + e.message); }
  }));
  $$("[data-fixundo]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Undo this fix? Its playbook rules are removed and the settings go back to what they were.")) return;
    try { await api("POST", `/api/fixes/${encodeURIComponent(b.dataset.fixundo)}/undo`); toast("Undone - the fix is open again"); growLoad(); } catch (e) { toast("⚠️ " + e.message); }
  }));
  $$("[data-hfix]").forEach((b) => (b.onclick = async () => {
    try { const f = await api("POST", `/api/health/n/${b.dataset.hfix}/fix`); fixDetail(f); } catch (e) { toast("⚠️ " + e.message); }
  }));
  ["#healthRescan", "#fixRescan"].forEach((sel) => { const el = $(sel); if (el) el.onclick = async (e) => {
    e.preventDefault(); e.stopPropagation();     // a button in an accordion header: don't open/close it
    try { await api("POST", "/api/grow/rescan"); toast("Rescanning in the background - other agents keep working"); growLoad(); } catch (err) { toast("⚠️ " + err.message); }
  }; });
  $$("[data-exp]").forEach((b) => (b.onclick = () => {
    const x = ins.experiments[+b.dataset.exp];
    openDetail("🧪 Experiment", `<div>${esc(x.idea)}</div><h4>How to measure</h4><div>${esc(x.measure)}</div><h4>Evidence</h4>${evHtml(x.evidence)}`);
  }));
  $$("[data-dg]").forEach((r) => (r.onclick = () => demandDetail(r.dataset.dg)));
  $$("[data-em]").forEach((b) => (b.onclick = () => emergingDetail(+b.dataset.em)));
  $$("[data-rec]").forEach((b) => (b.onclick = () => recDetail(+b.dataset.rec)));
  const job = async (url) => { try { await api("POST", url); growLoad(); } catch (e) { toast("⚠️ " + e.message); } };
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  on("#demandScan", () => job("/api/demand/scan"));
  on("#smartRun", () => job("/api/selfcheck/run"));
  bindAccordions();
}


// ---------------------------------------------------------------- attention timing (learned per genre)

let ATT = null;
let ATT_SHAPE = "";      // "" = the shape the channel makes now

function growAttention() {
  if (!ATT) return acc("att", "⏱ Attention timing", null, `<div class="meta">Loading…</div>`);
  const rows = Object.values(ATT.genres || {}).map((m) => `<tr class="click" data-att="${esc(m.genre)}">
      <td>${esc(genreInfo(m.genre).label)}</td><td><b>${m.total_min}</b> min</td><td>${m.scene_s} s</td><td>${m.picture_s} s</td><td>${m.beat_s} s</td>
      <td><span class="pill ${{ high: "ok", medium: "wait", low: "" }[m.evidence.confidence]}">${esc(m.evidence.confidence)}</span> <span class="meta">length: ${m.own_videos} videos · pacing: ${m.evidence.pacing ? `${esc(m.evidence.pacing.status)}, ${m.evidence.pacing.videos} videos, ${m.evidence.pacing.scenes} scenes (${esc(m.evidence.pacing.confidence)})` : "not recomputed yet"}</span></td>
      <td class="open-hint">why ›</td></tr>`).join("");
  return acc("att", "⏱ Attention timing", null, `<div class="seg" style="margin-bottom:8px">${["vertical", "horizontal"].map((s) =>
      `<button data-attshape="${s}" class="${ATT.shape === s ? "on" : ""}">${s === "vertical" ? "Vertical 9:16" : "Horizontal 16:9"}</button>`).join("")}</div>
    <div class="meta">Each shape is learned from its own videos only. How long a video, a scene and a picture should be for this channel - learned from your retention data and
      what the top videos of each genre do now. New videos use it automatically (scene length for the script, picture time and framing cuts for the edit).</div>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Genre</th><th>Video</th><th>Scene</th><th>Picture</th><th>New framing every</th><th>Based on</th><th></th></tr></thead>
      <tbody>${rows}</tbody></table></div>
    <div class="row" style="margin-top:8px"><button class="small" id="attRun" ${growBusy("attention", "sync") ? "disabled" : ""}>↻ Recompute</button>
      <span class="meta">${ATT.at ? "updated " + new Date(ATT.at * 1000).toLocaleString() : "updates after every sync"}</span></div>`);
}

async function loadAttention() {
  try { ATT = await api("GET", `/api/attention?shape=${ATT_SHAPE}`); } catch { ATT = null; return; }
  const box = $('details[data-acc="att"]');
  if (box) { const tmp = document.createElement("div"); tmp.innerHTML = growAttention(); box.replaceWith(tmp.firstElementChild); bindAttention(); }
}

function bindAttention() {
  $$("[data-attshape]").forEach((b) => (b.onclick = () => { ATT_SHAPE = b.dataset.attshape; loadAttention(); }));
  $$("[data-att]").forEach((r) => (r.onclick = () => {
    const m = ATT.genres[r.dataset.att];
    openDetail(`⏱ ${esc(genreInfo(m.genre).label)}`, `<div class="kpis">${[["video", m.total_min + " min"], ["scene", m.scene_s + " s"],
      ["picture on screen", m.picture_s + " s"], ["new framing every", m.beat_s + " s"]].map(([l, n]) => `<div class="kpi"><div class="n">${n}</div><div class="l">${l}</div></div>`).join("")}</div>
      <h4>Evidence</h4>${evHtml(m.evidence)}`);
  }));
  const b = $("#attRun");
  if (b) b.onclick = async () => { try { await api("POST", "/api/attention/recompute"); growLoad(); } catch (e) { toast("⚠️ " + e.message); } };
  bindAccordions();
}
