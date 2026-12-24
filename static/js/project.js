// The project page: header, long-video part switcher, tabs, job status. Tab contents are in tabs.js.

let TAB = "overview";
const PROJECT_TABS = [["overview", "Overview"], ["script", "Script"], ["scenes", "Scenes"], ["voice", "Voice & audio"],
  ["takes", "Takes"], ["continuity", "Continuity"], ["publish", "Publish"], ["files", "Files"], ["history", "History"]];

function openProject(slug, tab) {
  const h = `#p/${slug}${tab && tab !== "overview" ? "/" + tab : ""}`;
  if (location.hash !== h) location.hash = h;
  else loadProject(slug, tab || "overview");
}

async function loadProject(slug, tab = "overview") {
  if (current !== slug) { lastSig = ""; asSig = ""; pendingFiles = []; }
  current = slug;
  TAB = PROJECT_TABS.some(([k]) => k === tab) ? tab : "overview";
  if (!OVERVIEW.projects.length) await loadOverview();
  await refresh(true);
}

function signature(d) {
  // everything except live progress text, so typing isn't interrupted by progress updates
  const j = d.job || {};
  return JSON.stringify([d.stage, d.research, d.script, d.test, d.final, d.preview, d.settings, d.branding, j.state, j.name, d.queue,
    d.series, d.advice?.length, d.autopilot_note, d.spend_gate, d.paid_steps, d.locks]);
}

async function refresh(force = false) {
  if (!current) return;
  let d;
  try { d = await api("GET", "/api/projects/" + encodeURIComponent(current)); }
  catch (e) { toast("⚠️ " + e.message); if (/not found/i.test(e.message)) location.hash = "#projects"; return; }
  if (d.slug !== current) return;   // the user moved on while this was loading
  data = d;
  renderJob();
  renderAssistant();
  const sig = signature(d);
  const editing = document.activeElement && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)
    && $("#main").contains(document.activeElement);
  if (force || (sig !== lastSig && !editing)) {
    const prevState = JSON.parse(lastSig || "[]")[8];
    lastSig = sig;
    render();
    if (prevState === "running" && d.job?.state !== "running") loadOverview().then(() => { if (data?.slug === current) renderSeriesBar(); });
  }
  schedulePoll();
}

const longVideo = () => !!(data && (data.part_of || data.kind === "series"));

function busy() {
  return data && (data.job?.state === "running" || (data.queue || []).length > 0);
}

function schedulePoll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(() => refresh(false), busy() ? 2500 : 15000);
}

// Cancelling a batch can mean paying twice, so it always asks first.
async function drawNow(button) {
  const n = (data.image_batch?.ids || []).length;
  if (!confirm(`Cancel the economy batch and draw its ${n} pictures now at the normal price (≈ ${money(n * IMAGE_USD)})?\n\n`
    + "Google may still bill the cancelled batch, so these pictures could be paid twice.")) return;
  if (button) button.disabled = true;
  try { await api("POST", `/api/projects/${current}/images/draw-now`, { confirm: true }); toast("Switching to drawing now…"); }
  catch (e) { toast("⚠️ " + e.message); if (button) button.disabled = false; }
  refresh(true);
}

// A batch nobody is waiting for is shown until it is collected or you give it up.
function batchNotice() {
  const b = data.image_batch;
  return `<div class="row" style="flex-wrap:wrap"><div class="msg grow">📦 An economy batch of ${(b.ids || []).length} pictures is outstanding${b.state === "open" || b.name ? "" : " and was never confirmed"}. Nothing else is drawn until it is collected or given up.</div>
    <button class="small" id="collectBatchBtn">↻ Collect it</button><button class="small" id="giveUpBatchBtn">⚡ Draw now</button></div>`;
}

function bindBatchNotice() {
  const c = $("#collectBatchBtn"), g = $("#giveUpBatchBtn");
  if (c) c.onclick = () => act(() => api("POST", `/api/projects/${current}/images/retry-failed`), "Looking for the batch…");
  if (g) g.onclick = () => drawNow(g);
}

// Batch pictures on disk that were never checked: your call, and the old files are kept either way.
function uncheckedNotice() {
  return `<div class="row" style="flex-wrap:wrap"><div class="msg grow">🖼 ${data.unchecked_pictures.length} picture(s) from an economy batch were never checked.</div>
    <button class="small" id="keepUnchecked">Keep them</button><button class="small" id="redrawUnchecked">Draw new ones</button></div>`;
}

function bindUncheckedNotice() {
  const answer = (keep, question, done) => () => {
    if (confirm(question)) act(() => api("POST", `/api/projects/${current}/images/unchecked`, { keep, confirm: true }), done);
  };
  const k = $("#keepUnchecked"), r = $("#redrawUnchecked");
  if (k) k.onclick = answer(true, "Keep these pictures? They are checked, not drawn again. A missing or damaged one is drawn anew.", "Checking them…");
  if (r) r.onclick = answer(false, `Draw new pictures at the normal price (≈ ${money(data.unchecked_pictures.length * IMAGE_USD)})? These may already have been paid for. The old files are kept in images/kept.`, "Drawing…");
}

function renderJob() {
  const box = $("#jobBox");
  if (!box || !data) return;
  const j = data.job || {};
  const q = data.queue || [];
  if (j.state === "running" || q.length) {
    const pct = j.total ? Math.round((100 * j.done) / j.total) : 5;
    box.className = "job";
    const stopping = /^Stopping/.test(j.message || "");
    box.innerHTML = `<div class="row"><div class="msg grow">${esc(j.message || "Working…")}</div>
        ${data.image_batch && !data.image_batch.switch_now ? `<button class="small primary" id="drawNowBtn" title="Cancel the economy batch and draw these pictures right away at the normal price">⚡ Draw now instead</button>` : ""}
        <button class="small danger" id="stopJobBtn" ${stopping ? "disabled" : ""} title="Stop before the next paid AI call">${stopping ? "Stopping…" : "■ Stop"}</button></div>
      ${q.length ? `<div class="meta">Queued next: ${esc(q.join(", "))}</div>` : ""}
      <div class="bar"><div style="width:${pct}%"></div></div>`;
    $("#stopJobBtn").onclick = () => stopProject(current);
    const dn = $("#drawNowBtn");
    if (dn) dn.onclick = () => drawNow(dn);
  } else if (j.state === "error" || j.state === "paused" || j.state === "stopped") {
    box.className = "job error";
    box.innerHTML = `<div class="row"><div class="msg grow">${j.state === "paused" ? "⏸ Paused" : j.state === "stopped" ? "■ Stopped by you" : "⚠️ Stopped"} during "${esc(j.name)}": ${esc(j.state === "stopped" ? (j.message || "").replace(/^Stopped by you\.?\s*/, "") : j.message)}</div>
      <button class="primary small" id="resumeBtn">↻ Resume</button></div>${data.image_batch ? batchNotice() : ""}${data.unchecked_pictures ? uncheckedNotice() : ""}`;
    bindBatchNotice();
    bindUncheckedNotice();
    $("#resumeBtn").onclick = async () => {
      // a step that buys AI video says what it costs, and starts only if you agree
      let paid = "";
      if (!SYS.stills_mode && ["test_video", "clips"].includes(data.stage)) {
        const c = data.cost || {}, g = data.spend_gate;
        if (!confirm(`Resume makes paid AI video: ${c.clips_to_make ?? "the remaining"} clip(s), about ${money(c.usd || 0)} (more if a clip has to be made again).`
          + (g ? (g.approved_usd === null ? "\n\nYou have not approved an amount for this video." : `\n\nApproved for this video: ${money(g.approved_usd)} in total.`) : "")
          + "\n\nStart it?")) return;
        paid = "?confirm=true";
      }
      act(() => api("POST", `/api/projects/${current}/resume${paid}`), "Resuming from the saved checkpoint…");
    };
  } else if (data.image_batch) {
    box.className = "job error";
    box.innerHTML = batchNotice();
    bindBatchNotice();
  } else {
    box.className = "";
    box.innerHTML = "";
  }
}

function statusPill(d) {
  const j = d.job || {};
  if (j.state === "running" || (d.queue || []).length) return `<span class="pill run">${esc(j.name ? j.name[0].toUpperCase() + j.name.slice(1) : "Working")}</span>`;
  if (j.state === "error") return `<span class="pill bad">Stopped</span>`;
  if (j.state === "paused") return `<span class="pill wait">Paused</span>`;
  if (j.state === "stopped") return `<span class="pill wait">Stopped by you</span>`;
  if (d.stage === "done") return `<span class="pill ok">✓ Complete</span>`;
  const a = card(d.slug)?.attention;
  return a ? `<span class="pill wait">Waiting on you</span>` : "";
}

function render() {
  const d = data;
  const title = d.script?.title_hi || d.topic;
  const mainId = d.part_of?.id;
  const mainCard = mainId ? card(mainId) : null;
  setTop([["Projects", "#projects"], ...(mainId ? [[esc(mainCard ? projectTitle(mainCard) : "Long video"), `#p/${mainId}`]] : []),
    [`<span class="hi">${esc(title)}</span>`]],
    `${statusPill(d)}
     ${["review", "done"].includes(d.stage) && !d.settings.autopilot ? "" : `<button class="small ${d.settings.autopilot ? "primary" : ""}" id="autoBtn" aria-pressed="${!!d.settings.autopilot}"
       title="Approve every step automatically until the video is ready for you${d.part_of ? " (the whole long video, every part)" : ""}" aria-label="Autopilot: ${d.settings.autopilot ? "On" : "Off"}">🤖 <span class="lbl">Autopilot: </span>${d.settings.autopilot ? "On" : "Off"}</button>`}
     <a href="/api/projects/${encodeURIComponent(d.slug)}/download.zip${d.final ? "?folder=publish" : ""}"><button class="small" title="Download" aria-label="Download">⬇<span class="lbl"> Download</span></button></a>`);
  const n = d.script?.scenes?.length;
  const tabs = PROJECT_TABS.filter(([k]) => d.kind !== "series" || ["overview", "publish", "files", "history"].includes(k))
    .map(([k, label]) => `<a href="#p/${d.slug}${k === "overview" ? "" : "/" + k}" class="${TAB === k ? "on" : ""}">${label}${
      k === "scenes" && n ? `<span class="n">${n}</span>` : ""}${k === "overview" && card(d.slug)?.attention ? `<span class="dotn"></span>` : ""}</a>`).join("");
  const g = genreInfo(d.settings.genre);
  const dur = d.final?.duration ? fmtDur(d.final.duration) : `${d.settings.duration_min} min`;
  const tall = d.settings.orientation === "vertical";      // videos made before the setting existed have none: 16:9
  document.body.classList.toggle("vertical-video", tall);
  // the shape can change only while nothing has been drawn (the server checks the same)
  const canReshape = d.kind !== "series" && !d.part_of && !busy() && !d.test && !d.image_batch
    && !(d.script?.scenes || []).some((s) => (s.shots || []).some((x) => x.image));
  $("#main").innerHTML = `
    <div id="seriesBar"></div>
    <div class="proj-head"><div class="grow"><h1>${esc(title)}</h1>
      <div class="chips"><span class="tag">${esc(g.label || "")}</span>${d.part_of ? `<span class="tag">Part ${d.part_of.k} of ${d.part_of.n}</span>` : ""}
        ${d.kind === "series" ? `<span class="tag">${d.series.n} parts</span>` : ""}
        ${d.episode ? `<a class="tag" href="#p/${esc(d.episode.prev)}" title="Continues this video">Episode ${d.episode.n} · «${esc(d.episode.series_title)}»</a>` : ""}<span class="tag">${esc(dur)}</span>${canReshape ? `<select id="projShape" class="tag" aria-label="Video orientation">${[["vertical", "Vertical 9:16"], ["horizontal", "Horizontal 16:9"]]
          .map(([v, l]) => `<option value="${v}" ${(v === "vertical") === tall ? "selected" : ""}>${l}</option>`).join("")}</select>` : `<span class="tag">${tall ? "9:16" : "16:9"}</span>`}
        <span class="tag">${esc(edited(card(d.slug)?.updated))}</span><span class="tag" id="projSpend" style="display:none"></span></div></div></div>
    ${!d.settings.channel_id && d.stage !== "done" && CHANNELS.length ? `<div class="banner">⚠ <span class="grow">No channel assigned - the script, intro, ending and voice use generic defaults.</span>
      <select id="projChannel" ${busy() ? "disabled" : ""}><option value="">Assign channel…</option>${channelChoices().map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("")}</select></div>` : ""}
    ${d.settings.autopilot && d.autopilot_note ? `<div class="banner">🤖 <span class="grow">Autopilot is waiting for you: ${esc(d.autopilot_note)}</span></div>` : ""}
    <nav class="tabs">${tabs}</nav>
    <div id="jobBox"></div>
    <div id="tabBody">${renderTab()}</div>`;
  renderJob();
  renderSeriesBar();
  bindTab();
  loadProjectSpend();
  if (window.bhimButtonUpdate) bhimButtonUpdate();
  const ab = $("#autoBtn");
  if (ab) ab.onclick = async () => {
    const on = !d.settings.autopilot;
    // a part has no switch of its own: it is the whole long video's (which may have been deleted)
    const target = d.part_of && card(d.part_of.id) ? d.part_of.id : current;
    if (on && !confirm((d.part_of ? "This is for the whole long video, every part.\n\n" : "") + "Turn Autopilot on? Every step is approved without you, including the paid voice and pictures, and missing sound effects are searched for. It switches off when the video is ready: you approve and upload it.")) return;
    ab.disabled = true;
    try { await api("POST", `/api/projects/${target}/autopilot`, { on }); toast(`Autopilot ${on ? "on" : "off"}`); }
    catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
  const ps = $("#projShape");
  if (ps) ps.onchange = async () => {
    try { await api("PATCH", `/api/projects/${current}/settings`, { orientation: ps.value }); toast(`This video is now ${ps.value}`); }
    catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
  const pc = $("#projChannel");
  if (pc) pc.onchange = async () => {
    try {
      await api("PATCH", `/api/projects/${current}/settings`, { channel_id: pc.value });
      const c = CHANNELS.find((x) => x.id === pc.value);
      toast(c ? `Channel set to ${c.name}${longVideo() ? " for the whole long video (every part)" : ""}${c.intro || c.outro ? " - its intro and ending will be used" + (longVideo() ? " once, on the complete video" : "") : ""}` : "No channel");
    } catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
}

const fmtDur = (s) => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`; };
const edited = (t) => {
  if (!t) return "";
  const days = Math.floor((Date.now() / 1000 - t) / 86400);
  return days <= 0 ? "Edited today" : days === 1 ? "Edited yesterday" : `Edited ${days} days ago`;
};

const waiting = (msg) => `<div class="empty">⏳ ${msg}</div>`;
const footer = (inner) => `<div class="footer-bar">${inner}</div>`;

// ------------------------------------------------------------------ long video: every part one click away

function seriesInfo(d) {
  // the main project of this long video and its parts, with each part's live state
  const main = d.kind === "series" ? card(d.slug) || { slug: d.slug, parts: d.series.parts } : d.part_of ? card(d.part_of.id) : null;
  if (!main || !main.parts) return null;
  const parts = main.parts.map((p) => {
    const c = p.slug ? card(p.slug) : null;
    let label, cls;
    if (p.status === "done" || p.status === "joined") { label = "approved"; cls = "ok"; }
    else if (c?.job?.state === "running" || c?.queue?.length) { label = c.job?.name || "working"; cls = "run"; }
    else if (c?.attention) { label = "needs you"; cls = "wait"; }
    else if (c) { label = stageLabel(c.stage).replace(/^\d · /, ""); cls = ""; }
    else { label = "not started"; cls = ""; }
    return { ...p, card: c, label, cls };
  });
  return { main, parts, action: main.attention && ["start", "merge"].includes(main.attention.kind) ? main.attention.action : null };
}

function renderSeriesBar() {
  const el = $("#seriesBar");
  if (!el || !data) return;
  const s = seriesInfo(data);
  if (!s) { el.innerHTML = ""; return; }
  const here = data.slug;
  const merged = s.main.stage === "done";
  const skipped = s.main.full_video_skipped;
  const chip = (p) => p.slug
    ? `<a class="part ${p.slug === here ? "on" : ""}" href="#p/${p.slug}">Part ${p.k} <span class="s ${p.cls}">${esc(p.label)}</span></a>`
    : `<span class="part todo">Part ${p.k} <span class="s">${esc(p.label)}</span></span>`;
  el.innerHTML = `<div class="series-bar"><span class="lbl">🧩 Long video</span>
      <a class="part ${s.main.slug === here ? "on" : ""}" href="#p/${s.main.slug}">${merged && !skipped ? "✓ Complete video" : "Whole video"}</a>
      <span class="arrow">›</span>${s.parts.map(chip).join(`<span class="arrow">›</span>`)}
      ${merged ? "" : `<span class="arrow">›</span><a class="part ${s.action?.label?.startsWith("Create full") ? "" : "todo"}" href="#p/${s.main.slug}">🔗 Full video</a>`}
      <span class="grow"></span>
      ${s.action ? `<button class="primary small" data-action='${esc(JSON.stringify(s.action))}' ${busy() && s.main.slug === here ? "disabled" : ""}>${
        s.action.label.startsWith("Create full") ? "🔗 " : "▶ "}${esc(s.action.label)}</button>` : ""}</div>
    ${nextPartCta(s)}`;
}

function nextPartCta(s) {
  // on a part that is approved: say plainly what comes next, with the button right there
  if (!data.part_of || data.stage !== "done") return "";
  const next = s.parts.find((p) => p.k === data.part_of.k + 1);
  if (s.action) return `<div class="next-cta">✅ <div class="grow"><b>Part ${data.part_of.k} is approved.</b>
      <div class="meta">${s.action.label.startsWith("Merge") ? "Every part is approved - join them into one complete video." : `Next: ${esc(s.action.label.toLowerCase())}.`}</div></div>
      <button class="primary" data-action='${esc(JSON.stringify(s.action))}'>${esc(s.action.label)} →</button></div>`;
  if (next?.slug) return `<div class="next-cta">✅ <div class="grow"><b>Part ${data.part_of.k} is approved.</b><div class="meta">Part ${next.k} is ${esc(next.label)}.</div></div>
      <a href="#p/${next.slug}"><button class="primary">Go to part ${next.k} →</button></a></div>`;
  return "";
}

// one handler for every action button the server describes ({label, method, url, confirm, open, tab, open_result})
async function stopProject(slug, btn) {
  if (!confirm("Stop now? Nothing more is spent. Finished work is kept and Resume continues from the same point.")) return;
  if (btn) btn.disabled = true;
  try {
    const r = await api("POST", `/api/projects/${encodeURIComponent(slug)}/stop`);
    toast(r.stopped ? "Stopping - the call already in progress finishes and is kept" : "Nothing was running");
    await loadOverview();
    if (current === slug) refresh(true); else if (ROUTE[0] === "runs") renderRunsPage(); else route();
  } catch (e) { toast("⚠️ " + e.message); if (btn) btn.disabled = false; }
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-stop]");
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  stopProject(b.dataset.stop, b);
}, true);

async function runAction(a, btn) {
  if (a.confirm && !confirm(a.confirm)) return;
  if (a.open) return openProject(a.open, a.tab);
  if (btn) btn.disabled = true;
  try {
    const r = await api(a.method || "POST", a.url, a.body || undefined);
    toast("On it…");
    await loadOverview();
    if (a.open_result && r?.slug) return openProject(r.slug);
    if (current) refresh(true); else route();
  } catch (e) { toast("⚠️ " + e.message); if (btn) btn.disabled = false; }
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-action]");
  if (!b) return;
  e.preventDefault();
  try { runAction(JSON.parse(b.dataset.action), b); } catch (err) { toast("⚠️ " + err.message); }
});
