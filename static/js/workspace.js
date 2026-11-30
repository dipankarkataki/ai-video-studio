// Workspace pages: Projects, Runs & queue, Library, Settings, Agents & tools.

const actBtn = (a, cls = "small") => a ? `<button class="${cls}" data-action='${esc(JSON.stringify(a))}'>${esc(a.label)}</button>` : "";
const chName = (id) => (CHANNELS.find((c) => c.id === id) || {}).name || "No channel";
const fmtMB = (b) => b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b > 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;

// ------------------------------------------------------------------ Projects

let PFILTER = { tab: "all", q: "", ch: "", sort: "edited" };

async function renderProjectsPage() {
  const running = OVERVIEW.runs?.running || 0;
  setTop([["Projects"]], `${running ? `<a href="#runs" class="pill run" style="text-decoration:none">${running} running</a>` : ""}
    <a href="#new"><button class="primary">＋ New video</button></a>`);
  if (!OVERVIEW.projects.length) $("#main").innerHTML = `<div class="meta">Loading…</div>`;
  await loadOverview();
  drawProjects();
}

function stateOf(p) {
  const j = p.job || {};
  if (j.state === "running" || p.queue?.length) return ["run", j.name ? j.name[0].toUpperCase() + j.name.slice(1) + "…" : "Working…"];
  if (j.state === "error") return ["bad", "Stopped"];
  if (j.state === "paused") return ["wait", "Paused"];
  if (j.state === "stopped") return ["wait", "Stopped by you"];
  if (p.stage === "done") return ["done", "Complete"];
  if (p.attention) return ["wait", p.attention.action?.label || "Needs you"];
  return ["", stageLabel(p.stage).replace(/^\d · /, "")];
}

function projectCard(p, label) {
  const [cls, st] = stateOf(p);
  const dur = p.final_duration ? fmtDur(p.final_duration) : `~${p.duration_min} min`;
  return `<div class="pcard" data-open="${esc(p.slug)}">
    <div class="thumb ${p.kind === "series" ? "" : "alt"}">${p.thumb ? `<img src="${esc(p.thumb)}" loading="lazy" alt="">` : ""}
      <span class="dur">${esc(dur)}</span><span class="ov">${esc(label || projectTitle(p))}</span></div>
    <div class="body"><div class="title">${esc(projectTitle(p))}</div>
      <div class="meta">${p.part_of ? `Part ${p.part_of.k} · ` : p.kind === "series" ? `${p.parts.length} parts · ` : p.episode ? `Episode ${p.episode.n} · ` : ""}${esc((p.genre_label || "").replace(/^\S+\s/, ""))} · ${esc(chName(p.channel_id))}</div>
      <div class="foot"><div class="progress ${cls === "wait" ? "warn" : cls === "done" ? "done" : ""}"><span style="width:${Math.round((p.progress || 0) * 100)}%"></span></div>
        <span class="state ${cls}">${esc(st)}</span>${cls === "run" ? `<button class="small danger icon-stop" data-stop="${esc(p.slug)}" title="Stop - nothing more is spent">■</button>` : ""}</div></div></div>`;
}

function drawProjects() {
  const all = OVERVIEW.projects;
  const f = PFILTER;
  const match = (p) => {
    if (f.q && !projectTitle(p).toLowerCase().includes(f.q.toLowerCase())) return false;
    if (f.ch && (p.channel_id || "") !== (f.ch === "none" ? "" : f.ch)) return false;
    if (f.tab === "progress") return p.stage !== "done";
    if (f.tab === "you") return !!p.attention;
    if (f.tab === "done") return p.stage === "done";
    return true;
  };
  const sorter = { edited: (a, b) => b.updated - a.updated, created: (a, b) => (b.created_at || 0) - (a.created_at || 0),
    title: (a, b) => projectTitle(a).localeCompare(projectTitle(b)) }[f.sort];
  const mains = all.filter((p) => p.kind === "series");
  // episodes of one story (separate videos continuing each other) are shown together
  const seriesOf = (p) => p.episode?.series || (all.some((x) => x.episode?.series === p.slug) ? p.slug : null);
  const epGroups = {};
  all.filter((p) => !p.part_of && seriesOf(p)).forEach((p) => (epGroups[seriesOf(p)] ||= []).push(p));
  Object.values(epGroups).forEach((g) => g.sort((a, b) => (a.episode?.n || 1) - (b.episode?.n || 1)));
  const singles = all.filter((p) => !p.kind && !p.part_of && !seriesOf(p)).filter(match).sort(sorter);
  const count = (fn) => all.filter((p) => !p.part_of).filter(fn).length;
  // the switcher's channel: only its videos need attention here (a part follows its long video's channel)
  const chOf = (slug) => { const x = OVERVIEW.projects.find((p) => p.slug === slug); return x?.channel_id ?? null; };
  const att = (OVERVIEW.attention || []).filter((a) => !PFILTER.ch || PFILTER.ch === "none" ? true : chOf(a.slug || a.project) === PFILTER.ch);
  const series = mains.map((m) => {
    const parts = m.parts.map((x) => ({ ...x, card: x.slug ? card(x.slug) : null }));
    const visible = match(m) || parts.some((x) => x.card && match(x.card));
    if (!visible) return "";
    const mergeOrStart = m.attention && ["start", "merge"].includes(m.attention.kind) ? m.attention.action : null;
    return `<div class="group-h">Long video <b>${esc(projectTitle(m))}</b> · ${m.parts.length} parts, joined into one video
        <a href="#p/${m.slug}" class="meta">open</a><span class="series-actions">${actBtn(mergeOrStart, "small primary")}</span></div>
      <div class="pgrid">${m.stage === "done" ? projectCard(m, "✓ Complete video") : ""}
        ${parts.map((x) => x.card ? projectCard(x.card, `भाग ${x.k}`)
          : `<div class="pcard" style="cursor:default"><div class="thumb add">Part ${x.k} - not started</div>
              <div class="body"><div class="title">भाग ${x.k}</div><div class="meta">Starts after part ${x.k - 1}'s script is approved</div>
              <div class="foot">${mergeOrStart?.url?.endsWith(`/parts/${x.k}/start`) ? actBtn(mergeOrStart, "small primary") : `<span class="meta">waiting</span>`}</div></div></div>`).join("")}</div>`;
  }).join("");
  $("#main").innerHTML = `
    <div class="ph"><div><h1>Projects</h1><div class="sub">Every video, from idea to upload kit.</div></div></div>
    ${att.length ? `<div class="card flush attn"><div class="card-head">Needs attention <span class="tag">${att.length}</span></div>
      ${att.map((a) => `<div class="row-item"><span class="lead k-${esc(a.kind)}"></span>
        <a href="#p/${esc(a.slug)}" class="t" style="text-decoration:none">${esc(a.title)}${a.part_of ? ` - भाग ${a.part_of.k}` : ""}</a>
        <span class="x grow">${esc(a.text)}</span>${a.action.open ? `<a href="#p/${esc(a.action.open)}"><button class="small">${esc(a.action.label)}</button></a>` : actBtn(a.action)}</div>`).join("")}</div>` : ""}
    <div class="toolbar">
      <div class="seg" id="pTabs">${[["all", `All ${count(() => true)}`], ["progress", `In progress ${count((p) => p.stage !== "done")}`],
        ["you", `Needs you ${att.length}`], ["done", `Complete ${count((p) => p.stage === "done")}`]]
        .map(([k, l]) => `<button data-ptab="${k}" class="${f.tab === k ? "on" : ""}">${l}</button>`).join("")}</div>
      <span class="grow"></span>
      <input class="search" id="pSearch" placeholder="Search projects" value="${esc(f.q)}">
      <select id="pCh"><option value="">All channels</option>${CHANNELS.map((c) => `<option value="${esc(c.id)}" ${f.ch === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
        <option value="none" ${f.ch === "none" ? "selected" : ""}>No channel</option></select>
      <select id="pSort"><option value="edited">Last edited</option><option value="created" ${f.sort === "created" ? "selected" : ""}>Newest</option>
        <option value="title" ${f.sort === "title" ? "selected" : ""}>Title</option></select></div>
    ${series}
    ${Object.entries(epGroups).filter(([, g]) => g.some(match)).map(([, g]) => {
      const last = g[g.length - 1];
      const name = g.find((x) => x.episode)?.episode.series_title || projectTitle(g[0]);
      return `<div class="group-h">Episodes <b>${esc(name)}</b> · ${g.length} so far
          <span class="series-actions"><a href="#new/next/${esc(last.slug)}"><button class="small primary">＋ Next episode</button></a></span></div>
        <div class="pgrid">${g.map((p) => projectCard(p, `भाग ${p.episode?.n || 1}`)).join("")}</div>`;
    }).join("")}
    ${singles.length ? `<div class="group-h">${series || Object.keys(epGroups).length ? "Other projects" : "Videos"}</div>${singles.map((p) => {
      const [cls, st] = stateOf(p);
      return `<div class="prow" data-open="${esc(p.slug)}"><div class="pthumb" style="${p.thumb ? `background-image:url('${esc(p.thumb)}')` : ""}"></div>
        <div class="grow"><div class="title">${esc(projectTitle(p))}</div>
          <div class="meta">${esc((p.genre_label || "").replace(/^\S+\s/, ""))} · ${esc(chName(p.channel_id))} · ${p.final_duration ? fmtDur(p.final_duration) : `${p.duration_min} min`} · ${esc(edited(p.updated).toLowerCase())}</div></div>
        <span class="pill ${cls === "run" ? "run" : cls === "wait" ? "wait" : cls === "bad" ? "bad" : cls === "done" ? "ok" : ""}">${esc(st)}</span>
        ${p.attention ? (p.attention.action.open ? `<button class="small">${esc(p.attention.action.label)}</button>` : actBtn(p.attention.action)) : ""}</div>`;
    }).join("")}` : ""}
    ${!all.length ? `<div class="empty">No videos yet. <a href="#new">Make your first video →</a></div>` : ""}`;
  $$("[data-open]").forEach((el) => (el.onclick = (e) => { if (!e.target.closest("[data-action]")) openProject(el.dataset.open); }));
  $$("[data-ptab]").forEach((b) => (b.onclick = () => { PFILTER.tab = b.dataset.ptab; drawProjects(); }));
  $("#pSearch").oninput = (e) => { PFILTER.q = e.target.value; const pos = e.target.selectionStart; drawProjects(); const s = $("#pSearch"); s.focus(); s.setSelectionRange(pos, pos); };
  $("#pCh").onchange = (e) => { PFILTER.ch = e.target.value; drawProjects(); };
  $("#pSort").onchange = (e) => { PFILTER.sort = e.target.value; drawProjects(); };
}

// ------------------------------------------------------------------ Runs & queue

let RFILTER = "active";
let runsTimer = null;

async function renderRunsPage() {
  setTop([["Runs & queue"]], `<span class="meta">Runs keep going while the studio is running, even with this tab closed</span>`);
  clearTimeout(runsTimer);
  let r;
  try { r = await api("GET", "/api/runs"); } catch (e) { return toast("⚠️ " + e.message); }
  if (ROUTE[0] !== "runs") return;
  const c = r.count;
  const rows = r.rows.filter((x) => RFILTER === "active" ? ["running", "queued"].includes(x.status) : RFILTER === "waiting" ? x.status === "waiting"
    : ["failed", "paused", "stopped"].includes(x.status));
  const pill = { running: "run", queued: "", waiting: "wait", failed: "bad", paused: "wait", stopped: "wait" };
  $("#main").innerHTML = `
    <div class="ph"><div><h1>Runs &amp; queue</h1><div class="sub">Everything BHIM and the studio are doing, across all chats and projects.</div></div></div>
    <div class="stats"><div class="stat run"><div class="meta">Running</div><div class="n">${c.running}</div></div>
      <div class="stat wait"><div class="meta">Waiting on you</div><div class="n">${c.waiting}</div></div>
      <div class="stat"><div class="meta">Queued</div><div class="n">${c.queued}</div></div>
      <div class="stat bad"><div class="meta">Stopped / paused</div><div class="n">${c.failed + c.paused + (c.stopped || 0)}</div></div></div>
    <div class="toolbar" style="margin-top:0"><div class="seg">${[["active", "Active"], ["waiting", "Waiting on you"], ["failed", "Stopped"]]
      .map(([k, l]) => `<button data-rtab="${k}" class="${RFILTER === k ? "on" : ""}">${l}</button>`).join("")}</div></div>
    <div class="card flush"><table class="grid"><tr><th>Run</th><th>Status</th><th style="width:22%">Progress</th><th>Step</th><th></th></tr>
      ${rows.map((x) => `<tr class="click" data-go="${x.type === "chat" ? `#chat/${esc(x.id)}` : `#p/${esc(x.id)}`}">
        <td><b class="hi">${esc(x.title)}</b><div class="meta">${esc(x.message || "")}</div></td>
        <td><span class="pill ${pill[x.status]}">${esc(x.status === "waiting" ? "waiting on you" : x.status)}</span></td>
        <td>${x.progress != null ? `<div class="progress"><span style="width:${Math.round(x.progress * 100)}%"></span></div>` : x.status === "running" ? `<div class="progress"><span style="width:12%"></span></div>` : ""}</td>
        <td class="meta">${esc(x.step || "")}${x.queue?.length ? ` · next: ${esc(x.queue.join(", "))}` : ""}</td>
        <td style="text-align:right;white-space:nowrap">${["running", "queued"].includes(x.status)
          ? (x.type === "chat" ? `<button class="small danger" data-action='${esc(JSON.stringify({ label: "Stop", method: "POST", url: `/api/bhim/sessions/${x.id}/cancel` }))}'>■ Stop</button>`
            : `<button class="small danger" data-stop="${esc(x.id)}">■ Stop</button>`) + " " : ""}${x.attention && !x.attention.action.open ? actBtn(x.attention.action) : `<button class="small">Open</button>`}</td></tr>`).join("")
        || `<tr><td colspan="5" class="meta" style="text-align:center;padding:28px">${RFILTER === "active" ? "Nothing running right now." : RFILTER === "waiting" ? "Nothing is waiting for you." : "Nothing has stopped."}</td></tr>`}</table></div>`;
  $$("[data-rtab]").forEach((b) => (b.onclick = () => { RFILTER = b.dataset.rtab; renderRunsPage(); }));
  $$("[data-go]").forEach((tr) => (tr.onclick = (e) => { if (!e.target.closest("[data-action]")) location.hash = tr.dataset.go; }));
  runsTimer = setTimeout(() => { if (ROUTE[0] === "runs") renderRunsPage(); }, c.running ? 4000 : 15000);
}

// ------------------------------------------------------------------ Library

const KIND_ICON = { video: "🎞", image: "🖼", audio: "🎵", text: "📄", document: "📄", data: "📊", other: "📦" };
let LIB = null;

async function renderLibraryPage(tab = "all") {
  setTop([["Library"]], "");
  const tabs = [["all", "All files"], ["brand", "Brand assets"], ["sounds", "Music & sounds"], ["voices", "Voices"], ["trash", "Trash"]];
  $("#main").innerHTML = `<nav class="tabs" style="margin-top:-28px">${tabs.map(([k, l]) => `<a href="#library/${k}" class="${tab === k ? "on" : ""}">${l}</a>`).join("")}</nav>
    <div id="libBody"><div class="meta">Loading…</div></div>`;
  const body = $("#libBody");
  if (tab === "trash") {
    body.innerHTML = `<h2 style="margin-top:0">Deleted videos</h2><div id="trashPage"></div><h2>Deleted files</h2><div id="fileTrash"><div class="meta">Loading…</div></div>`;
    renderTrashPage();
    return renderFileTrash();
  }
  if (tab === "brand") {
    body.innerHTML = `<h2 style="margin-top:0">Default intro &amp; ending</h2><div class="meta">Used for every video unless its channel or the project has its own.</div>
      <div class="card" id="defaultBumpers"><div class="meta">Loading…</div></div>
      <h2>Channel brand assets</h2>${CHANNELS.length ? `<div class="card flush">${CHANNELS.map((c) => `<div class="srow">
        ${c.logo ? `<img src="${esc(c.logo.url)}" style="width:36px;height:36px;border-radius:8px;object-fit:cover">` : `<span class="team av2">${esc(c.name[0] || "?")}</span>`}
        <div class="grow"><b>${esc(c.name)}</b><span class="meta">Logo ${c.logo ? "✓" : "-"} · Intro ${c.intro ? "✓" : "-"} · Ending ${c.outro ? "✓" : "-"}</span></div>
        <a href="#channels"><button class="small">Manage</button></a></div>`).join("")}</div>` : `<div class="empty">No channels yet. <a href="#channels">Add one →</a></div>`}`;
    return loadDefaultBumpers();
  }
  if (tab === "sounds") return renderSoundsTab(body);
  if (tab === "voices") {
    const hindi = (SYS.voices || []).filter((v) => v.hindi);
    body.innerHTML = `<div class="meta" style="margin-bottom:12px">${hindi.length} Hindi voices. The studio picks the best for each genre and character; you can change any of them.</div>
      <div class="card flush"><table class="grid">${hindi.map((v) => `<tr><td><b>${esc(v.label.split("  (")[0])}</b></td><td class="meta">${esc(v.gender || "")}</td>
        <td style="text-align:right"><button class="small" data-hear="${esc(v.id)}">▶ Hear</button></td></tr>`).join("")}</table></div><audio id="libAudio" hidden></audio>`;
    $$("[data-hear]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try { const r = await api("POST", "/api/voice-preview", { voice: b.dataset.hear }); const a = $("#libAudio"); a.src = r.url; a.play(); }
      catch (e) { toast("⚠️ " + e.message); }
      b.disabled = false;
    }));
    return;
  }
  try { LIB = await api("GET", "/api/library"); } catch (e) { body.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  drawLibrary();
}

let LFILTER = { q: "", kind: "", sel: null };
let LCHECK = new Set();   // urls of ticked files
let LOPEN = new Set();    // groups whose "Show more" is open (kept across redraws)

function drawLibrary() {
  const f = LFILTER;
  const ok = (x) => (!f.q || x.name.toLowerCase().includes(f.q.toLowerCase())) && (!f.kind || x.kind === f.kind);
  const group = (key, title, sub, files, extra) => {
    const shown = files.filter(ok);
    if (!shown.length) return "";
    const open = LOPEN.has(key);
    const allOn = shown.every((x) => LCHECK.has(x.url)), someOn = shown.some((x) => LCHECK.has(x.url));
    return `<div class="card flush fgroup"><div class="card-head">
        <input type="checkbox" class="fcheck" data-gcheck="${esc(key)}" ${allOn ? "checked" : ""} ${someOn && !allOn ? "data-partial" : ""} title="Select all in this group">
        <span class="hi">${esc(title)}</span><span class="meta">${esc(sub)}</span><span class="grow"></span>${extra}</div>
      ${(open ? shown : shown.slice(0, 12)).map(fileRow).join("")}
      ${shown.length > 12 ? `<button class="link meta" data-more="${esc(key)}" style="padding:10px 20px">${open ? "Show fewer" : `Show ${shown.length - 12} more`}</button>` : ""}</div>`;
  };
  const fileRow = (x) => `<div class="frow2 ${f.sel === x.url ? "on" : ""}" data-file="${esc(x.url)}">
    <input type="checkbox" class="fcheck" data-check="${esc(x.url)}" ${LCHECK.has(x.url) ? "checked" : ""} title="Select"><span class="fi" style="${x.kind === "image" ? `background-image:url('${esc(x.url)}')` : ""}">${x.kind === "image" ? "" : KIND_ICON[x.kind] || "📦"}</span>
    <span class="nm" title="${esc(x.path)}">${esc(x.name)}</span><span class="meta">${esc(x.kind || "")}</span><span class="meta">${fmtMB(x.size || 0)}</span>
    <a href="${esc(x.url)}" download title="Download">↓</a></div>`;
  LIB.projects.forEach((p) => p.files.forEach((x) => Object.assign(x, { ref: { type: "project", id: p.slug, path: x.path } })));
  LIB.chats.forEach((c) => c.files.forEach((x) => Object.assign(x, { ref: { type: "chat", id: c.id, path: x.path } })));
  const all = [...LIB.projects.flatMap((p) => p.files), ...LIB.chats.flatMap((c) => c.files)];
  [...LCHECK].forEach((u) => { if (!all.some((x) => x.url === u)) LCHECK.delete(u); });
  const selFile = all.find((x) => x.url === f.sel);
  const visible = all.filter(ok);
  const groupFiles = (key) => (key.startsWith("p:") ? LIB.projects.find((p) => "p:" + p.slug === key)?.files
    : LIB.chats.find((c) => "c:" + c.id === key)?.files || []).filter(ok);
  $("#libBody").innerHTML = `<div class="lib-grid"><div>
    <div class="toolbar" style="margin-top:0"><input class="search" id="lSearch" placeholder="Search files" value="${esc(f.q)}">
      <select id="lKind"><option value="">All types</option>${["video", "image", "audio", "text", "document"].map((k) => `<option ${f.kind === k ? "selected" : ""}>${k}</option>`).join("")}</select>
      <label class="check" style="margin:0 0 0 6px"><input type="checkbox" id="lAll" ${visible.length && visible.every((x) => LCHECK.has(x.url)) ? "checked" : ""}> Select all</label>
      <span class="grow"></span>${LCHECK.size ? `<span class="meta">${LCHECK.size} selected</span><button class="small ghost" id="lClear">Clear</button>
        <button class="small danger" id="lDelete">Delete</button>` : `<span class="meta">Tick files to delete several at once</span>`}</div>
    ${LIB.projects.map((p) => group("p:" + p.slug, p.title, `${p.part_of ? `part ${p.part_of.k} · ` : ""}${p.files.length} files · ${fmtMB(p.size)}`, p.files,
      `<a href="#p/${esc(p.slug)}"><button class="small ghost">Open project</button></a><a href="/api/projects/${esc(p.slug)}/download.zip"><button class="small">Download ZIP</button></a>`)).join("")}
    ${LIB.chats.map((c) => group("c:" + c.id, c.title, `BHIM chat · ${c.files.length} files · ${fmtMB(c.size)}`, c.files,
      `<a href="#chat/${esc(c.id)}"><button class="small ghost">Open chat</button></a><a href="/api/bhim/sessions/${esc(c.id)}/download.zip"><button class="small">Download ZIP</button></a>`)).join("")}
    ${!all.length ? `<div class="empty">No files yet.</div>` : ""}</div>
    <aside class="preview card">${selFile ? `<div class="pv">${selFile.kind === "image" ? `<img src="${esc(selFile.url)}">`
      : selFile.kind === "video" ? `<video controls src="${esc(selFile.url)}"></video>` : selFile.kind === "audio" ? `<audio controls src="${esc(selFile.url)}"></audio>`
      : `<span style="font-size:40px">${KIND_ICON[selFile.kind] || "📦"}</span>`}</div>
      <b style="word-break:break-all">${esc(selFile.name)}</b><div class="meta">${esc(selFile.kind || "")} · ${fmtMB(selFile.size || 0)}</div>
      <dl class="kv" style="margin-top:12px"><dt>Path</dt><dd style="word-break:break-all;font-size:12.5px">${esc(selFile.path)}</dd>${selFile.by ? `<dt>Made by</dt><dd>${esc(selFile.by)}</dd>` : ""}</dl>
      <div class="row" style="margin-top:14px"><a href="${esc(selFile.url)}" download><button class="small">Download</button></a>
        <a href="${esc(selFile.url)}" target="_blank"><button class="small ghost">Open ↗</button></a><span class="grow"></span>
        <button class="small danger" id="lDelOne">Delete</button></div>
      <div class="meta" style="margin-top:8px">Deleted files go to the trash for 30 days.</div>`
      : `<div class="meta">Select a file to preview it.</div>`}</aside></div>`;
  $$("[data-file]").forEach((r) => (r.onclick = (e) => { if (e.target.tagName !== "A" && e.target.tagName !== "INPUT") { LFILTER.sel = r.dataset.file; drawLibrary(); } }));
  $$("[data-check]").forEach((c) => (c.onchange = () => { c.checked ? LCHECK.add(c.dataset.check) : LCHECK.delete(c.dataset.check); drawLibrary(); }));
  $$("[data-gcheck]").forEach((c) => {
    c.indeterminate = c.hasAttribute("data-partial");
    c.onchange = () => { groupFiles(c.dataset.gcheck).forEach((x) => (c.checked ? LCHECK.add(x.url) : LCHECK.delete(x.url))); drawLibrary(); };
  });
  $$("[data-more]").forEach((b) => (b.onclick = () => { const k = b.dataset.more; LOPEN.has(k) ? LOPEN.delete(k) : LOPEN.add(k); drawLibrary(); }));
  $("#lAll").onchange = (e) => { visible.forEach((x) => (e.target.checked ? LCHECK.add(x.url) : LCHECK.delete(x.url))); drawLibrary(); };
  const delFiles = async (files) => {
    if (!files.length || !confirm(`Move ${files.length === 1 ? `"${files[0].name}"` : `${files.length} files`} to the trash?\n\nYou can restore ${files.length === 1 ? "it" : "them"} from Library → Trash for 30 days.`)) return;
    try {
      const r = await api("POST", "/api/library/delete", { items: files.map((x) => x.ref) });
      r.deleted.forEach((d) => files.filter((x) => x.ref.path === d.path).forEach((x) => LCHECK.delete(x.url)));
      if (r.deleted.length) toast(`${r.deleted.length} file${r.deleted.length > 1 ? "s" : ""} moved to the trash`);
      if (r.refused.length) alert("Not deleted:\n\n" + r.refused.map((x) => `• ${x.path} - ${x.reason}`).join("\n"));
      if (files.some((x) => x.url === LFILTER.sel) && r.deleted.length) LFILTER.sel = null;
      LIB = await api("GET", "/api/library");
      drawLibrary();
    } catch (e) { toast("⚠️ " + e.message); }
  };
  const del = $("#lDelete");
  if (del) del.onclick = () => delFiles(all.filter((x) => LCHECK.has(x.url)));
  const one = $("#lDelOne");
  if (one) one.onclick = () => delFiles([selFile]);
  const clr = $("#lClear");
  if (clr) clr.onclick = () => { LCHECK.clear(); drawLibrary(); };
  $("#lSearch").oninput = (e) => { LFILTER.q = e.target.value; const pos = e.target.selectionStart; drawLibrary(); const s = $("#lSearch"); s.focus(); s.setSelectionRange(pos, pos); };
  $("#lKind").onchange = (e) => { LFILTER.kind = e.target.value; drawLibrary(); };
}

// ------------------------------------------------------------------ Settings

async function renderSettingsPage(section) {
  setTop([["Settings"]], "");
  let s;
  try { s = await api("GET", "/api/settings"); } catch (e) { return toast("⚠️ " + e.message); }
  const theme = localStorage.getItem("theme") || "dark";
  const secs = [["appearance", "Appearance"], ["usage", "Usage & budget"], ["keys", "Keys & integrations"], ["video", "Video & render"],
    ["models", "Models"], ["system", "Storage, backups & system check"]];
  const badge = (ok, yes = "Connected", no = "Not set") => ok ? `<span class="ok-badge">${yes}</span>` : `<span class="no-badge">${no}</span>`;
  $("#main").innerHTML = `<div class="settings-grid">
    <nav class="settings-nav">${secs.map(([k, l]) => `<a href="#settings/${k}" class="${(section || "appearance") === k ? "on" : ""}">${l}</a>`).join("")}</nav>
    <div>
      <section class="sec" id="sec-appearance"><h2>Appearance</h2><div class="sub">How BHIM Studio looks on this computer.</div>
        <div class="themes">${[["light", "Light", "#fff", "#f3f3f5"], ["dark", "Dark", "#141416", "#1b1b1e"], ["system", "Match system", "linear-gradient(90deg,#fff 50%,#141416 50%)", "transparent"]]
          .map(([k, l, a, b]) => `<button class="theme-card ${theme === k ? "on" : ""}" data-theme-pick="${k}"><div class="sw" style="background:${a}"><i style="background:${b}"></i><i style="background:${b}"></i></div><b>${l}</b></button>`).join("")}</div></section>
      <section class="sec" id="sec-usage"><h2>Usage &amp; budget</h2><div class="sub">This month · resets on the 1st. Estimates from token counts - your Google bill is exact.</div>
        <div class="card flush"><div class="srow"><div class="grow"><b>Monthly budget (US$)</b><span class="meta">A reminder when you pass it - work is never stopped or capped.</span></div>
          <input id="budget" type="number" min="0" step="1" placeholder="no budget" value="${s.effective_budget ?? ""}" style="width:160px"><button class="small primary" id="saveBudget">Save</button></div></div>
        <div id="spendPage" style="margin-top:16px"></div></section>
      <section class="sec" id="sec-keys"><h2>Keys &amp; integrations</h2><div class="sub">Keys live only in <code>.env</code> (readable only by you) and are never shown here or sent anywhere except their own service.</div>
        <div class="card flush">
          <div class="srow"><div class="grow"><b>Google Gemini</b><span class="meta">Writing, research, images, narration, reading files</span></div>${badge(s.keys.gemini, "Connected", "Missing")}</div>
          <div class="srow"><div class="grow"><b>Freesound</b><span class="meta">Optional, free: a large library of CC0 sound effects</span></div>${badge(s.keys.freesound, "Connected", "Not set")}</div></div>
        <div class="meta" style="margin-top:8px">To add or replace a key: edit <code>.env</code> (see <code>.env.example</code>), then restart with <code>./run.sh</code>.</div></section>
      <section class="sec" id="sec-video"><h2>Video &amp; render</h2><div class="card flush">
          <div class="srow"><div class="grow"><b>Scene visuals</b><span class="meta">VIDEO_MODE in .env</span></div><span>${s.video.mode === "stills" ? "Stills with zoom/pan (free)" : `AI video clips (≈ $${s.video.veo_price}/s)`}</span></div>
          <div class="srow"><div class="grow"><b>Resolution</b></div><span>1080p (${esc(s.video.resolution)})</span></div>
          <div class="srow"><div class="grow"><b>Subtitles</b><span class="meta">Burning in Hindi subtitles needs FFmpeg with libass</span></div><span>${s.video.burn_subtitles ? "Burned in + .srt" : ".srt only"}</span></div>
          <div class="srow"><div class="grow"><b>AI calls at the same time</b><span class="meta">GEMINI_MAX_PARALLEL - more is faster but trips rate limits sooner</span></div><span>${s.video.max_parallel}</span></div>
          <div class="srow"><div class="grow"><b>AI check of each script draft</b><span class="meta">AUTO_SCRIPT_REVIEW</span></div><span>${s.auto_review ? "On" : "Off"}</span></div></div></section>
      <section class="sec" id="sec-models"><h2>Models</h2><div class="card flush">${Object.entries(s.models).map(([k, v]) => `<div class="srow"><div class="grow"><b>${esc(k[0].toUpperCase() + k.slice(1))}</b></div><code>${esc(v)}</code></div>`).join("")}</div>
        <div class="meta" style="margin-top:8px">Change them in <code>.env</code>; check them with <code>.venv/bin/python -m app.ai.check_models</code>.</div></section>
      <section class="sec" id="sec-system"><div id="healthPage"></div></section>
    </div></div>`;
  $$("[data-theme-pick]").forEach((b) => (b.onclick = () => { applyTheme(b.dataset.themePick); renderSettingsPage("appearance"); }));
  $("#saveBudget").onclick = async () => {
    const v = $("#budget").value.trim();
    try { await api("PUT", "/api/settings", { monthly_budget_usd: v === "" ? 0 : +v }); toast("Saved"); loadOverview(); renderSpendPage(); }
    catch (e) { toast("⚠️ " + e.message); }
  };
  renderSpendPage();
  renderHealthPage();
  if (section) setTimeout(() => $(`#sec-${section}`)?.scrollIntoView({ behavior: "smooth" }), 60);
}

// ------------------------------------------------------------------ Agents & tools

let TFILTER = { tab: "all", q: "" };

async function renderAgentsAndTools() {
  setTop([["Agents & tools"]], `<a href="#chat"><button class="small">Ask BHIM for a new tool</button></a>`);
  const [agents, tools] = await Promise.all([api("GET", "/api/bhim/agents"), api("GET", "/api/bhim/tools")]);
  const busyAgents = new Set();
  const live = (OVERVIEW.chats || []).some((c) => ["planning", "running", "delivering"].includes(c.state));
  if (S && working()) S.tasks.filter((t) => t.status === "In Progress").forEach((t) => busyAgents.add(t.agent));
  const draw = () => {
    const shown = tools.filter((t) => (TFILTER.tab === "all" || (TFILTER.tab === "made") === !!t.dynamic)
      && (!TFILTER.q || (t.name + t.description).toLowerCase().includes(TFILTER.q.toLowerCase())));
    $("#agentsPage").innerHTML = `
      <div class="ph"><div><h1>Agents &amp; tools</h1><div class="sub">You talk to BHIM. BHIM plans the work, briefs these agents, checks every result and delivers it.</div></div></div>
      <div class="card flush team"><div class="card-head">Team<span class="grow"></span><span class="meta">${live ? "BHIM is working in a chat" : "idle"}</span></div>
        ${agents.map((a) => `<div class="trow"><span class="av2">${a.emoji}</span><div><b>${esc(a.name)}</b><div class="meta">${esc(a.about)}</div></div>
          <span class="pill ${busyAgents.has(a.id) ? "run" : ""}">${busyAgents.has(a.id) ? "Running" : "Idle"}</span><span class="meta">${a.tools.length} tools</span></div>`).join("")}</div>
      <div class="toolbar"><h2 style="margin:0">Tools</h2><div class="seg">${[["all", `All ${tools.length}`], ["built", `Built-in ${tools.filter((t) => !t.dynamic).length}`],
        ["made", `Made by Tools Manager ${tools.filter((t) => t.dynamic).length}`]].map(([k, l]) => `<button data-tt="${k}" class="${TFILTER.tab === k ? "on" : ""}">${l}</button>`).join("")}</div>
        <span class="grow"></span><input class="search" id="tSearch" placeholder="Search tools" value="${esc(TFILTER.q)}"></div>
      <div class="card flush"><table class="grid"><tr><th>Tool</th><th>Description</th><th>Agents</th><th></th></tr>
        ${shown.map((t) => `<tr><td><b>${esc(t.name)}</b>${t.dynamic ? ` <span class="tag">${t.tested ? "tested" : "untested"}</span>` : ""}</td><td class="meta">${esc(t.description)}</td>
          <td>${t.agents.map((a) => `<span class="tag">${esc((AGENT_META[a] || ["", a])[1])}</span>`).join("")}</td>
          <td>${t.dynamic ? `<button class="small danger" data-rmtool="${esc(t.name)}">Remove</button>` : ""}</td></tr>`).join("")}</table></div>
      <h2>Python packages</h2><div class="card" id="pkgBox"><div class="meta">Loading…</div></div>`;
    $$("[data-tt]").forEach((b) => (b.onclick = () => { TFILTER.tab = b.dataset.tt; draw(); }));
    $("#tSearch").oninput = (e) => { TFILTER.q = e.target.value; const p = e.target.selectionStart; draw(); const x = $("#tSearch"); x.focus(); x.setSelectionRange(p, p); };
    $$("[data-rmtool]").forEach((b) => (b.onclick = async () => {
      if (!confirm(`Remove the tool "${b.dataset.rmtool}"?`)) return;
      await api("DELETE", `/api/bhim/tools/${b.dataset.rmtool}`); renderAgentsAndTools();
    }));
    api("GET", "/api/bhim/packages").then((p) => {
      const inst = Object.keys(p.installed);
      $("#pkgBox").innerHTML = `<div class="meta">The Tools Manager installs proven packages instead of writing them itself. Vetted ones install automatically; anything else asks you first in the chat.</div>
        <p><b>Installed by agents:</b> ${inst.length ? inst.map((k) => `<span class="tag">${esc(k)}</span>`).join("") : "none yet"}</p>
        <p><b>Vetted:</b> ${Object.entries(p.vetted).map(([k, v]) => `<span class="tag" title="${esc(v)}">${esc(k)}</span>`).join("")}</p>`;
    });
  };
  draw();
  $("#toolsPage").innerHTML = "";
}


async function renderFileTrash() {
  const el = $("#fileTrash");
  if (!el) return;
  const t = await api("GET", "/api/library/trash");
  const day = (x) => new Date(x * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  trashList(el, {
    items: t.items, what: "file", empty: "No deleted files.",
    row: (x) => `<div class="grow"><b>${esc(x.name)}</b><span class="meta">from ${x.origin.type === "chat" ? "a BHIM chat" : x.origin.type === "asset" ? "your " + esc({ ambience: "background sounds", music: "music", sfx: "sound effects" }[x.origin.id] || x.origin.id) : "project " + esc(x.origin.id)} · ${esc(x.origin.path)}
      · ${fmtMB(x.size || 0)} · deleted ${day(x.at)} · removed for good ${day(x.purge_at)}</span></div>`,
    restore: (id) => api("POST", `/api/library/trash/${id}/restore`),
    purge: (id) => api("DELETE", `/api/library/trash/${id}`),
    after: renderFileTrash,
  });
}


// ------------------------------------------------------------------ Library → Music & sounds (your own audio)

const SOUND_AREAS = {
  ambience: { title: "Background sounds", what: "background sound",
    help: "Ambience the AI can place under scenes (rain, temple bells, crowd…). The file and folder names become its tags - name them clearly, e.g. rain/heavy-monsoon-rain.mp3." },
  music: { title: "Background music", what: "music track",
    help: "Plays quietly under the whole video, ducks under the voice and fades out at the end. Choose which track every video uses." },
  sfx: { title: "Sound effects", what: "sound effect",
    help: "Used first when a script asks for an effect (door creak, thunder…) before searching free online libraries. Name files by what they sound like." },
};

async function renderSoundsTab(body) {
  let d;
  try { d = await api("GET", "/api/library/sounds"); } catch (e) { body.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const builtin = SOUNDS.filter((x) => x.source !== "library");
  const list = (area) => {
    const items = d[area];
    const music = area === "music";
    return `<div class="card flush" style="margin-bottom:22px"><div class="card-head">${SOUND_AREAS[area].title} <span class="tag">${items.length}</span></div>
      <div class="meta" style="padding:10px 20px 0">${SOUND_AREAS[area].help}</div>
      ${music ? `<div class="srow"><label class="check" style="margin:0"><input type="radio" name="musicDef" value="none" ${d.music_default === "none" ? "checked" : ""}> No background music</label></div>` : ""}
      ${items.length ? items.map((x) => `<div class="srow">
          ${music ? `<input type="radio" name="musicDef" value="${esc(x.path)}" title="Use for every video"
            ${d.music_default === x.path || (!d.music_default && x === items[0]) ? "checked" : ""}>` : ""}
          <div class="grow"><b>${esc(x.name)}</b><span class="meta">${esc(x.path)} · ${fmtMB(x.size)}</span></div>
          <audio controls preload="none" src="${esc(x.url)}" style="height:32px;width:260px"></audio>
          <button class="small danger" data-sdel="${esc(area)}|${esc(x.path)}">Delete</button></div>`).join("")
        : `<div class="meta" style="padding:14px 20px">None yet - add some above.</div>`}</div>`;
  };
  body.innerHTML = `
    <div class="card"><h3>Add your own</h3>
      <div class="row" style="align-items:flex-end">
        <div style="width:220px"><label>Type</label><select id="sArea">
          <option value="ambience">Background sound</option><option value="music">Background music</option><option value="sfx">Sound effect</option></select></div>
        <div class="grow" id="sFolderBox"><label>Folder / tag <span class="meta">(optional)</span></label><input id="sFolder" placeholder="e.g. horror, rain, temple"></div>
        <label class="btnlike" style="margin:0"><span class="tag" style="cursor:pointer;padding:9px 16px;background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:650">＋ Choose files</span>
          <input type="file" id="sFiles" accept=".mp3,.wav,.ogg,.m4a,.aac,.flac,audio/*" multiple hidden></label></div>
      <div class="meta" id="sHelp" style="margin-top:8px"></div>
      <div class="meta" style="margin-top:4px">.mp3 .wav .ogg .m4a .aac .flac · up to 200 MB each · use only sounds you have the right to use (e.g. the YouTube Audio Library, Pixabay).</div>
      <div id="sProgress" class="meta" style="margin-top:6px"></div></div>
    ${list("ambience")}${list("music")}${list("sfx")}
    <div class="card flush"><div class="card-head">Built-in ambiences <span class="tag">${builtin.length}</span><span class="grow"></span><span class="meta">made by the studio, always available</span></div>
      <table class="grid">${builtin.map((x) => `<tr><td><b>${esc(soundName(x.id))}</b></td><td class="meta">${esc(x.tags)}</td></tr>`).join("")}</table></div>`;
  const syncArea = () => {
    const a = $("#sArea").value;
    $("#sHelp").textContent = SOUND_AREAS[a].help;
    $("#sFolderBox").style.visibility = a === "music" ? "hidden" : "visible";
  };
  $("#sArea").onchange = syncArea;
  syncArea();
  $("#sFiles").onchange = async (e) => {
    const files = [...e.target.files];
    e.target.value = "";
    let ok = 0;
    const bad = [];
    for (const [i, f] of files.entries()) {
      $("#sProgress").textContent = `Uploading ${i + 1}/${files.length}: ${f.name}…`;
      const fd = new FormData();
      fd.append("area", $("#sArea").value); fd.append("folder", $("#sFolder").value); fd.append("file", f);
      const res = await fetch("/api/library/sounds", { method: "POST", body: fd });
      const j = await res.json().catch(() => ({}));
      if (res.ok) ok++; else bad.push(`${f.name}: ${j.detail || res.statusText}`);
    }
    toast(`${ok} file${ok === 1 ? "" : "s"} added`);
    if (bad.length) alert("Not added:\n\n" + bad.join("\n"));
    await loadSounds();
    renderSoundsTab(body);
  };
  $$("[data-sdel]").forEach((b) => (b.onclick = async () => {
    const [area, path] = b.dataset.sdel.split("|");
    if (!confirm(`Move "${path}" to the trash?\n\nYou can restore it from Library → Trash for 30 days.`)) return;
    try { await api("POST", "/api/library/sounds/delete", { area, path }); toast("Moved to the trash"); await loadSounds(); renderSoundsTab(body); }
    catch (err) { toast("⚠️ " + err.message); }
  }));
  $$("input[name=musicDef]").forEach((r) => (r.onchange = async () => {
    try { await api("PUT", "/api/library/music-default", { file: r.value }); toast(r.value === "none" ? "No background music" : `Every video uses ${r.value}`); }
    catch (err) { toast("⚠️ " + err.message); }
  }));
}
