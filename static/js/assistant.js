// The Video Assistant chat panel (and BHIM inside it).
// ------------------------------------------------------------------ Video Assistant (chat panel)

let asSig = "";
let pendingFiles = [];   // [{id, name, mime, path}] uploaded, waiting to be sent
let asBusy = false;

function renderAssistant(force = false) {
  if (!data) return;
  const log = data.assistant || [];
  const sig = JSON.stringify([log.length, log.map((m) => (m.proposals || []).map((p) => p.status)), asBusy, data.job?.state, bhimState]);
  if (!force && sig === asSig) return;
  asSig = sig;
  const box = $("#asLog");
  const ups = Object.fromEntries((Array.isArray(data.attachments) ? data.attachments : []).map((u) => [u.id, u]));
  const thumbs = (ids) => (ids || []).map((id) => ups[id]).filter(Boolean).map((u) => u.mime.startsWith("image/")
    ? `<img src="${file(u.path)}" title="${esc(u.name)}">` : `<span class="chip">📎 ${esc(u.name)}</span>`).join("");
  box.innerHTML = (log.length ? "" : `<div class="msg-a">Hi! I'm BHIM, working on this video. Tell me what to change, or say "stop" to stop what's running:
voice, pronunciations, length, audience, requirements, script scenes, visual style, characters or any shot.
Attach an image (style or character reference, or a replacement image), audio (background music) or a PDF/text file (reference material).

Anything that costs money, deletes files or approves a step shows up as a button for you to confirm.

Things I can't do myself (new or edited images, music, a custom intro, research, captions, documents…) I hand to 🧠 BHIM, who reports back here.</div>`)
    + log.map((m) => m.from === "bhim" ? bhimMsg(m) : m.role === "user"
      ? `<div class="msg-u">${esc(m.text)}${m.uploads?.length ? `<div class="msg-thumbs">${thumbs(m.uploads)}</div>` : ""}</div>`
      : `<div class="msg-a">${esc(m.text || "Done.")}
          ${m.applied?.length ? `<ul>${m.applied.map((a) => `<li>✓ ${esc(a)}</li>`).join("")}</ul>` : ""}
          ${(m.proposals || []).map((p) => `<div class="proposal ${p.status}">
            <div><b>${esc(p.label)}</b>${p.args?.shot_id ? ` · shot ${esc(p.args.shot_id)}` : ""}${p.args?.scene_id ? ` · scene ${esc(p.args.scene_id)}` : ""}</div>
            ${p.reason || p.args?.feedback ? `<div class="meta">${esc(p.reason || "")}${p.args?.feedback ? ` - “${esc(p.args.feedback)}”` : ""}</div>` : ""}
            ${p.status === "pending" ? `<div class="row"><button class="small primary" data-pconfirm="${p.id}">✓ Do it</button>
              <button class="small" data-pdismiss="${p.id}">Dismiss</button></div>` : `<div class="meta">${p.status === "done" ? "✓ done" : "dismissed"}</div>`}
          </div>`).join("")}</div>`).join("")
    + (asBusy ? `<div class="msg-a typing">Thinking…</div>` : "");
  box.scrollTop = box.scrollHeight;
  renderBhimStrip();
  $$("[data-pconfirm]", box).forEach((b) => (b.onclick = () => decide(b.dataset.pconfirm, "confirm")));
  $$("[data-pdismiss]", box).forEach((b) => (b.onclick = () => decide(b.dataset.pdismiss, "dismiss")));
  renderPendingFiles();
}

function renderPendingFiles() {
  $("#asFiles").innerHTML = pendingFiles.map((f, i) => `<span class="chip">📎 ${esc(f.name)} <a href="#" data-unfile="${i}">✕</a></span>`).join("");
  $$("[data-unfile]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); pendingFiles.splice(+a.dataset.unfile, 1); renderPendingFiles(); }));
}

async function decide(pid, decision) {
  const p = (data.assistant || []).flatMap((m) => m.proposals || []).find((x) => x.id === pid);
  if (decision === "confirm" && p && ["approve_final", "back_to_script"].includes(p.action)
      && !confirm(p.action === "approve_final"
        ? "Approve the final video? No files are deleted."
        : "Go back to the script? The shot plan and test picture are made again afterwards.")) return;
  await act(() => api("POST", `/api/projects/${current}/assistant/proposals/${pid}/${decision}`),
    decision === "confirm" ? "Done - running it now…" : "Dismissed");
  renderAssistant(true);
}

function readAsDataURL(f) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(f); });
}

async function attachFiles(files) {
  for (const f of files) {
    if (f.size > 20 * 1024 * 1024) { toast(`⚠️ ${f.name} is over 20 MB`); continue; }
    try {
      $("#asHint").textContent = `Uploading ${f.name}…`;
      const u = await api("POST", `/api/projects/${current}/assistant/upload`,
        { name: f.name, mime: f.type || "application/octet-stream", data: await readAsDataURL(f) });
      pendingFiles.push(u);
    } catch (e) { toast("⚠️ " + e.message); }
  }
  $("#asHint").textContent = TOUCH ? "" : "Enter to send · Shift+Enter for a new line";
  renderPendingFiles();
}

async function sendAssistant() {
  const text = $("#asText").value.trim();
  if ((!text && !pendingFiles.length) || asBusy || !current) return;
  const ids = pendingFiles.map((f) => f.id);
  // show the message right away
  data.assistant = [...(data.assistant || []), { role: "user", text, uploads: ids }];
  $("#asText").value = "";
  pendingFiles = [];
  asBusy = true;
  renderAssistant(true);
  try {
    await api("POST", `/api/projects/${current}/assistant`, { message: text, upload_ids: ids });
  } catch (e) {
    toast("⚠️ " + e.message);
  }
  asBusy = false;
  await refresh(true);
  renderAssistant(true);
}

(function bindAssistant() {
  const setOpen = (open) => { document.body.classList.toggle("as-open", open); localStorage.setItem("asOpen", open ? "1" : ""); };
  // wide screens remember the panel; on tablets/phones it covers the page, so it starts closed
  setOpen(innerWidth > 1100 && localStorage.getItem("asOpen") !== "");
  $("#asOpen").onclick = () => setOpen(true);
  $("#asClose").onclick = () => { setOpen(false); if (window.bhimButtonUpdate) bhimButtonUpdate(); };
  $("#asSend").onclick = sendAssistant;
  $("#asText").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !TOUCH) { e.preventDefault(); sendAssistant(); }
  });
  $("#asFile").onchange = (e) => { attachFiles([...e.target.files]); e.target.value = ""; };
  // paste or drop files straight into the panel
  $("#asText").addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) { e.preventDefault(); attachFiles(files); }
  });
  const panel = $("#assistant");
  panel.addEventListener("dragover", (e) => e.preventDefault());
  panel.addEventListener("drop", (e) => { e.preventDefault(); attachFiles([...e.dataTransfer.files]); });
})();

// ------------------------------------------------------------------ BHIM in the Video Assistant panel

let bhimState = "";
let bhimTimer = null;

function bhimMsg(m) {
  if (m.role === "user") {
    return `<div class="msg-a msg-bhim"><div class="meta">🧠 BHIM asked the assistant</div>${esc(m.text)}</div>`;
  }
  const url = (p) => `/bhim-files/${m.bhim_session}/files/${p.split("/").map(encodeURIComponent).join("/")}`;
  const files = (m.files || []).map((p) => /\.(png|jpe?g|webp|gif)$/i.test(p)
    ? `<a href="${url(p)}" target="_blank"><img src="${url(p)}" title="${esc(p)}"></a>`
    : `<a class="chip" href="${url(p)}" download>📎 ${esc(p.split("/").pop())}</a>`).join("");
  return `<div class="msg-a msg-bhim"><div class="meta">🧠 BHIM${m.kind === "plan" ? " - plan" : m.kind === "error" ? " - problem" : ""}</div>${esc(m.text)}
    ${files ? `<div class="msg-thumbs">${files}</div>` : ""}</div>`;
}

function renderBhimStrip() {
  const el = $("#asBhim");
  const sid = data?.bhim_session;
  if (!el) return;
  el.hidden = !sid;
  if (!sid) return;
  const working = ["planning", "running", "delivering"].includes(bhimState);
  el.innerHTML = `🧠 ${working ? "<b>BHIM is working on it…</b>" : "Linked BHIM chat"}
    <a href="#dashboard" id="openBhim">Open BHIM chat ›</a>`;
  $("#openBhim").onclick = () => { if (window.openBhimChat) window.openBhimChat(sid); };
}

async function pollBhim() {
  clearTimeout(bhimTimer);
  const sid = data?.bhim_session;
  if (sid && current && !document.hidden) {             // a hidden tab asks nothing; it asks at once when shown again
    try {
      const s = await api("GET", `/api/bhim/sessions/${sid}`);
      const st = s.turn?.state || "idle";
      if (st !== bhimState) { bhimState = st; await refresh(true); }
    } catch (e) { /* chat may be gone */ }
  }
  const working = ["planning", "running", "delivering"].includes(bhimState);
  bhimTimer = setTimeout(pollBhim, working ? 2500 : 10000);
}
setTimeout(pollBhim, 1500);
document.addEventListener("visibilitychange", () => { if (!document.hidden) pollBhim(); });

