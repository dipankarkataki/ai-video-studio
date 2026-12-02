// Tracking: which agents are running and failing, why prompts failed and what to do, and search across every chat.

let TRK_TAB = "agents", TRK_TIMER = null;

async function renderTrackingPage(tab) {
  TRK_TAB = tab || TRK_TAB;
  clearTimeout(TRK_TIMER);
  setTop([["📡 Tracking"]]);
  let o;
  try { o = await api("GET", "/api/tracking/overview"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  if (ROUTE[0] !== "tracking") return;
  const tabs = [["agents", "Agents"], ["failures", `Failures${o.open_failures ? ` (${o.open_failures})` : ""}`], ["chats", "Chat history"]];
  $("#main").innerHTML = `<div class="ph"><div><h1>Tracking</h1><div class="sub">What every agent is doing, what failed and why, and every chat you have had - kept in the studio database.</div></div></div>
    ${o.database ? "" : `<div class="card" style="border-color:var(--warn)">⚠️ The studio database is not running, so history is not available now. New runs and failures wait in a file${o.spooled ? " (some are waiting now)" : ""} and are loaded when it is back (<code>docker compose up -d</code>).</div>`}
    <nav class="tabs" style="margin-top:12px">${tabs.map(([k, l]) => `<a href="#" data-trk="${k}" class="${TRK_TAB === k ? "on" : ""}">${l}</a>`).join("")}</nav><div id="trkBody"></div>`;
  $$("[data-trk]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); renderTrackingPage(a.dataset.trk); }));
  const body = $("#trkBody");
  if (TRK_TAB === "failures") return trkFailures(body);
  if (TRK_TAB === "chats") return trkChats(body);
  trkAgents(body, o);
  TRK_TIMER = setTimeout(() => { if (ROUTE[0] === "tracking" && TRK_TAB === "agents") renderTrackingPage("agents"); }, o.running.length ? 5000 : 20000);
}

const trkAgo = (t) => { if (!t) return "-"; const s = Math.max(0, Date.now() / 1000 - t); return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`; };
const trkDur = (ms) => (ms == null ? "-" : ms < 1000 ? `${ms} ms` : ms < 60000 ? `${(ms / 1000).toFixed(1)} s` : `${(ms / 60000).toFixed(1)} min`);
const trkLink = (r) => r.project_slug ? `#p/${esc(r.project_slug)}` : r.session_id ? `#chat/${esc(r.session_id)}` : "#runs";

function trkAgents(body, o) {
  body.innerHTML = `<div class="stats"><div class="stat run"><div class="meta">Running now</div><div class="n">${o.running.filter((r) => r.state === "running").length}</div></div>
      <div class="stat"><div class="meta">Queued</div><div class="n">${o.running.filter((r) => r.state === "queued").length}</div></div>
      <div class="stat bad"><div class="meta">Failed in the last 2 days</div><div class="n">${o.failing.length}</div></div>
      <div class="stat wait"><div class="meta">Open problems</div><div class="n">${o.open_failures}</div></div></div>
    <h2>Working now</h2><div class="card flush"><table class="grid"><tr><th>Agent</th><th>What</th><th>State</th><th>Started</th></tr>
      ${o.running.map((r) => `<tr class="click" data-go="${trkLink(r)}"><td><b>${esc(r.kind)}</b><div class="meta">${esc(r.source)}</div></td><td>${esc(r.name || "")}<div class="meta">${esc(r.message || "")}</div></td>
        <td><span class="pill ${r.state === "running" ? "run" : ""}">${esc(r.state)}</span></td><td class="meta">${trkAgo(r.started || r.created)}</td></tr>`).join("") || `<tr><td colspan="4" class="meta" style="text-align:center;padding:20px">Nothing is running.</td></tr>`}</table></div>
    <h2>Health - last 7 days</h2><div class="card flush"><table class="grid"><tr><th>Agent</th><th>Done</th><th>Failed</th><th>Cut off</th><th>Usually takes</th><th>Cost</th><th>Last run</th></tr>
      ${o.health.map((h) => `<tr><td><b>${esc(h.kind)}</b></td><td>${h.ok}</td><td>${h.bad ? `<span class="pill bad">${h.bad}</span>` : 0}</td><td>${h.cut || 0}</td><td class="meta">${trkDur(h.avg_ms)}</td>
        <td class="meta">${h.usd ? "$" + h.usd.toFixed(2) : "-"}</td><td class="meta">${trkAgo(h.last)}</td></tr>`).join("") || `<tr><td colspan="7" class="meta" style="text-align:center;padding:20px">No runs recorded yet.</td></tr>`}</table></div>
    ${o.failing.length ? `<h2>Recent failures</h2><div class="card flush"><table class="grid">${o.failing.map((r) => `<tr class="click" data-go="${trkLink(r)}"><td><b>${esc(r.kind)}</b><div class="meta">${esc(r.name || "")}</div></td>
        <td class="meta">${esc((r.error || "").slice(0, 160))}</td><td class="meta">${trkAgo(r.finished)}</td></tr>`).join("")}</table>
      <div class="meta" style="padding:10px 14px">Why each one failed and what to do: the <a href="#" data-trk="failures">Failures</a> tab.</div></div>` : ""}`;
  $$("[data-go]", body).forEach((tr) => (tr.onclick = () => { location.hash = tr.dataset.go; }));
  $$("[data-trk]", body).forEach((a) => (a.onclick = (e) => { e.preventDefault(); renderTrackingPage(a.dataset.trk); }));
}

async function trkFailures(body, status = "open") {
  body.innerHTML = waiting("Loading…");
  let f;
  try { f = (await api("GET", `/api/tracking/failures?status=${status}`)).items; } catch (e) { body.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const cat = { quota: "Quota / rate limit", safety_block: "Refused by the AI's safety filter", cut_off: "Answer cut off", bad_json: "Answer in the wrong shape", empty_answer: "Empty answer",
    model_missing: "Model not available", network: "Network / service", auth: "Key or permission", ffmpeg: "FFmpeg", disk: "Disk full", missing_file: "File missing", budget: "Budget reached", not_accepted: "Not accepted by review", other: "Other" };
  body.innerHTML = `<div class="toolbar"><div class="seg"><button data-fs="open" class="${status === "open" ? "on" : ""}">Open</button><button data-fs="resolved" class="${status === "resolved" ? "on" : ""}">Fixed</button></div></div>
    ${f.map((x) => `<div class="card"><div class="row"><b class="grow">${esc(cat[x.category] || x.category)} <span class="meta">· ${esc(x.agent || x.source)}${x.model ? " · " + esc(x.model) : ""}</span></b>
        <span class="pill ${x.occurrences > 2 ? "bad" : ""}">${x.occurrences}×</span><span class="meta">last ${trkAgo(x.last_seen)}</span></div>
      <div style="margin-top:8px"><b>Why it failed.</b> ${esc(x.why || "")}</div>
      <div style="margin-top:6px"><b>What to do.</b> ${esc(x.fix || "")}</div>
      <div class="row" style="margin-top:10px">${x.fix_action ? `<button class="small primary" data-action='${esc(JSON.stringify(x.fix_action))}'>${esc(x.fix_action.label)}</button>` : ""}
        ${status === "open" ? `<button class="small" data-fixed="${x.id}">✓ Mark as fixed</button>` : `<span class="meta">${esc(x.resolved_note || "")}</span>`}
        ${x.project_slug ? `<a href="#p/${esc(x.project_slug)}"><button class="small ghost">Open video</button></a>` : x.session_id ? `<a href="#chat/${esc(x.session_id)}"><button class="small ghost">Open chat</button></a>` : ""}</div>
      <details style="margin-top:8px"><summary class="meta">The error${x.prompt_excerpt ? " and the prompt that failed" : ""} (${x.prompt_chars || 0} characters)</summary>
        <pre>${esc(x.error || "")}${x.finish_reason ? "\nfinish reason: " + esc(x.finish_reason) : ""}</pre>${x.prompt_excerpt ? `<pre>${esc(x.prompt_excerpt)}</pre>` : ""}</details></div>`).join("")
      || `<div class="empty">${status === "open" ? "No open problems. 🎉" : "Nothing marked as fixed yet."}</div>`}`;
  $$("[data-fs]", body).forEach((b) => (b.onclick = () => trkFailures(body, b.dataset.fs)));
  $$("[data-fixed]", body).forEach((b) => (b.onclick = async () => {
    try { await api("POST", `/api/tracking/failures/${b.dataset.fixed}/resolve`, { note: "marked fixed" }); toast("Marked as fixed - it reopens by itself if it happens again"); renderTrackingPage("failures"); } catch (e) { toast("⚠️ " + e.message); }
  }));
}

async function trkChats(body) {
  body.innerHTML = `<div class="row"><input id="trkQ" class="grow" placeholder="Search every chat you have had (Hindi or English)…"><button class="primary" id="trkGo">Search</button></div><div id="trkRes" style="margin-top:14px"></div><div id="trkAll"></div>`;
  const go = async () => {
    const q = $("#trkQ").value.trim(); if (!q) return;
    try {
      const r = (await api("GET", `/api/tracking/chats/search?q=${encodeURIComponent(q)}`)).items;
      $("#trkRes").innerHTML = r.length ? `<div class="card flush">${r.map((m) => `<div class="trow"><a class="grow" href="#chat/${esc(m.session_id)}"><b>${esc(m.title || "Chat")}</b> <span class="meta">${esc(m.role)} · ${trkAgo(m.at)}</span>
          <div class="meta">${(m.snippet || "").replace(/</g, "&lt;").replace(/&lt;b>/g, "<b>").replace(/&lt;\/b>/g, "</b>")}</div></a></div>`).join("")}</div>` : `<div class="empty">No message matches.</div>`;
    } catch (e) { toast("⚠️ " + e.message); }
  };
  $("#trkGo").onclick = go; $("#trkQ").onkeydown = (e) => { if (e.key === "Enter") go(); };
  try {
    const all = (await api("GET", "/api/tracking/chats")).items;
    const gone = all.filter((c) => !c.on_disk && !c.removed);
    $("#trkAll").innerHTML = `<h2>${all.length} chats in the database</h2>` + (gone.length ? `<div class="card">⚠️ ${gone.length} chat file(s) are missing on disk. Restore them from the database copy (messages and summary):
      ${gone.map((c) => `<div class="row"><span class="grow">${esc(c.title || c.id)} <span class="meta">${c.message_count} messages</span></span><button class="small" data-restore="${esc(c.id)}">Restore</button></div>`).join("")}</div>` : `<div class="meta">Every chat file is present; the database holds a searchable copy of all of them.</div>`);
    $$("[data-restore]").forEach((b) => (b.onclick = async () => { try { await api("POST", `/api/tracking/chats/${b.dataset.restore}/restore`); toast("Chat restored"); trkChats(body); } catch (e) { toast("⚠️ " + e.message); } }));
  } catch { /* the notice above already says the database is off */ }
}
