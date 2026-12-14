// The content calendar and "Ask about your channel" (Grow).
let PLAN = [], THREAD = [];

function planningCards() {
  return `<div id="calendarBox" class="card"></div><div id="askBox" class="card"></div>`;
}

const PLAN_PILL = { published: "ok", ready: "ok", making: "wait", late: "bad", planned: "" };

function drawCalendar() {
  const box = $("#calendarBox");
  if (!box) return;
  box.innerHTML = `<h3>🗓 Content calendar</h3><div class="meta">Your plan. Nothing is made or bought from it.</div>
    ${PLAN.map((e) => `<div class="row prod-row" style="flex-wrap:wrap"><input type="date" class="small" data-pdate="${esc(e.id)}" value="${esc(e.date)}">
      <input class="grow" data-ptitle="${esc(e.id)}" value="${esc(e.title)}" maxlength="200" title="${esc(e.note || "")}">
      <select class="small" data-pslug="${esc(e.id)}" aria-label="Studio video"><option value="">no video yet</option>${(OVERVIEW.projects || []).map((p) => `<option value="${esc(p.slug)}" ${p.slug === e.slug ? "selected" : ""}>${esc(projectTitle(p).slice(0, 40))}</option>`).join("")}</select>
      <span class="pill ${PLAN_PILL[e.status]}">${esc(e.status)}</span><button class="small ghost" data-premove="${esc(e.id)}" aria-label="Remove">✕</button></div>`).join("")
      || `<div class="meta" style="margin:8px 0">Nothing planned.</div>`}
    <div class="row" style="margin-top:8px;flex-wrap:wrap"><input type="date" id="planDate" class="small"><input id="planTitle" class="grow" placeholder="What will you publish?" maxlength="200">
      <button class="small" id="planAdd">Add</button><button class="small ghost" id="planSuggest" title="The best-scoring stories already found, one a week. No AI is used.">Suggest from found stories</button></div>`;
  const call = async (method, path, body, said) => {
    try { const r = await api(method, path, body); PLAN = r.entries; drawCalendar(); if (said) toast(said(r)); }
    catch (e) { toast("⚠️ " + e.message); drawCalendar(); }
  };
  $("#planAdd").onclick = () => call("POST", "/api/calendar", { date: $("#planDate").value, title: $("#planTitle").value });
  $("#planSuggest").onclick = () => call("POST", "/api/calendar/suggest", {}, (r) => r.added ? `${r.added} added` : "No unplanned stories - find stories first");
  $$("[data-pdate]").forEach((b) => (b.onchange = () => call("PATCH", `/api/calendar/${b.dataset.pdate}`, { date: b.value })));
  $$("[data-ptitle]").forEach((b) => (b.onchange = () => call("PATCH", `/api/calendar/${b.dataset.ptitle}`, { title: b.value })));
  $$("[data-pslug]").forEach((b) => (b.onchange = () => call("PATCH", `/api/calendar/${b.dataset.pslug}`, { slug: b.value })));
  $$("[data-premove]").forEach((b) => (b.onclick = () => confirm("Remove this from the calendar?") && call("DELETE", `/api/calendar/${b.dataset.premove}`)));
}

function drawAsk() {
  const box = $("#askBox");
  if (!box) return;
  box.innerHTML = `<h3>💬 Ask about your channel</h3><div class="meta">Answered only from what the studio has stored, with the records it used. One paid AI call a question.</div>
    ${THREAD.map((t) => `<div class="ask-turn"><div><b>${esc(t.question)}</b></div>
      ${t.points.map((p) => `<div class="tip info"><div class="grow">${esc(p.text)}<div class="meta">${p.sources.map((s) => /^https:\/\//.test(s.source) ? `<a href="${esc(s.source)}" target="_blank" rel="noopener">${esc(s.title)}</a>` : `<span title="${esc(s.source)}">${esc(s.kind)}: ${esc(s.title)}</span>`).join(" · ")}</div></div></div>`).join("")}
      ${t.not_in_records ? `<div class="meta">${esc(t.not_in_records)}</div>` : ""}${t.dropped ? `<div class="meta">${t.dropped} point${t.dropped === 1 ? "" : "s"} left out: not backed by a stored record.</div>` : ""}</div>`).join("")}
    <div class="row" style="margin-top:8px"><input id="askIn" class="grow" placeholder="e.g. Which genre has done best?" maxlength="500"><button class="small" id="askGo">Ask (paid)</button></div>`;
  const go = async () => {
    const question = $("#askIn").value.trim();
    if (!question) return;
    $("#askGo").disabled = true;
    try {
      const r = await api("POST", "/api/strategy/ask", { question, earlier: THREAD.at(-1)?.question || "" });
      THREAD = [...THREAD, { question, ...r }].slice(-6);
      drawAsk();
    } catch (e) { toast("⚠️ " + e.message); $("#askGo").disabled = false; }
  };
  $("#askGo").onclick = go;
  $("#askIn").onkeydown = (e) => { if (e.key === "Enter") go(); };
}

async function loadPlanning() {
  if (!$("#calendarBox")) return;
  drawAsk();
  try { PLAN = (await api("GET", "/api/calendar")).entries; } catch (e) { return; }
  drawCalendar();
}
