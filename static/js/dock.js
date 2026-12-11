// BHIM on every page: one "🧠 BHIM" button in the top bar.
// - Inside a video project it opens that video's BHIM panel (the project assistant, which hands bigger jobs to BHIM).
// - Everywhere else it opens a BHIM chat drawer that can start, stop, resume and change any video in the studio.
// The full chat page (Chat with BHIM) stays as it is; the drawer is hidden there.

let DOCK = { sid: localStorage.getItem("dockSid") || null, s: null, timer: null, sig: "" };

const dockWorking = () => ["planning", "running", "delivering"].includes(DOCK.s?.turn?.state);
const dockFile = (p) => `/bhim-files/${DOCK.sid}/files/${p.split("/").map(encodeURIComponent).join("/")}`;

function bhimButtonUpdate() {
  const b = $("#bhimBtn");
  if (!b) return;
  const onChat = document.body.dataset.view === "dashboard";
  b.hidden = onChat;
  const open = document.body.classList.contains(document.body.classList.contains("in-project") ? "as-open" : "dock-open");
  b.classList.toggle("on", open && !onChat);
}

function toggleBhim(force) {
  if (document.body.classList.contains("in-project")) {
    const open = force ?? !document.body.classList.contains("as-open");
    document.body.classList.toggle("as-open", open);
    localStorage.setItem("asOpen", open ? "1" : "");
    if (open) setTimeout(() => $("#asText")?.focus(), 50);
  } else {
    const open = force ?? !document.body.classList.contains("dock-open");
    document.body.classList.toggle("dock-open", open);
    localStorage.setItem("dockOpen", open ? "1" : "");
    if (open) { dockLoad(); setTimeout(() => $("#dockText")?.focus(), 50); } else clearTimeout(DOCK.timer);
  }
  bhimButtonUpdate();
}

async function dockLoad() {
  clearTimeout(DOCK.timer);
  if (!document.body.classList.contains("dock-open")) return;
  if (DOCK.sid) {
    try { DOCK.s = await api("GET", `/api/bhim/sessions/${DOCK.sid}`); }
    catch (e) { DOCK.sid = null; DOCK.s = null; localStorage.removeItem("dockSid"); }
  }
  dockRender();
  DOCK.timer = setTimeout(dockLoad, dockWorking() ? 2000 : 10000);
}

function dockRender() {
  const s = DOCK.s;
  const sig = JSON.stringify([DOCK.sid, s?.messages?.length, s?.turn, (s?.tasks || []).map((t) => t.status), (s?.approvals || []).map((a) => a.status)]);
  if (sig === DOCK.sig) return;
  DOCK.sig = sig;
  const box = $("#dockLog");
  const msgs = s?.messages || [];
  let html = msgs.length ? "" : `<div class="msg-a">Hi! I'm <b>BHIM</b>, available on every page. I can:
<ul><li><b>start</b> a new video ("make a 5 min horror story about…")</li>
<li><b>stop</b> anything running ("stop" / "roko" - instant, nothing more is spent)</li>
<li><b>resume</b>, start the next part, merge parts</li>
<li><b>change</b> any video: voice, script, style, images, music, intro…</li>
<li>make images, voice-overs, documents, research - anything else</li></ul>
<span class="meta">Approvals stay yours: each step still waits for your click in the video's page.</span></div>`;
  for (const m of msgs.slice(-40)) {
    if (m.role === "user") { html += `<div class="msg-u">${esc(m.text)}</div>`; continue; }
    const tasks = m.kind === "plan" ? (s.tasks || []).filter((t) => t.turn === m.turn && !t.parent) : [];
    const files = (m.files || []).map((p) => /\.(png|jpe?g|webp|gif)$/i.test(p)
      ? `<a href="${dockFile(p)}" target="_blank"><img src="${dockFile(p)}" title="${esc(p)}"></a>`
      : `<a class="chip" href="${dockFile(p)}" download>📎 ${esc(p.split("/").pop())}</a>`).join("");
    html += `<div class="msg-a ${m.kind === "error" ? "error" : ""}"><div class="md">${mdLite(m.text)}</div>
      ${tasks.length ? `<ul class="dock-tasks">${tasks.map((t) => `<li><span class="meta">${t.status === "Completed" ? "✓" : t.status === "Failed" ? "✕" : t.status === "In Progress" ? "…" : "○"}</span> ${esc(t.objective)}</li>`).join("")}</ul>` : ""}
      ${files ? `<div class="msg-thumbs">${files}</div>` : ""}
      ${(m.links || []).map((l) => `<a href="${esc(l.replace(/^\//, ""))}"><button class="small primary">🎬 Open in Video Studio</button></a>`).join(" ")}</div>`;
  }
  if ((s?.approvals || []).some((a) => a.status === "pending"))
    html += `<div class="msg-a">📦 BHIM needs your permission for a package. <a href="#chat/${esc(DOCK.sid)}">Open the full chat to decide ›</a></div>`;
  if (dockWorking()) html += `<div class="msg-a typing"><span class="dots"><span></span><span></span><span></span></span> ${esc(s.turn.message || "Working…")}</div>`;
  box.innerHTML = html;
  box.scrollTop = box.scrollHeight;
  $("#dockStop").hidden = !dockWorking();
  $("#dockFull").href = DOCK.sid ? `#chat/${DOCK.sid}` : "#chat";
  $("#dockHint").textContent = dockWorking() ? "BHIM is working - a new message is added as an instruction" : TOUCH ? "" : "Enter to send";
}

async function dockSend() {
  const t = $("#dockText");
  const text = t.value.trim();
  if (!text) return;
  t.value = "";
  try {
    if (!DOCK.sid) {
      const s = await api("POST", "/api/bhim/sessions");
      DOCK.sid = s.id;
      localStorage.setItem("dockSid", s.id);
    }
    // the page you're on helps BHIM understand "this" / "here"
    const page = ROUTE[0] === "new" ? "New video" : ROUTE[0] === "library" ? `Library (${ROUTE[1] || "all"})` : ROUTE[0];
    await api("POST", `/api/bhim/sessions/${DOCK.sid}/messages`, { text: text + (page && page !== "chat" ? `\n\n(sent from the ${page} page)` : ""), files: [] });
    DOCK.sig = "";
    dockLoad();
    setTimeout(() => { loadOverview(); }, 4000);
  } catch (e) { t.value = text; toast("⚠️ " + e.message); }
}

(function bindDock() {
  const top = $("#topbar");
  const btn = document.createElement("button");
  btn.id = "bhimBtn";
  btn.className = "small bhim-btn";
  btn.title = "Ask BHIM (⌘J)";
  btn.innerHTML = "🧠 BHIM";
  btn.onclick = () => toggleBhim();
  top.appendChild(btn);
  $("#dockClose").onclick = () => toggleBhim(false);
  $("#dockSend").onclick = dockSend;
  $("#dockNew").onclick = () => { DOCK.sid = null; DOCK.s = null; DOCK.sig = ""; localStorage.removeItem("dockSid"); dockRender(); $("#dockText").focus(); };
  $("#dockStop").onclick = async () => { try { await api("POST", `/api/bhim/sessions/${DOCK.sid}/cancel`); toast("Stopping BHIM…"); } catch (e) { toast("⚠️ " + e.message); } };
  $("#dockText").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !TOUCH) { e.preventDefault(); dockSend(); } });
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") { e.preventDefault(); if (document.body.dataset.view !== "dashboard") toggleBhim(); }
  });
  if ((localStorage.getItem("dockOpen") && innerWidth > 1100) || new URLSearchParams(location.search).has("bhim")) document.body.classList.add("dock-open");
  window.addEventListener("hashchange", () => setTimeout(() => { bhimButtonUpdate(); if (document.body.classList.contains("dock-open")) dockLoad(); }, 0));
  setTimeout(() => { bhimButtonUpdate(); dockLoad(); }, 0);
})();
