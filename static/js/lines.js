// Single dialogue lines of a scene: delivery, pace, pronunciation, takes and approval.
const LINES = { open: new Set(), rows: {} };      // keys are "<video>:<scene>"

function linesBlock(scene) {
  if (!scene.audio) return "";
  const k = `${data.slug}:${scene.id}`;
  return `<details class="lines" data-lines="${scene.id}" ${LINES.open.has(k) ? "open" : ""}><summary>🎚 Lines and takes</summary>
    <div class="linesbox">${linesBody(scene.id)}</div></details>`;
}

function linesBody(sid) {
  const rows = LINES.rows[`${data.slug}:${sid}`];
  if (!rows) return `<div class="meta">Loading…</div>`;
  const off = busy() || isLocked(voiceFile(sid)) ? "disabled" : "";
  const take = (r, t, n) => `<div class="row line-take" data-sha="${t.sha}">
      <span class="meta">Take ${n + 1}</span><audio controls preload="none" src="${file(t.file)}?v=${t.sha.slice(0, 8)}"></audio>
      ${t.sha === r.current ? `<span class="badge done">● In use</span>` : `<button class="small ln-use" ${off}>Use</button>`}
      ${t.sha === r.approved ? `<span class="badge done">✓ Approved</span> <button class="small ghost ln-unapprove" ${busy() ? "disabled" : ""}>Remove approval</button>`
        : `<button class="small ghost ln-approve" ${busy() ? "disabled" : ""}>Approve</button>`}</div>`;
  return rows.map((r) => `<div class="line-row" data-i="${r.i}">
      <div><b>${esc(r.name)}</b> <span class="hi">${esc(r.text_hi)}</span></div>
      <div class="row line-ctl">
        <label class="inline">Delivery <select class="ln-emotion" ${off}><option value="">plain</option>${r.emotions.map((e) => `<option ${r.emotion === e ? "selected" : ""}>${esc(e)}</option>`).join("")}</select></label>
        <label class="inline">Pace <input type="number" class="ln-pace" min="0.8" max="1.25" step="0.05" value="${r.pace}" ${off}></label></div>
      <label>Say it as <span class="meta">(only if the voice gets a word wrong - captions keep the line)</span></label>
      <input class="ln-say hi" value="${esc(r.say)}" placeholder="${esc(r.text_hi)}" ${off}>
      <div class="row" style="margin-top:6px"><button class="small ln-save" ${off}>Apply changes</button>
        <button class="small ln-new" ${off || (r.approved ? "disabled" : "")} title="${r.approved ? "Remove the approval first" : "Records only this line again"}">🎙 New take of this line</button></div>
      ${r.takes.map((t, n) => take(r, t, n)).join("") || `<div class="meta">No recording of these words yet.</div>`}</div>`).join("");
}

async function loadLines(sid) {
  const slug = data.slug;
  try {
    const { lines } = await api("GET", `/api/projects/${encodeURIComponent(slug)}/voice/scene/${sid}/lines`);
    if (data.slug !== slug) return;
    LINES.rows[`${slug}:${sid}`] = lines;
  } catch (e) { toast("⚠️ " + e.message); return; }
  const box = $(`[data-lines="${sid}"] .linesbox`);
  if (box) { box.innerHTML = linesBody(sid); bindLineButtons(box, sid); }
}

function bindLineButtons(box, sid) {
  const base = `/api/projects/${encodeURIComponent(data.slug)}/voice/scene/${sid}/lines`;
  const send = async (path, body, ok) => { await act(() => api("POST", path, body), ok); loadLines(sid); };
  $$(".line-row", box).forEach((row) => {
    const i = row.dataset.i;
    const fields = () => ({ emotion: $(".ln-emotion", row).value, pace: +$(".ln-pace", row).value, say: $(".ln-say", row).value });
    $(".ln-save", row).onclick = () => send(`${base}/${i}`, fields(), "Applied - the scene's voice is being put together again");
    $(".ln-new", row).onclick = () => send(`${base}/${i}`, { ...fields(), new_take: true }, "Recording a new take of this line");
    $$(".line-take", row).forEach((t) => {
      const sha = t.dataset.sha;
      const press = (cls, path, body, ok) => { const b = $(cls, t); if (b) b.onclick = () => send(path, body, ok); };
      press(".ln-use", `${base}/${i}/use`, { sha }, "Using that take");
      press(".ln-approve", `${base}/${i}/approve`, { sha }, "Approved - a re-record of the scene keeps it");
      press(".ln-unapprove", `${base}/${i}/approve`, { sha: null }, "Approval removed");
    });
  });
}

function bindLines() {
  $$("[data-lines]").forEach((el) => {
    const sid = +el.dataset.lines, k = `${data.slug}:${sid}`;
    el.ontoggle = () => {
      if (el.open) { LINES.open.add(k); loadLines(sid); } else LINES.open.delete(k);
    };
    if (el.open) { bindLineButtons($(".linesbox", el), sid); loadLines(sid); }     // after a re-record: the new takes
  });
}
