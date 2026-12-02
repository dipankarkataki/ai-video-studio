// 🩺 Studio Doctor: an independent auditor of the whole studio. It checks for free (local data, no AI calls) every
// 20 minutes and fixes safe, reversible problems by itself (listed with Undo). Each finding shows the evidence and
// its fix: a setting or a repair (one click), a brief to copy for Claude Code (code changes), or steps to follow.

const DOC_SEV = { high: ["bad", "Fix now"], medium: ["wait", "Soon"], low: ["", "Later"], good: ["ok", "Working"] };
const DOC_AREA = { cost: "💰 cost", quality: "🎨 quality", reliability: "🛠 reliability", system: "💻 system", ux: "🖥 screens",
  agents: "🤖 agents", memory: "🧠 memory", improvement: "💡 to build" };
let DOCTOR = null;
const DOC_NOTE = {};        // finding id -> what the last re-check said (shown on its card while the problem is still there)

async function renderDoctorPage() {
  setTop([["🩺 Studio Doctor"]], `<button class="small" id="docRun">↻ Rescan</button>`);
  $("#main").innerHTML = waiting("The Studio Doctor is checking…");
  try { DOCTOR = await api("GET", "/api/doctor"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  drawDoctor();
}

function drawDoctor() {
  const r = DOCTOR, s = r.summary || {};
  const problems = r.findings.filter((f) => f.severity !== "good"), good = r.findings.filter((f) => f.severity === "good");
  $("#main").innerHTML = `<div class="ph"><div><h1>Studio Doctor</h1><div class="sub">Keeps auditing the whole studio (spend, pictures, scripts, errors, settings,
      this computer) and says how to fix and improve it. Checking is free: it only reads what the studio already records, with no AI calls.
      It checks every ${r.every_minutes} minutes by itself and fixes safe, reversible problems on its own (see "Fixed" below - each can be undone).</div></div></div>
    <div class="kpis">${[["Fix now", s.high || 0], ["Soon", s.medium || 0], ["Later", s.low || 0],
      ["Could save / month", money(r.saving_usd_month || 0)]].map(([l, n]) => `<div class="kpi"><div class="n">${n}</div><div class="l">${l}</div></div>`).join("")}</div>
    <div class="meta" style="margin:8px 0 18px">Last check ${new Date(r.at * 1000).toLocaleString()} ·
      <span title="${esc((r.coverage || []).map((c) => `${c.check}: ${c.ok ? c.found + " found" : "FAILED - " + c.error}`).join("\n"))}">
      ${(r.coverage || []).length} areas audited${(r.coverage || []).some((c) => !c.ok) ? ` <span class="pill bad">${r.coverage.filter((c) => !c.ok).length} check(s) failed</span>` : ""}</span></div>
    ${problems.length ? problems.map(docCard).join("") : `<div class="card">✅ Nothing to fix right now.</div>`}
    ${good.length ? `<h2>Working well</h2>${good.map(docCard).join("")}` : ""}
    ${r.applied.length ? `<h2>Fixed</h2><div class="card">${r.applied.slice().reverse().map((a) => `<div class="row meta"><span class="grow">✓ ${esc(a.title)}
        <span class="pill ${a.by === "doctor" ? "ok" : ""}">${a.by === "doctor" ? "by the Doctor" : "by you"}</span></span>
      <span>${esc(a.did || Object.entries(a.changes || {}).map(([k, v]) => `${k} = ${v}`).join(", "))}</span><span>${new Date(a.at * 1000).toLocaleString()}</span>
      ${a.undone_at ? `<span class="pill">undone</span>` : (a.old && Object.keys(a.old).length) || a.restore_tool ? `<button class="small ghost" data-undo="${esc(a.key || "")}">Undo</button>` : ""}</div>`).join("")}</div>` : ""}
    ${r.snoozed.length ? `<h2>Snoozed</h2><div class="card">${r.snoozed.map((f) => `<div class="row"><span class="grow meta">${esc(f.title)}</span>
      <button class="small" data-unsnooze="${esc(f.id)}">Show again</button></div>`).join("")}</div>` : ""}`;
  bindDoctor();
}

function docCard(f) {
  const [cls, label] = DOC_SEV[f.severity] || ["", f.severity];
  const fix = f.fix || {};
  let action = "";
  if (fix.kind === "setting" || fix.kind === "heal" || fix.kind === "promote") action = `<button class="small primary" data-apply="${esc(f.id)}">⚡ ${esc(fix.label || "Fix")}</button>`;
  if (fix.kind === "code") action = `<button class="small primary" data-copy="${esc(f.id)}">📋 Copy for Claude Code</button>`;
  if (fix.kind === "steps") action = `<button class="small" data-copysteps="${esc(f.id)}">📋 Copy steps</button>`;
  if (fix.link) action += ` <a href="${esc(fix.link)}"><button class="small">Open</button></a>`;
  return `<div class="card doc-card ${f.severity === "high" ? "warn" : ""}">
    <div class="row"><span class="pill ${cls}">${label}</span><span class="tag">${esc(DOC_AREA[f.area] || f.area)}</span>
      <b class="grow">${esc(f.title)}</b>${f.saving_usd_month ? `<span class="pill ok">saves ~${money(f.saving_usd_month)}/month</span>` : ""}</div>
    <div style="margin:8px 0">${esc(f.detail)}</div>
    <ul class="meta">${f.evidence.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
    ${fix.kind === "steps" ? `<h4>What to do</h4><ol>${fix.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>` : ""}
    ${fix.auto ? `<div class="meta">🤖 Safe to apply by itself - the Doctor does it on its next round unless you undid it before.</div>` : ""}
    ${fix.kind === "code" ? `<details><summary class="meta">This needs a code change - copy the brief and paste it into Claude Code (terminal or VS Code)</summary>
      <pre class="doc-brief">${esc(fix.prompt)}</pre></details>` : ""}
    <div class="row" style="margin-top:8px">${action}<span class="grow"></span>
      ${f.id.startsWith("error-") ? `<button class="small" data-resolve="${esc(f.id)}" title="The cause was fixed. The card comes back by itself if the error happens again.">✓ Mark fixed</button>` : ""}
      ${f.severity !== "good" ? `<button class="small" data-recheck="${esc(f.id)}" title="Fixed it? The Doctor checks this problem again now (free). If it is gone, the card is hidden. It comes back by itself if the problem happens again.">🔁 I fixed it - check again</button>` : ""}
      ${f.severity !== "good" ? `<button class="small" data-snooze="${esc(f.id)}">Snooze 30 days</button>` : ""}</div>
    ${DOC_NOTE[f.id] ? `<div class="banner" style="margin-top:8px">🔎 ${esc(DOC_NOTE[f.id])}</div>` : ""}</div>`;
}

function bindDoctor() {
  const find = (id) => DOCTOR.findings.find((f) => f.id === id);
  const act = async (url, msg) => {
    try { DOCTOR = await api("POST", url); drawDoctor(); doctorBadge(DOCTOR); if (msg) toast(msg); } catch (e) { toast("⚠️ " + e.message); }
  };
  $("#docRun").onclick = () => { $("#main").innerHTML = waiting("Checking…"); act("/api/doctor/run", "Checked"); };
  $$("[data-undo]").forEach((b) => (b.onclick = () => act(`/api/doctor/undo?key=${encodeURIComponent(b.dataset.undo)}`, "Undone - the Doctor won't apply it by itself again")));
  $$("[data-copysteps]").forEach((b) => (b.onclick = () => { const f = find(b.dataset.copysteps); copyText(`${f.title}\n\n${f.detail}\n\n` + f.fix.steps.map((s, i) => `${i + 1}. ${s}`).join("\n"), "📋 Steps copied"); }));
  $$("[data-apply]").forEach((b) => (b.onclick = () => act(`/api/doctor/${encodeURIComponent(b.dataset.apply)}/apply`, "✓ Applied")));
  $$("[data-resolve]").forEach((b) => (b.onclick = () => act(`/api/doctor/${encodeURIComponent(b.dataset.resolve)}/resolve`, "Marked fixed - it comes back if the error happens again")));
  $$("[data-recheck]").forEach((b) => (b.onclick = async () => {
    const id = b.dataset.recheck;
    b.disabled = true; b.textContent = "Checking…";
    try {
      const r = await api("POST", `/api/doctor/${encodeURIComponent(id)}/recheck`);
      DOCTOR = r.report;
      if (r.fixed) delete DOC_NOTE[id]; else DOC_NOTE[id] = r.message;
      drawDoctor(); doctorBadge(DOCTOR);
      toast(r.fixed ? r.message : "Still found - see the card");
    } catch (e) { toast("⚠️ " + e.message); drawDoctor(); }
  }));
  $$("[data-snooze]").forEach((b) => (b.onclick = () => act(`/api/doctor/${encodeURIComponent(b.dataset.snooze)}/snooze`, "Snoozed for 30 days")));
  $$("[data-unsnooze]").forEach((b) => (b.onclick = () => act(`/api/doctor/${encodeURIComponent(b.dataset.unsnooze)}/snooze?days=0`)));
  $$("[data-copy]").forEach((b) => (b.onclick = async () => {
    if (!(await copyText(find(b.dataset.copy).fix.prompt))) b.closest(".doc-card").querySelector("details").open = true;
  }));
}

function doctorBadge(r) {
  const c = $("#cDoctor");
  if (!c || !r) return;
  const n = (r.summary?.high || 0) + (r.summary?.medium || 0);
  c.textContent = n || "";
  c.className = "count" + (r.summary?.high ? " warn" : "");
}

window.renderDoctorPage = renderDoctorPage;
window.doctorBadge = doctorBadge;
