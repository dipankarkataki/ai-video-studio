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
      <div class="meta">${s.calls} AI calls in ${esc(s.month)}${s.budget_usd ? ` · budget ${money(s.budget_usd)}${s.over_budget ? " - over budget (a reminder only; nothing is stopped)" : ""}` : ""}.
        Estimated from token counts and the prices in .env - your Google AI Studio bill is the exact figure.</div></div>
    <div class="grid2">
      <div class="card"><h3>By type</h3>${barList(s.by_kind, (k) => kinds[k] || k)}</div>
      <div class="card"><h3>By step</h3>${barList(s.by_step)}</div>
    </div>
    <div class="card"><h3>By video</h3>${barList(s.by_project, name)}</div>
    <div class="card"><h3>By day</h3>${barList(s.by_day)}</div>
    <div class="card"><h3>How the studio keeps costs down</h3><ul class="meta">
      <li>Nothing expensive runs before you approve the step before it (test image before all images, test clip before all clips).</li>
      <li>Videos are made from stills with smooth camera moves for free unless you choose AI video clips.</li>
      <li>Lines whose text and voice didn't change reuse their recording when a scene is re-recorded.</li>
      <li>Light tasks can use a cheaper model: set <code>GEMINI_FAST_MODEL</code> in .env.</li>
      <li>Long videos reuse part 1's characters, style and voices instead of designing them again.</li></ul></div>`;
  $("#spendMonth").onchange = (e) => renderSpendPage(e.target.value);
}

async function renderTrashPage() {
  const el = $("#trashPage");
  if (!el) return;
  el.innerHTML = `<div class="meta">Loading…</div>`;
  const t = await api("GET", "/api/trash");
  el.innerHTML = `
    <div class="meta">Deleted videos stay here for ${t.days} days, then they are removed for good. A long video comes back with all its parts.</div>
    ${t.items.length ? t.items.map((i) => `<div class="card row">
        <div class="grow"><b class="hi">${i.kind === "series" ? "🧩 " : ""}${esc(i.title || i.slug)}</b>
          <div class="meta">deleted ${fmtDate(i.deleted_at)} · ${i.size_mb} MB · removed for good on ${fmtDate(i.purge_at)}</div></div>
        <button class="small primary" data-restore="${esc(i.id)}">↩ Restore</button>
        <button class="small danger" data-purge="${esc(i.id)}">Delete forever</button></div>`).join("")
      : `<div class="card empty">The trash is empty.</div>`}`;
  $$("[data-restore]").forEach((b) => (b.onclick = async () => {
    try {
      const r = await api("POST", `/api/trash/${encodeURIComponent(b.dataset.restore)}/restore`);
      toast("Restored"); await loadOverview(); openProject(r.slug);
    } catch (e) { toast("⚠️ " + e.message); }
  }));
  $$("[data-purge]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this video forever? This can't be undone.")) return;
    try { await api("DELETE", `/api/trash/${encodeURIComponent(b.dataset.purge)}`); renderTrashPage(); } catch (e) { toast("⚠️ " + e.message); }
  }));
}

async function renderHealthPage() {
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
