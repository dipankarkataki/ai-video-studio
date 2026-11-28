// BHIM Studio dashboard - uses $, $$, esc, api, toast from app.js
const VIEWS = { dashboard: "🏠 Dashboard", studio: "🎬 Video Studio", files: "📁 Files", tools: "🛠️ Tools", channels: "📺 Channels",
  spend: "💰 Spend", trash: "🗑️ Trash", health: "🩺 System check", agents: "🤖 Agents" };
const AGENT_META = {
  content_writer: ["✍️", "Content Writer"], media: ["🎨", "Media"], creator: ["🎬", "Creator"],
  tools_manager: ["🛠️", "Tools Manager"], bhim: ["🧠", "BHIM"],
};
const CHIPS = [
  ["🎬", "Make a 2-minute Hindi horror story video about a haunted railway station"],
  ["📘", "Write a 5-chapter illustrated kids e-book in Hindi about a brave little elephant (PDF + EPUB)"],
  ["📊", "Create an Excel monthly budget template for a family of four with formulas and a summary sheet"],
  ["🔎", "Fact-check this claim and explain what's true: 'NASA confirmed the Earth will go dark for 6 days'"],
  ["🎙️", "Create a warm Hindi voice-over saying: नमस्ते दोस्तों, मेरे चैनल में आपका स्वागत है"],
  ["🖼️", "Design a minimal SVG logo for a channel called 'Gyaan Yatra'"],
];

let SID = localStorage.getItem("bhimSid") || null;
let S = null;              // current session
let bhimPoll = null;
let pending = [];          // uploaded files waiting to be sent
let lastSig2 = "";

// ------------------------------------------------------------------ router & dropdown

function showView(v) {
  if (!VIEWS[v]) v = "dashboard";
  document.body.dataset.view = v;
  $("#navLabel").textContent = VIEWS[v];
  $$("#navMenu a").forEach((a) => a.classList.toggle("on", a.dataset.view === v));
  if (v === "files") renderFilesPage();
  if (v === "tools") renderToolsPage();
  if (v === "agents") renderAgentsPage();
  if (v === "channels" && window.renderChannelsPage) renderChannelsPage();
  if (v === "spend") renderSpendPage();
  if (v === "trash") renderTrashPage();
  if (v === "health") renderHealthPage();
  if (v === "dashboard") { loadChats(); if (SID) openChat(SID, true); }
}

function route() {
  const h = location.hash.replace("#", "");
  const hasProject = new URLSearchParams(location.search).get("p");
  showView(h || (hasProject ? "studio" : "dashboard"));
}

(function nav() {
  const btn = $("#navBtn"), menu = $("#navMenu");
  const open = (o) => { menu.hidden = !o; btn.setAttribute("aria-expanded", String(o)); if (o) $("a", menu).focus(); };
  btn.onclick = (e) => { e.stopPropagation(); open(menu.hidden); };
  document.addEventListener("click", (e) => { if (!$("#navdrop").contains(e.target)) open(false); });
  menu.addEventListener("keydown", (e) => {
    const items = $$("a", menu), i = items.indexOf(document.activeElement);
    if (e.key === "Escape") { open(false); btn.focus(); }
    if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
  });
  $$("a", menu).forEach((a) => (a.onclick = () => open(false)));
  window.addEventListener("hashchange", route);
})();

// ------------------------------------------------------------------ welcome

function greet() {
  const h = new Date().getHours();
  const part = h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
  const name = localStorage.getItem("bhimName");
  $("#greet").innerHTML = `${part}${name ? `, <span class="name">${esc(name)}</span>` : ""} 🙏
    <button class="small" id="setName">${name ? "✎" : "What should I call you?"}</button>`;
  $("#setName").onclick = () => {
    const n = prompt("What should BHIM call you?", name || "");
    if (n !== null) { localStorage.setItem("bhimName", n.trim().slice(0, 40)); greet(); }
  };
}

function renderChips() {
  $("#chips").innerHTML = CHIPS.map(([e, t], i) => `<button data-chip="${i}">${e} ${esc(t.length > 52 ? t.slice(0, 50) + "…" : t)}</button>`).join("");
  $$("[data-chip]").forEach((b) => (b.onclick = () => { $("#prompt").value = CHIPS[+b.dataset.chip][1]; autosize(); $("#prompt").focus(); }));
}

function autosize() { const t = $("#prompt"); t.style.height = "auto"; t.style.height = Math.min(280, t.scrollHeight) + "px"; }

// ------------------------------------------------------------------ chats

async function loadChats() {
  const list = await api("GET", "/api/bhim/sessions");
  $("#chats").innerHTML = list.length ? list.map((c) => `
    <div class="chat-item ${c.id === SID ? "on" : ""}" data-sid="${c.id}">
      <span class="dot ${["planning", "running", "delivering"].includes(c.state) ? "run" : ""}"></span>
      <span class="t">${esc(c.title)}</span><button class="x" data-del="${c.id}" title="Delete chat">✕</button></div>`).join("")
    : `<div class="meta">Your chats with BHIM appear here.</div>`;
  $$(".chat-item").forEach((el) => (el.onclick = (e) => { if (!e.target.dataset.del) openChat(el.dataset.sid); }));
  $$("[data-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this chat and all its files?")) return;
    try { await api("DELETE", `/api/bhim/sessions/${b.dataset.del}`); } catch (e) { return toast("⚠️ " + e.message); }
    if (b.dataset.del === SID) newChat(); else loadChats();
  }));
}

function newChat() {
  SID = null; S = null; pending = []; lastSig2 = "";
  localStorage.removeItem("bhimSid");
  document.body.classList.remove("chatting");
  placeComposer();
  $("#thread").innerHTML = "";
  renderPending(); renderAgents(); loadChats(); $("#prompt").focus();
}

async function ensureChat() {
  if (SID) return SID;
  const s = await api("POST", "/api/bhim/sessions");
  SID = s.id; localStorage.setItem("bhimSid", SID);
  return SID;
}

async function openChat(sid, quiet) {
  SID = sid; localStorage.setItem("bhimSid", sid); lastSig2 = "";
  try { S = await api("GET", `/api/bhim/sessions/${sid}`); }
  catch (e) { if (!quiet) toast("⚠️ " + e.message); return newChat(); }
  renderThread(); loadChats(); schedule();
}

const working = () => S && ["planning", "running", "delivering"].includes(S.turn?.state);

function schedule() {
  clearTimeout(bhimPoll);
  if (!SID || document.body.dataset.view !== "dashboard") return;
  bhimPoll = setTimeout(async () => {
    try { S = await api("GET", `/api/bhim/sessions/${SID}`); renderThread(); } catch (e) { /* keep polling */ }
    if (!working()) loadChats();
    schedule();
  }, working() ? 1500 : 8000);
}

// ------------------------------------------------------------------ sending

async function send() {
  const text = $("#prompt").value.trim();
  if (!text) return toast("Tell BHIM what you'd like to create");
  try {
    await ensureChat();
    const r = await api("POST", `/api/bhim/sessions/${SID}/messages`, { text, files: pending.map((f) => f.path) });
    if (r.queued_as_instruction) toast("Added as an instruction to the work in progress");
    $("#prompt").value = ""; pending = []; renderPending(); autosize();
    await openChat(SID, true);
  } catch (e) { toast("⚠️ " + e.message); }
}

async function attach(files) {
  try { await ensureChat(); } catch (e) { return toast("⚠️ " + e.message); }
  for (const f of files) {
    $("#promptHint").textContent = `Uploading ${f.name}…`;
    const fd = new FormData(); fd.append("file", f);
    const res = await fetch(`/api/bhim/sessions/${SID}/upload`, { method: "POST", body: fd });
    const j = await res.json().catch(() => ({}));
    if (res.ok) pending.push(j); else toast("⚠️ " + (j.detail || res.statusText));
  }
  $("#promptHint").textContent = "Enter to send · Shift+Enter for a new line";
  renderPending();
}

function renderPending() {
  $("#promptFiles").innerHTML = pending.map((f, i) => `<span class="fchip">📎 ${esc(f.name)}<a href="#" data-unp="${i}">✕</a></span>`).join("");
  $$("[data-unp]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); pending.splice(+a.dataset.unp, 1); renderPending(); }));
}

// ------------------------------------------------------------------ rendering the conversation

function mdLite(t) {
  const lines = esc(t || "").split("\n");
  let html = "", list = null;
  const inline = (s) => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^*])\*(?!\*)(.+?)\*/g, "$1<i>$2</i>")
    .replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  for (const l of lines) {
    const m = l.match(/^\s*([-*•]|\d+[.)])\s+(.*)/);
    if (m) { const tag = /\d/.test(m[1]) ? "ol" : "ul"; if (list !== tag) { if (list) html += `</${list}>`; html += `<${tag}>`; list = tag; } html += `<li>${inline(m[2])}</li>`; continue; }
    if (list) { html += `</${list}>`; list = null; }
    const h = l.match(/^(#{1,4})\s+(.*)/);
    if (h) html += `<h4>${inline(h[2])}</h4>`;
    else if (l.trim()) html += `<p>${inline(l)}</p>`;
  }
  return html + (list ? `</${list}>` : "");
}

const bfile = (p) => `/bhim-files/${SID}/files/${p.split("/").map(encodeURIComponent).join("/")}`;
const ICON = { document: "📄", data: "📊", vector: "✒️", other: "📦", audio: "🎵", video: "🎞️", image: "🖼️" };

function fileCard(path) {
  const f = (S.files || []).find((x) => x.path === path) || { path, name: path.split("/").pop(), kind: "other", size: 0 };
  const u = bfile(path);
  const pv = f.kind === "image" || f.name.endsWith(".svg") ? `<img src="${u}" loading="lazy">`
    : f.kind === "video" ? `<video src="${u}" controls preload="metadata"></video>`
    : f.kind === "audio" ? `<audio src="${u}" controls preload="none"></audio>`
    : `<span>${ICON[f.kind] || "📦"}</span>`;
  return `<div class="out"><div class="pv">${pv}</div><div class="info"><span class="n" title="${esc(f.name)}">${esc(f.name)}</span>
    <span class="meta">${fmtSize(f.size || 1)}</span><a href="${u}" target="_blank" title="Open">↗</a><a href="${u}" download="${esc(f.name)}" title="Download">⬇️</a></div></div>`;
}

function taskHTML(t, all) {
  const [emo, nm] = AGENT_META[t.agent] || ["•", t.agent];
  const subs = (t.subtasks || []).map((id) => all.find((x) => x.id === id)).filter(Boolean);
  const r = t.result || {};
  const log = (t.log || []).map((l) => l.text).join("\n");
  return `<div class="task"><div class="row"><span class="ag">${emo} ${nm}</span><span class="grow obj">${esc(t.objective)}</span>
      <span class="st s-${t.status.replace(/\s/g, "")}">${esc(t.status)}</span></div>
    ${r.summary ? `<div class="meta" style="margin-top:4px">${esc(r.summary)}</div>` : ""}
    ${r.validation && !r.validation.ok && r.validation.problems?.length ? `<div class="err">Review: ${esc(r.validation.problems.join("; "))}</div>` : ""}
    ${t.link ? `<div class="links"><a href="${esc(t.link)}"><button class="small primary">🎬 Open in Video Studio</button></a></div>` : ""}
    ${subs.length ? `<div class="sub">${subs.map((x) => taskHTML(x, all)).join("")}</div>` : ""}
    ${log ? `<details ${t.status === "In Progress" ? "open" : ""}><summary>Activity (${(t.log || []).length})</summary><pre>${esc(log)}</pre></details>` : ""}</div>`;
}

function renderThread() {
  if (!S) return;
  const sig = JSON.stringify([S.messages.length, S.tasks.map((t) => [t.status, (t.log || []).length]), S.turn, S.files.length,
    (S.approvals || []).map((a) => a.status)]);
  if (sig === lastSig2) return;
  lastSig2 = sig;
  const firstPaint = !document.body.classList.contains("chatting");
  document.body.classList.toggle("chatting", S.messages.length > 0);
  placeComposer();
  const grew = S.messages.length !== (renderThread.count || 0);
  renderThread.count = S.messages.length;
  const all = S.tasks;
  let html = "";
  for (const m of S.messages) {
    if (m.role === "user") {
      html += `<div class="m-user ${m.steer ? "steer" : ""}">${m.steer ? `<span class="steer-tag">↪ instruction while working</span>` : ""}${esc(m.text)}
        ${(m.files || []).length ? `<div class="meta" style="color:#fff">📎 ${m.files.map(esc).join(", ")}</div>` : ""}</div>`;
      continue;
    }
    const tasks = m.kind === "plan" ? all.filter((t) => t.turn === m.turn && !t.parent) : [];
    html += `<div class="m-bhim"><div class="av">भ</div><div class="m-body ${m.kind === "error" ? "error" : ""}">
      <div class="md">${mdLite(m.text)}</div>
      ${tasks.length ? `<div class="plan">${tasks.map((t) => taskHTML(t, all)).join("")}</div>` : ""}
      ${(m.links || []).length ? `<div class="links">${m.links.map((l) => `<a href="${esc(l)}"><button class="small primary">🎬 Open in Video Studio</button></a>`).join("")}</div>` : ""}
      ${(m.files || []).length ? `<div class="outs">${m.files.map(fileCard).join("")}</div>
        <div class="links"><a href="/api/bhim/sessions/${SID}/download.zip"><button class="small">⬇️ Download all (.zip)</button></a></div>` : ""}
    </div></div>`;
  }
  for (const a of (S.approvals || []).filter((x) => x.status === "pending")) {
    html += `<div class="m-bhim"><div class="av">भ</div><div class="m-body approval"><b>📦 Permission needed:</b> the Tools Manager
      wants to install the Python package <code>${esc(a.package)}</code>, which is not on the vetted list.
      <div class="meta" style="margin:6px 0">Why: ${esc(a.reason)} · <a href="https://pypi.org/project/${encodeURIComponent(a.package)}/" target="_blank" rel="noopener">view on PyPI ↗</a></div>
      <div class="row"><button class="primary small" data-appr="${a.id}">✓ Approve install</button>
        <button class="small" data-decl="${a.id}">Decline</button></div></div></div>`;
  }
  if (working()) html += `<div class="m-bhim"><div class="av">भ</div><div class="m-body thinking"><span class="dots"><span></span><span></span><span></span></span>
    ${esc(S.turn.message || "Working…")}</div></div>`;
  $("#thread").innerHTML = html;
  $$("[data-appr], [data-decl]").forEach((b) => (b.onclick = async () => {
    const ok = !!b.dataset.appr;
    b.disabled = true;
    if (ok) toast("Installing… this can take a minute");
    try { await api("POST", `/api/bhim/sessions/${SID}/approvals/${b.dataset.appr || b.dataset.decl}/${ok ? "approve" : "decline"}`); }
    catch (e) { toast("⚠️ " + e.message); }
    lastSig2 = ""; openChat(SID, true);
  }));
  $("#stopBtn").hidden = !working();
  $("#promptHint").textContent = working() ? "BHIM is working - anything you send now is added as an instruction" : "Enter to send · Shift+Enter for a new line";
  renderAgents();
  if (working() || grew) scrollToLatest(firstPaint ? "auto" : "smooth");
}

function renderAgents() {
  const active = new Set((S?.tasks || []).filter((t) => t.status === "In Progress").map((t) => t.agent));
  $("#agentStrip").innerHTML = ["content_writer", "media", "creator", "tools_manager"].map((a) =>
    `<span class="agent-pill ${active.has(a) ? "busy" : ""}"><span class="dot ${active.has(a) ? "run" : ""}"></span>${AGENT_META[a][0]} ${AGENT_META[a][1]}</span>`).join("")
    + `<span class="agent-pill ${working() ? "busy" : ""}"><span class="dot ${working() ? "run" : ""}"></span>🧠 BHIM ${working() ? "· " + esc(S.turn.state) : "· ready"}</span>`;
}

// prompt box: under the welcome on a fresh chat, docked at the bottom (under the conversation) once chatting
function placeComposer() {
  const chatting = document.body.classList.contains("chatting");
  const target = chatting ? $("#dock") : $("#hero");
  const card = $("#promptCard"), strip = $("#agentStrip");
  if (card.parentElement !== target) {
    const hadFocus = document.activeElement === $("#prompt");
    if (chatting) { target.append(card, strip); }
    else { $("#chips").before(card); $("#chips").after(strip); }
    if (hadFocus) $("#prompt").focus();
  }
}

function scrollToLatest(behavior = "smooth") {
  requestAnimationFrame(() => window.scrollTo({ top: document.body.scrollHeight, behavior }));
}

// ------------------------------------------------------------------ other pages

async function renderFilesPage() {
  const list = await api("GET", "/api/bhim/sessions");
  const chats = await Promise.all(list.map((c) => api("GET", `/api/bhim/sessions/${c.id}`)));
  const withFiles = chats.filter((c) => c.files.length);
  $("#filesPage").innerHTML = `<h1>📁 Files</h1><div class="sub">Everything you uploaded and BHIM's agents created, by chat. Video Studio projects have their own Downloads card.</div>
    ${withFiles.length ? withFiles.map((c) => `<div class="card"><div class="row"><b class="grow">${esc(c.title)}</b>
        <a href="#dashboard" data-open="${c.id}"><button class="small">Open chat</button></a>
        <a href="/api/bhim/sessions/${c.id}/download.zip"><button class="small">⬇️ ZIP</button></a></div>
        <table class="tbl" style="margin-top:8px">${c.files.slice().reverse().map((f) => `<tr><td>${ICON[f.kind] || "📦"} ${esc(f.name)}</td>
          <td class="meta">${esc(f.by)}</td><td class="meta">${fmtSize(f.size)}</td>
          <td><a href="/bhim-files/${c.id}/files/${f.path.split("/").map(encodeURIComponent).join("/")}" download="${esc(f.name)}">⬇️ Download</a></td></tr>`).join("")}</table></div>`).join("")
      : `<div class="empty">No files yet - ask BHIM to create something.</div>`}`;
  $$("[data-open]").forEach((a) => (a.onclick = () => { SID = a.dataset.open; localStorage.setItem("bhimSid", SID); }));
}

async function renderToolsPage() {
  const list = await api("GET", "/api/bhim/tools");
  const row = (t) => `<tr><td><b>${esc(t.name)}</b>${t.dynamic ? ` <span class="tag">v${t.version ?? 1}</span> <span class="tag">${t.tested ? "✓ tested" : "untested"}</span>` : ""}</td>
    <td>${esc(t.description)}</td><td>${t.agents.map((a) => `<span class="tag">${(AGENT_META[a] || ["", a])[1]}</span>`).join("")}</td>
    <td>${t.dynamic ? `<button class="small danger" data-rmtool="${esc(t.name)}">Remove</button>` : ""}</td></tr>`;
  const made = list.filter((t) => t.dynamic), built = list.filter((t) => !t.dynamic);
  $("#toolsPage").innerHTML = `<h1>🛠️ Tools</h1><div class="sub">Built-in tools, plus tools the Tools Manager Agent wrote, tested in a sandbox and registered.</div>
    <h2>Made by the Tools Manager (${made.length})</h2>
    ${made.length ? `<table class="tbl">${made.map(row).join("")}</table>` : `<div class="meta">None yet - when an agent needs something new, the Tools Manager builds it.</div>`}
    <h2>Built-in (${built.length})</h2><table class="tbl">${built.map(row).join("")}</table>
    <h2>📦 Python packages</h2><div class="meta">The Tools Manager installs proven packages instead of writing capabilities itself. Vetted ones install automatically; anything else asks for your approval in the chat.</div>
    <div id="pkgBox" class="meta">Loading…</div>`;
  api("GET", "/api/bhim/packages").then((p) => {
    const inst = Object.entries(p.installed);
    $("#pkgBox").innerHTML = `<p><b>Installed by agents:</b> ${inst.length ? inst.map(([k, m]) => `<span class="tag">${esc(k)}</span>`).join("") : "none yet"}</p>
      <p><b>Vetted (auto-install):</b> ${Object.entries(p.vetted).map(([k, v]) => `<span class="tag" title="${esc(v)}">${esc(k)}</span>`).join("")}</p>`;
  });
  $$("[data-rmtool]").forEach((b) => (b.onclick = async () => {
    if (!confirm(`Remove the tool "${b.dataset.rmtool}"?`)) return;
    await api("DELETE", `/api/bhim/tools/${b.dataset.rmtool}`); renderToolsPage();
  }));
}

async function renderAgentsPage() {
  const list = await api("GET", "/api/bhim/agents");
  $("#agentsPage").innerHTML = `<h1>🤖 Agents</h1><div class="sub">You talk to BHIM. BHIM plans the work, briefs these agents, checks every result and delivers it.</div>
    <div class="cards">${list.map((a) => `<div class="acard"><div class="big">${a.emoji}</div><h3>${esc(a.name)}</h3>
      <div class="meta">${esc(a.about)}</div><div style="margin-top:10px">${a.tools.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</div></div>`).join("")}</div>`;
}

// ------------------------------------------------------------------ boot

(function bootBhim() {
  greet(); renderChips(); renderAgents(); placeComposer();
  $("#sendBtn").onclick = send;
  $("#newChat").onclick = newChat;
  $("#stopBtn").onclick = async () => { await api("POST", `/api/bhim/sessions/${SID}/cancel`); toast("Stopping…"); };
  $("#prompt").addEventListener("input", autosize);
  $("#prompt").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  $("#promptFile").onchange = (e) => { attach([...e.target.files]); e.target.value = ""; };
  $("#prompt").addEventListener("paste", (e) => { const f = [...(e.clipboardData?.files || [])]; if (f.length) { e.preventDefault(); attach(f); } });
  $("#promptCard").addEventListener("dragover", (e) => e.preventDefault());
  $("#promptCard").addEventListener("drop", (e) => { e.preventDefault(); attach([...e.dataTransfer.files]); });
  const origSchedule = schedule;
  window.addEventListener("hashchange", () => { if (document.body.dataset.view === "dashboard") origSchedule(); });
  route();
})();

// open a chat from elsewhere (e.g. the Video Assistant panel's "Open BHIM chat")
window.openBhimChat = (sid) => { SID = sid; localStorage.setItem("bhimSid", sid); lastSig2 = ""; location.hash = "#dashboard"; };
