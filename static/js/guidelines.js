// 📜 Guidelines: every instruction the studio gives to an AI. Read it, amend it, undo it, flag a concern, or ask for a
// drafted change (one AI call, only when you click). Each change is a new version; every new video is stamped with the
// versions it was made under, so a result can be tied to the wording that produced it. Hard rules need a confirmation.

const GL_AREA = { craft: "🎬 Craft - how videos are written, drawn and edited", strategy: "🧭 Strategy - what to make",
  studio: "🏗 How the studio works", "hard rules": "🔒 Hard rules - law and YouTube policy" };
let GL = null;

async function renderGuidelinesPage(id) {
  setTop([["📜 Guidelines"]], "");
  $("#main").innerHTML = waiting("Loading the guidelines…");
  try { GL = await api("GET", "/api/guidelines"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  if (id) return openGuideline(id);
  drawGuidelines();
}

async function drawGuidance() {
  let g;
  try { g = await api("GET", "/api/guidance"); } catch (e) { return; }
  const box = $("#guidanceBox");
  if (box) box.innerHTML = `<h2>Official YouTube guidance</h2><div class="meta">What the studio relies on, read from YouTube's help pages. Older than ${g.review_days} days: read the page again.</div>
    <div class="card">${g.items.map((i) => `<div style="margin-bottom:10px;overflow-wrap:anywhere"><a href="${esc(i.url)}" target="_blank" rel="noopener"><b>${esc(i.title)}</b></a>
      <span class="pill ${i.due ? "wait" : "ok"}">${i.due ? "check again" : "read"} ${esc(i.checked)}</span><ul>${i.points.map((p) => `<li>${esc(p)}</li>`).join("")}</ul></div>`).join("")}</div>`;
}

function drawGuidelines() {
  const by = (a) => GL.items.filter((x) => x.area === a);
  $("#main").innerHTML = `<div class="ph"><div><h1>Guidelines</h1><div class="sub">Every instruction the studio gives to an AI, in one place.
      The built-in text always stays as the fallback. Amending one saves a new version you can undo; each new video records the versions it was made under.
      The studio's analysis and its agents can flag an instruction they think is wrong - you decide. Hard rules (law and YouTube policy) are locked and need a confirmation.</div></div></div>
    ${GL.areas.map((a) => by(a).length ? `<h2>${GL_AREA[a] || esc(a)}</h2><div class="card flush">${by(a).map((x) => `<a class="trow gl-row" href="#guidelines/${esc(x.id)}">
      <div class="grow"><b>${esc(x.title)}</b> ${x.locked ? `<span class="pill bad">locked</span>` : ""}${x.version ? `<span class="pill wait">edited · v${x.version}</span>` : `<span class="pill ok">built-in</span>`}
        ${x.concerns ? `<span class="pill bad">${x.concerns} concern${x.concerns > 1 ? "s" : ""}</span>` : ""}
        <div class="meta">${esc(x.purpose)}</div><div class="meta">${esc(x.where)}</div></div><span class="meta">Open ›</span></a>`).join("")}</div>` : "").join("")}
    <div id="learned"></div><div id="guidanceBox"></div>`;
  drawLearned();
  drawGuidance();
}

async function drawLearned() {
  let r;
  try { r = await api("GET", "/api/learned"); } catch (e) { return toast("⚠️ " + e.message); }
  const box = $("#learned");
  if (!box) return;
  box.innerHTML = `<h2>🧠 Learned from mistakes <span class="meta">${r.items.length}</span></h2>
    <div class="meta" style="margin-bottom:8px">After the same mistake ${r.rule_at} times its rule is added to new requests. Saved in the train-data folder of this project.</div>
    <div class="card flush">${r.items.map((x, i) => `<div class="trow" style="flex-wrap:wrap"><div class="grow"><b>${esc(x.mistake)}</b>
        <span class="pill ${x.rule === "on" ? "ok" : x.rule === "off" ? "" : "wait"}">${x.rule === "on" ? "rule on" : x.rule === "off" ? "off" : "watching"}</span>
        <div class="meta">${esc(x.area)} · ${x.count}×${x.rule === "on" && x.after_rule ? ` · ${x.after_rule}× since the rule` : ""} · ${esc(x.reason)}</div>
        <div class="meta">Correct: ${esc(x.correct)}</div></div>
        ${x.fix_request ? `<button class="small" data-lfix="${i}">📋 Copy fix request</button>` : ""}
        <button class="small" data-lsw="${i}">${x.rule === "on" ? "Switch off" : "Use rule"}</button>
        <button class="small ghost" data-ldel="${i}">Delete</button></div>`).join("") || `<div class="trow meta">Nothing yet.</div>`}</div>`;
  const call = async (method, x, body) => {
    try { await api(method, `/api/learned/${encodeURIComponent(x.id)}`, body); } catch (e) { toast("⚠️ " + e.message); }
    drawLearned();
  };
  $$("[data-lsw]").forEach((b) => (b.onclick = () => { const x = r.items[+b.dataset.lsw]; call("POST", x, { on: x.rule !== "on" }); }));
  $$("[data-ldel]").forEach((b) => (b.onclick = () => confirm("Delete this record?") && call("DELETE", r.items[+b.dataset.ldel])));
  $$("[data-lfix]").forEach((b) => (b.onclick = async () => { await navigator.clipboard.writeText(r.items[+b.dataset.lfix].fix_request); toast("Fix request copied"); }));
}

function proposalRow(p) {
  const r = p.results;
  const list = (rows) => rows.length ? rows.map((x) => esc(x)).join("; ") : "nothing wrong";
  return `<div class="row" style="flex-wrap:wrap"><div class="grow"><b>${esc(p.why)}</b>
      <div class="meta">${p.evidence ? "Evidence: " + esc(p.evidence) : "No evidence recorded"}</div>
      ${r ? `<div class="meta">Test question, text in use: ${list(r.before)}<br>Proposed text: ${list(r.after)}</div>`
          : `<div class="meta">${p.testable ? "Not tested yet." : "No test question for this instruction: judge it yourself."}</div>`}</div>
    <button class="small ghost" data-pload="${esc(p.id)}">Read</button>
    ${p.testable ? `<button class="small" data-ptest="${esc(p.id)}">Test (2 paid calls)</button>` : ""}
    <button class="small primary" data-papprove="${esc(p.id)}">Approve</button>
    <button class="small ghost" data-pdismiss="${esc(p.id)}">Dismiss</button></div>`;
}

async function openGuideline(id) {
  let g;
  try { g = await api("GET", `/api/guidelines/${encodeURIComponent(id)}`); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  const when = (t) => new Date(t * 1000).toLocaleString();
  const perf = (g.performance || []).filter((p) => p.videos);
  $("#main").innerHTML = `<div class="ph"><div><a href="#guidelines" class="meta">‹ All guidelines</a><h1>${esc(g.title)}</h1>
      <div class="sub">${esc(g.purpose)}<br><span class="meta">${esc(g.where)} · ${g.version ? `edited, version ${g.version}` : "built-in text"}</span></div></div></div>
    ${g.locked ? `<div class="card warn"><b>🔒 Hard rule.</b> It keeps the studio inside the law and YouTube's guidelines and is added to every AI step that plans or writes content.
      Saving a change asks for a confirmation. The AI never drafts it. ${esc(g.notes || "")}</div>` : ""}
    ${g.notes && !g.locked ? `<div class="meta">${esc(g.notes)}</div>` : ""}
    <div class="card"><textarea id="glText" rows="22" style="width:100%;font-family:ui-monospace,Menlo,monospace;font-size:12px">${esc(g.text)}</textarea>
      <div class="row" style="margin-top:8px"><input id="glReason" class="grow" placeholder="Why this change? (kept in the history)" maxlength="400">
        <input id="glExpect" class="grow" placeholder="What should improve? (optional)" maxlength="300"></div>
      <div class="row" style="margin-top:8px"><button class="primary" id="glSave">Save as a new version</button>
        <button class="small" id="glUndo" ${g.version ? "" : "disabled"}>↶ Undo last change</button>
        <button class="small" id="glReset" ${g.version ? "" : "disabled"}>Back to the built-in text</button>
        <button class="small" id="glPropose" title="Keep it beside the current text, test it, decide later">Keep as a proposal</button>
        <span class="grow"></span><span class="meta" id="glMsg"></span></div></div>
    ${g.proposals.length ? `<h2>Proposals <span class="meta">${g.proposals.length}</span></h2><div class="card">${g.proposals.map((p) => proposalRow(p)).join("")}
      <div class="meta">Nothing here is in use until you approve it.</div></div>` : ""}
    <h2>Concerns <span class="meta">${g.concerns.length}</span></h2>
    <div class="card">${g.concerns.length ? g.concerns.map((c) => `<div class="row"><div class="grow"><b>${esc(c.concern)}</b>
        <div class="meta">${esc(c.by)} · ${when(c.at)}${c.count > 1 ? ` · raised ${c.count}×` : ""}${c.evidence ? " · " + esc(c.evidence) : ""}</div></div>
        ${g.locked ? "" : `<button class="small" data-draft="${esc(c.id)}">✨ Draft a change</button>`}
        <button class="small ghost" data-close="${esc(c.id)}">Dismiss</button></div>`).join("")
      : `<div class="meta">None. The growth analysis and the agents add one here when the data or their work speaks against this instruction.</div>`}
      <div class="row" style="margin-top:8px"><input id="glConcern" class="grow" placeholder="Something wrong, missing or limiting? Say it in a sentence" maxlength="600">
        <button class="small" id="glAdd">Add a concern</button></div>
      <div class="meta" style="margin-top:6px">✨ Draft a change is one AI call, only when you click it. It fills the box above so you can read, edit and save it.</div></div>
    <h2>History</h2>
    <div class="card flush">${g.history.length ? g.history.map((h) => `<div class="trow"><div class="grow"><b>Version ${h.v}</b> ${h.builtin ? `<span class="pill">built-in text</span>` : ""}
        <div class="meta">${when(h.at)} · ${esc(h.by)}${h.reason ? " · " + esc(h.reason) : ""}</div>
        ${h.expected ? `<div class="meta">Should improve: ${esc(h.expected)}</div>` : ""}</div>
        ${h.text ? `<button class="small ghost" data-view="${h.v}">Load into the box</button>` : ""}</div>`).join("")
      : `<div class="trow meta">Never amended: the built-in text is in use.</div>`}</div>
    ${perf.length ? `<h2>Videos made with each version</h2><div class="card flush">${perf.map((p) => `<div class="trow"><b>${p.version ? "Version " + p.version : "Built-in text"}</b>
      <span class="grow meta">${p.videos} video${p.videos > 1 ? "s" : ""} · ${p.on_youtube ? `${p.on_youtube} on YouTube · average watched ${p.avg_pct ?? "?"}%` : "none on YouTube yet"}${p.at_30s != null ? ` · ${p.at_30s}% still watching at 30 s` : ""}
        ${p.scripts ? `<br>Free checks over ${p.scripts} script${p.scripts > 1 ? "s" : ""}: ${p.issues_per_script ?? "?"} review issues and ${p.lint_per_script ?? "?"} lint findings per script${p.redraw_pct != null ? `, ${p.redraw_pct}% of pictures redrawn` : ""}` : ""}</span></div>`).join("")}
      <div class="trow meta">Few videos can only suggest a difference. Compare after several.</div></div>` : ""}`;
  const msg = (t, bad) => { const m = $("#glMsg"); m.textContent = t; m.style.color = bad ? "var(--bad, #c0392b)" : ""; };
  const done = (what) => { toast(what); openGuideline(id); };
  const confirmLocked = (what) => !g.locked || (confirm(`${what}\n\nThis is a hard rule: it keeps the studio inside the law and YouTube's guidelines. Change it anyway?`)
    && prompt('Type CHANGE to confirm') === "CHANGE");
  $("#glSave").onclick = async () => {
    if (!confirmLocked("Save this version of the hard rule?")) return;
    try { await api("PUT", `/api/guidelines/${encodeURIComponent(id)}`, { text: $("#glText").value, reason: $("#glReason").value, expected: $("#glExpect").value, confirm: g.locked }); done("Saved as a new version"); }
    catch (e) { msg(e.message, true); }
  };
  $("#glUndo").onclick = async () => {
    if (!confirmLocked("Undo the last change?")) return;
    try { await api("POST", `/api/guidelines/${encodeURIComponent(id)}/undo`, { confirm: g.locked }); done("Went back one version"); } catch (e) { msg(e.message, true); }
  };
  $("#glReset").onclick = async () => {
    if (!confirm("Go back to the built-in text? The history keeps every version.") || !confirmLocked("Return to the built-in text?")) return;
    try { await api("POST", `/api/guidelines/${encodeURIComponent(id)}/reset`, { confirm: g.locked }); done("Back to the built-in text"); } catch (e) { msg(e.message, true); }
  };
  $("#glAdd").onclick = async () => {
    try { await api("POST", `/api/guidelines/${encodeURIComponent(id)}/concerns`, { concern: $("#glConcern").value }); done("Concern added"); } catch (e) { msg(e.message, true); }
  };
  $("#glPropose").onclick = async () => {
    try { await api("POST", `/api/guidelines/${encodeURIComponent(id)}/proposals`, { text: $("#glText").value, why: $("#glReason").value }); done("Kept as a proposal"); }
    catch (e) { msg(e.message, true); }
  };
  const proposal = (p) => `/api/guidelines/${encodeURIComponent(id)}/proposals/${p}`;
  $$("[data-ptest]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Test this proposal? It asks the fixed question twice: two paid AI calls.")) return;
    b.disabled = true; msg("Testing…");
    try { await api("POST", proposal(b.dataset.ptest) + "/test"); done("Tested"); } catch (e) { msg(e.message, true); b.disabled = false; }
  }));
  $$("[data-papprove]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Use this text from now on?") || !confirmLocked("Approve this change to the hard rule?")) return;
    try { await api("POST", proposal(b.dataset.papprove) + "/approve", { confirm: g.locked }); done("Saved as a new version"); } catch (e) { msg(e.message, true); }
  }));
  $$("[data-pdismiss]").forEach((b) => (b.onclick = async () => {
    try { await api("DELETE", proposal(b.dataset.pdismiss)); done("Dismissed"); } catch (e) { msg(e.message, true); }
  }));
  $$("[data-pload]").forEach((b) => (b.onclick = () => { $("#glText").value = g.proposals.find((p) => p.id === b.dataset.pload).text; msg("Proposal loaded into the box"); }));
  $$("[data-close]").forEach((b) => (b.onclick = async () => { await api("DELETE", `/api/guidelines/${encodeURIComponent(id)}/concerns/${b.dataset.close}`); openGuideline(id); }));
  $$("[data-view]").forEach((b) => (b.onclick = () => { const h = g.history.find((x) => String(x.v) === b.dataset.view); if (h) { $("#glText").value = h.text; msg(`Version ${h.v} loaded - Save to use it again`); } }));
  $$("[data-draft]").forEach((b) => (b.onclick = async () => {
    const c = g.concerns.find((x) => x.id === b.dataset.draft);
    b.disabled = true; msg("Drafting…");
    try {
      const r = await api("POST", `/api/guidelines/${encodeURIComponent(id)}/draft`, { concern: c.concern });
      $("#glText").value = r.text; $("#glReason").value = (c.concern + " - " + r.what_changed).slice(0, 400);
      msg("Drafted: " + r.what_changed + " Read it, then Save.");
    } catch (e) { msg(e.message, true); } finally { b.disabled = false; }
  }));
}
