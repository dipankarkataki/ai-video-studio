// Studio pages: 💰 Spend, 🗑️ Trash and 🩺 System check.

const fmtDate = (t) => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

function barList(obj, label = (k) => k) {
  const entries = Object.entries(obj || {});
  if (!entries.length) return `<div class="meta">Nothing yet.</div>`;
  const max = Math.max(...entries.map(([, v]) => v)) || 1;
  return entries.map(([k, v]) => `<div class="bar-row"><span class="bar-label" title="${esc(k)}">${esc(label(k))}</span>
    <span class="bar"><span style="width:${Math.max(2, (v / max) * 100)}%"></span></span><span class="bar-val">${money(v)}</span></div>`).join("");
}

async function renderSpendPage(month) {
  const el = $("#spendPage");
  if (!el) return;
  el.innerHTML = `<div class="meta">Loading…</div>`;
  let s;
  try { s = await api("GET", "/api/spend" + (month ? `?month=${month}` : "")); } catch (e) { el.innerHTML = `<div class="card warn">${esc(e.message)}</div>`; return; }
  const titles = Object.fromEntries((PROJECTS || []).map((p) => [p.slug, p.title_hi || p.topic]));
  const name = (k) => k.startsWith("bhim:") ? "BHIM chat" : k === "other" ? "Other (voice previews, channel drafts…)" : titles[k] || k;
  const kinds = { text: "✍️ Text (research, script, planning)", image: "🖼️ Images", voice: "🎙️ Voice", video: "🎬 AI video clips" };
  el.innerHTML = `
    <div class="row"><h3 class="grow" style="margin:0">Spend</h3>
      <select id="spendMonth" class="small">${(s.months.length ? s.months : [s.month]).map((m) => `<option ${m === s.month ? "selected" : ""}>${m}</option>`).join("")}</select></div>
    <div class="card ${s.over_budget ? "warn" : ""}">
      <div class="big">${money(s.usd)}</div>
      <div class="meta">${s.calls} AI calls in ${esc(s.month)}${s.budget_usd ? ` · budget ${money(s.budget_usd)}${s.over_budget ? (s.enforced ? " - over budget (paid work is stopped until you raise it or turn off 'Stop at the budget')" : " - over budget (a reminder only; nothing is stopped)") : ""}` : ""}.
        Estimated from token counts and the prices in .env - your Google AI Studio bill is the exact figure.</div></div>
    <div class="grid2">
      <div class="card"><h3>By type</h3>${barList(s.by_kind, (k) => kinds[k] || k)}</div>
      <div class="card"><h3>By step</h3>${barList(s.by_step)}</div>
    </div>
    <div class="card" id="uncertain">Loading…</div>
    <div class="card"><h3>By video</h3>${barList(s.by_project, name)}</div>
    <div class="card"><h3>By day</h3>${barList(s.by_day)}</div>
    <div class="card"><h3>How the studio keeps costs down</h3><ul class="meta">
      <li>Nothing expensive runs before you approve the step before it (test image before all images, test clip before all clips).</li>
      <li>Videos are made from stills with smooth camera moves for free unless you choose AI video clips.</li>
      <li>Lines whose text and voice didn't change reuse their recording when a scene is re-recorded.</li>
      <li>Light tasks can use a cheaper model: set <code>GEMINI_FAST_MODEL</code> in .env.</li>
      <li>Long videos reuse part 1's characters, style and voices instead of designing them again.</li></ul></div>`;
  $("#spendMonth").onchange = (e) => renderSpendPage(e.target.value);
  renderUncertain();
}

// ---- shared: selection, Select all and bulk Restore / Delete forever for a trash list
function trashList(el, { items, row, empty, restore, purge, after, what }) {
  const sel = new Set();
  const draw = () => {
    const all = items.length && items.every((i) => sel.has(i.id));
    el.innerHTML = items.length ? `
      <div class="toolbar" style="margin:6px 0 10px">
        <label class="check" style="margin:0"><input type="checkbox" class="t-all" ${all ? "checked" : ""}> Select all (${items.length})</label>
        <span class="grow"></span>
        ${sel.size ? `<span class="meta">${sel.size} selected</span>
          <button class="small primary t-restore">↩ Restore</button>
          <button class="small danger t-purge">Delete forever</button>` : ""}</div>
      <div class="card flush">${items.map((i) => `<div class="srow"><input type="checkbox" class="fcheck t-one" data-id="${esc(i.id)}" ${sel.has(i.id) ? "checked" : ""}>
        ${row(i)}<button class="small primary t-r1" data-id="${esc(i.id)}">↩ Restore</button>
        <button class="small danger t-p1" data-id="${esc(i.id)}">Delete forever</button></div>`).join("")}</div>`
      : `<div class="empty">${empty}</div>`;
    $(".t-all", el)?.addEventListener("change", (e) => { items.forEach((i) => (e.target.checked ? sel.add(i.id) : sel.delete(i.id))); draw(); });
    $$(".t-one", el).forEach((c) => (c.onchange = () => { c.checked ? sel.add(c.dataset.id) : sel.delete(c.dataset.id); draw(); }));
    const run = async (ids, fn, verb) => {
      let ok = 0;
      const errors = [];
      for (const id of ids) {
        try { await fn(id); ok++; } catch (e) { errors.push(e.message); }
      }
      toast(`${ok} ${what}${ok === 1 ? "" : "s"} ${verb}${errors.length ? ` · ${errors.length} failed: ${errors[0]}` : ""}`);
      after();
    };
    const purgeIds = (ids) => confirm(`Delete ${ids.length} ${what}${ids.length === 1 ? "" : "s"} forever?\n\nThis can't be undone.`)
      && run(ids, purge, "deleted forever");
    $(".t-restore", el)?.addEventListener("click", () => run([...sel], restore, "restored"));
    $(".t-purge", el)?.addEventListener("click", () => purgeIds([...sel]));
    $$(".t-r1", el).forEach((x) => (x.onclick = () => run([x.dataset.id], restore, "restored")));
    $$(".t-p1", el).forEach((x) => (x.onclick = () => purgeIds([x.dataset.id])));
  };
  draw();
}

async function renderTrashPage() {
  const el = $("#trashPage");
  if (!el) return;
  el.innerHTML = `<div class="meta">Loading…</div>`;
  const t = await api("GET", "/api/trash");
  el.innerHTML = `<div class="meta">Deleted videos stay here for ${t.days} days, then they are removed for good. A long video comes back with all its parts.</div><div id="trashVideos"></div>`;
  trashList($("#trashVideos"), {
    items: t.items, what: "video", empty: "No deleted videos.",
    row: (i) => `<div class="grow"><b class="hi">${i.kind === "series" ? "🧩 " : ""}${esc(i.title || i.slug)}</b>
      <span class="meta">deleted ${fmtDate(i.deleted_at)} · ${i.size_mb} MB · removed for good on ${fmtDate(i.purge_at)}</span></div>`,
    restore: (id) => api("POST", `/api/trash/${encodeURIComponent(id)}/restore`),
    purge: (id) => api("DELETE", `/api/trash/${encodeURIComponent(id)}`),
    after: () => { loadOverview(); renderTrashPage(); },
  });
}

async function renderHealthPage() {
  renderMediaBackup();
  const el = $("#healthPage");
  if (!el) return;
  el.innerHTML = `<div class="meta">Checking…</div>`;
  const h = await api("GET", "/api/health");
  el.innerHTML = `<h2 style="margin:0 0 12px">Storage, backups &amp; system check</h2>
    <div class="card ${h.ok ? "" : "warn"}"><b>${h.ok ? "✅ Everything the studio needs is in place." : "⚠️ Something needs attention."}</b></div>
    ${h.checks.map((c) => `<div class="card row"><span>${c.ok ? "✅" : c.optional ? "➖" : "⚠️"}</span>
      <div class="grow"><b>${esc(c.name)}</b>${c.value ? ` <span class="meta">${esc(c.value)}</span>` : ""}
        ${!c.ok && c.fix ? `<div class="meta">${esc(c.fix)}</div>` : ""}</div></div>`).join("")}
    <h2>💾 Backups</h2>
    <div class="card"><div class="meta">Every day the studio saves your scripts, research, project records, channels, spend
      history and BHIM chats (not images, audio or video, and never your API keys) to <code>${esc(h.backup_dir)}</code>.
      Set <code>BACKUP_DIR</code> in .env to another drive or a synced folder.</div>
      ${h.backups.length ? h.backups.map((b) => `<div class="row meta"><span class="grow">${esc(b.name)}</span><span>${b.size_mb} MB</span></div>`).join("")
        : `<div class="meta" style="margin-top:6px">No backup yet.</div>`}
      <button class="small" id="backupNow" style="margin-top:8px">Back up now</button></div>`;
  $("#backupNow").onclick = async () => {
    try { const r = await api("POST", "/api/backups"); toast(`Backed up ${r.files} files (${r.size_mb} MB)`); renderHealthPage(); }
    catch (e) { toast("⚠️ " + e.message); }
  };
}

window.renderSpendPage = renderSpendPage;
window.renderTrashPage = renderTrashPage;
window.renderHealthPage = renderHealthPage;
