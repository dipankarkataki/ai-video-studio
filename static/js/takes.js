// The Takes tab: compare every take of a picture, voice-over or clip; approve, lock, and go back to an earlier one.
let TAKES = { slug: null, slots: [], path: null, detail: null };

const pad3 = (n) => String(n).padStart(3, "0");
const shotFile = (sh, kind) => `${kind === "clip" ? "video" : "images"}/scene-${pad3(sh.scene)}-part-${pad3(sh.part)}.${kind === "clip" ? "mp4" : "png"}`;
const voiceFile = (sceneId) => `audio/scene-${pad3(sceneId)}.wav`;
const isLocked = (path) => (data.locks || []).includes(path);

const TAKE_ORIGIN = { live: "Generated", batch: "Economy batch", reuse: "Reused (no new charge)", recording: "Recording", mix: "Recording" };

function takeCost(b) {
  if (!b || b.usd === null || b.usd === undefined) return "cost not recorded";
  if (b.status === "none") return "no new charge";
  return `${b.usd > 0 && b.usd < 0.01 ? "under $0.01" : money(b.usd)} ${b.status === "uncertain" ? "(uncertain - not yet reconciled)" : b.status === "confirmed" ? "(BHIM's estimate)" : `(${b.status})`}`;
}

function takeMedia(kind, t) {
  const src = `${file(t.file)}?v=${t.sha256.slice(0, 8)}`;
  if (kind === "voice") return `<audio controls preload="none" src="${src}" style="width:100%"></audio>`;
  if (kind === "clip") return `<div class="media"><video controls preload="metadata" src="${src}"></video></div>`;
  return `<div class="media"><a href="${src}" target="_blank" rel="noopener"><img src="${src}" alt="Take" loading="lazy" /></a></div>`;
}

function takeBadges(t, locked) {
  return [t.current ? `<span class="badge done">● In use</span>` : "",
    t.current && locked ? `<span class="badge running">🔒 Locked</span>` : "",
    t.status === "approved" ? `<span class="badge done">✓ Approved</span>` : "",
    t.status === "rejected" ? `<span class="badge failed">✖ Rejected</span>` : "",
    t.status !== "approved" && t.approved_before ? `<span class="badge">Approved before</span>` : ""].filter(Boolean).join(" ");
}

function takeCard(d, t, n) {
  const settings = Object.entries(t.settings || {}).filter(([k]) => k !== "inputs")
    .map(([k, v]) => `${esc(k)}: ${esc(typeof v === "object" ? JSON.stringify(v) : v)}`).join(" · ");
  return `<div class="take" data-sha="${esc(t.sha256)}">
    ${takeMedia(d.slot.type, t)}
    <div class="body">
      <div class="row" style="flex-wrap:wrap"><b>Take ${n}</b> ${takeBadges(t, d.locked)}</div>
      <div class="meta">${new Date(t.at * 1000).toLocaleString()} · ${esc(t.recorded ? TAKE_ORIGIN[t.origin] || t.origin || "Generated" : "Made before takes had records")}</div>
      <div class="meta">${esc(t.model || "model not recorded")} · ${esc(takeCost(t.billing))}</div>
      <details><summary class="meta">Prompt, settings & decisions</summary>
        <div class="meta" style="white-space:pre-wrap">${esc(t.prompt || "Prompt not recorded")}</div>
        ${settings ? `<div class="meta">${settings}</div>` : ""}
        ${(t.decisions || []).map((x) => `<div class="meta">${esc(x.status)} by ${esc(x.by || "you")} · ${new Date(x.at * 1000).toLocaleString()}</div>`).join("")}
      </details>
      <div class="row" style="flex-wrap:wrap;margin-top:8px">
        ${t.current ? "" : `<button class="small primary tk-use" ${d.locked || busy() ? "disabled" : ""}>↩ Use this take</button>`}
        ${t.status === "approved" ? "" : `<button class="small tk-ok" ${busy() ? "disabled" : ""}>✓ Approve</button>`}
        ${t.current || t.status === "rejected" ? "" : `<button class="small tk-no" ${busy() ? "disabled" : ""}>✖ Reject</button>`}
        ${t.current || d.locked ? "" : `<button class="small ghost danger tk-del" ${busy() ? "disabled" : ""}>🗑 Delete</button>`}
      </div>
    </div></div>`;
}

function takesBody() {
  if (TAKES.slug !== data.slug) return `<div class="card meta">Loading takes…</div>`;
  if (!TAKES.slots.length) return `<div class="card meta">No pictures, voice-overs or clips yet. Takes appear here as they are made.</div>`;
  const d = TAKES.detail;
  const options = TAKES.slots.map((s) => `<option value="${esc(s.path)}" ${s.path === TAKES.path ? "selected" : ""}>${s.locked ? "🔒 " : ""}${s.status === "approved" ? "✓ " : ""}${esc(s.label)} - ${s.takes} take${s.takes === 1 ? "" : "s"}</option>`).join("");
  return `<div class="card">
      <label for="tkSlot">What to compare</label>
      <select id="tkSlot">${options}</select>
      ${d ? `<div class="row" style="flex-wrap:wrap;margin-top:10px">
        <span class="grow meta">${d.locked ? "🔒 Locked: nothing can redraw, re-record, replan or replace it until you unlock it." : "Not locked."}</span>
        ${d.locked ? `<button class="small" id="tkUnlock" ${busy() ? "disabled" : ""}>🔓 Unlock</button>`
    : `<button class="small" id="tkLock" ${busy() || !d.current ? "disabled" : ""}>🔒 Lock what's in use</button>`}</div>` : ""}
    </div>
    ${d ? `<div class="take-grid" id="tkGrid">${d.takes.map((t, i) => takeCard(d, t, d.takes.length - i)).join("")}</div>
      <details class="card"><summary class="meta">History of this ${esc(d.slot.type)} (${d.history.length})</summary>
        ${d.history.slice().reverse().map((e) => `<div class="meta">${new Date(e.at * 1000).toLocaleString()} · ${esc({ voiceover: "recorded", used: "earlier take put back in use", abandoned: "going back was interrupted before the file changed" }[e.event] || e.event)}${e.by ? ` by ${esc(e.by)}` : ""}</div>`).join("") || `<div class="meta">Nothing yet.</div>`}</details>` : ""}`;
}

function tabTakes() {
  return `<div id="takesBox">${takesBody()}</div>`;
}

async function loadTakes(path) {
  const slug = data.slug;
  const base = `/api/projects/${encodeURIComponent(slug)}/takes`;
  try {
    const { slots } = await api("GET", base);
    const chosen = [path, TAKES.slug === slug ? TAKES.path : null].find((p) => slots.some((s) => s.path === p))
      || (slots.find((s) => s.takes > 1) || slots[0])?.path || null;
    const detail = chosen ? await api("GET", `${base}/slot?path=${encodeURIComponent(chosen)}`) : null;
    if (data.slug !== slug || TAB !== "takes") return;
    TAKES = { slug, slots, path: chosen, detail };
  } catch (e) { toast("⚠️ " + e.message); return; }
  const box = $("#takesBox");
  if (box) { box.innerHTML = takesBody(); bindTakeButtons(); }
}

function bindTakeButtons() {
  const sel = $("#tkSlot");
  if (sel) sel.onchange = () => { sel.blur(); loadTakes(sel.value); };
  const d = TAKES.detail;
  if (!d) return;
  const base = `/api/projects/${encodeURIComponent(data.slug)}/takes`;
  const path = d.slot.path;
  const send = async (what, body, ok) => { await act(() => api("POST", `${base}/${what}`, { path, ...body }), ok); loadTakes(path); };
  const l = $("#tkLock"), u = $("#tkUnlock");
  if (l) l.onclick = () => send("lock", {}, "Locked");
  if (u) u.onclick = () => confirm("Unlock? It can then be redrawn, re-recorded or replaced again.") && send("unlock", {}, "Unlocked");
  $$("#tkGrid .take").forEach((el) => {
    const sha = el.dataset.sha;
    const use = $(".tk-use", el), ok = $(".tk-ok", el), no = $(".tk-no", el);
    const extra = d.slot.type === "picture" && d.slot.shot ? " A video clip made from the current picture is taken out of use (it is kept)." : "";
    const cur = d.takes.find((x) => x.current);
    const approved = cur?.status === "approved";
    const msg = approved
      ? `Replace the approved take in use with this one? Both are kept.${extra}`
      : `Use this take instead of the one in use? Both are kept.${extra}`;
    if (use) use.onclick = () => confirm(msg)
      && send(approved ? "use?replace_approved=true" : "use", { sha256: sha, current: d.current }, "Back in use. Re-assemble to see it in the video.");
    if (ok) ok.onclick = () => send("approve", { sha256: sha }, "Approved");
    if (no) no.onclick = () => send("reject", { sha256: sha }, "Marked as rejected (the file is kept)");
    const del = $(".tk-del", el);
    if (del) del.onclick = () => confirm("Move this take to the Trash? It can be restored from Library → Trash for 30 days, then it is deleted for good.")
      && send("delete", { sha256: sha }, "Moved to the Trash - restorable for 30 days");
  });
}
