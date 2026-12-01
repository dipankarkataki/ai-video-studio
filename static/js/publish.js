// 🚀 Publish: everything of the selected channel that is ready to go out, almost ready, scheduled or published.

let PUB = null;
let pubTimer = null;

async function renderPublishPage() {
  setTop([["🚀 Publish"]]);
  $("#main").innerHTML = waiting("Loading…");
  await pubLoad();
}

async function pubLoad() {
  clearTimeout(pubTimer);
  if (ROUTE[0] !== "publish") return;
  try { PUB = await api("GET", "/api/publish"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  pubRender();
  if (PUB.ready.some((x) => x.status.state === "uploading")) pubTimer = setTimeout(pubLoad, 3000);
}

function pubName(x) {
  return x.part ? `<span class="tag">Part ${x.part.k}/${x.part.n}</span> ` : "";
}

function pubRow(x, mode) {
  const st = x.status || {};
  const thumb = x.thumb ? `<img src="${esc(x.thumb)}" alt="">` : `<div class="pub-noimg">🎬</div>`;
  const shorts = (x.shorts || []).length ? `<div class="meta">📱 ${x.shorts.length} Short${x.shorts.length > 1 ? "s" : ""}:
      ${x.shorts.map((s) => s.uploaded ? `<a href="${esc(s.uploaded)}" target="_blank" rel="noopener">#${s.n} ✓</a>`
        : mode === "ready" && x.can_upload ? `<button class="small ghost" data-pubshort="${esc(x.slug)}|${s.n}">#${s.n} upload</button>` : `#${s.n}`).join(" ")}</div>` : "";
  let right = "";
  if (mode === "ready") {
    if (st.state === "uploading") right = `<span class="pill run">${esc(st.label)}</span>`;
    else if (!x.destination) right = `<a href="#channels" class="meta">Choose its YouTube channel →</a>`;
    else if (!x.can_upload) right = `<a href="#grow" class="meta">Reconnect ${esc(x.destination)} to upload →</a>`;
    else right = `<div class="pub-up" data-slug="${esc(x.slug)}">
        <select class="small pub-priv">${[["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"], ["schedule", "Schedule…"]]
          .map(([v, l]) => `<option value="${v}" ${v === (SYS.prefs?.DEFAULT_UPLOAD_PRIVACY || "private") ? "selected" : ""}>${l}</option>`).join("")}</select>
        <input type="datetime-local" class="small pub-when" hidden>
        <label class="check small"><input type="checkbox" class="pub-kids" ${x.kids ? "checked" : ""}> kids</label>
        <button class="small primary pub-go">${st.state === "paused" ? "Continue upload" : "📤 Upload"}</button></div>`;
  } else if (mode === "almost") {
    right = `<a href="#p/${esc(x.slug)}"><button class="small primary">Review & approve →</button></a>`;
  } else {
    right = `<span class="pill ${st.state === "scheduled" ? "wait" : "ok"}">${esc(st.label)}${st.at ? " · " + new Date(st.at).toLocaleString() : ""}</span>
      ${st.url ? `<a href="${esc(st.url)}" target="_blank" rel="noopener" class="small">▶ YouTube</a>` : ""}`;
  }
  return `<div class="pub-row"><a href="#p/${esc(x.slug)}/publish" class="pub-thumb">${thumb}</a>
    <div class="grow pub-main"><a href="#p/${esc(x.slug)}/publish" class="pub-title hi">${pubName(x)}${esc(x.title || "")}</a>
      <div class="meta">${x.series_title ? esc(x.series_title) + " · " : ""}${x.duration ? fmtDur(x.duration) : ""}
        ${x.launch != null ? ` · launch check <b>${x.launch}/10</b>` : ""}${x.destination ? ` · to 📺 ${esc(x.destination)}` : ""}</div>
      <div class="meta">💰 cost to make: <b>${money(x.cost?.usd || 0)}</b>${x.cost?.per_minute ? ` · ${money(x.cost.per_minute)} per minute` : ""}
        <button class="small ghost" data-whycost="${esc(x.slug)}">Why this cost?</button></div>${shorts}
      <div class="cost-detail" id="cost-${esc(x.slug)}" hidden></div></div>
    <div class="pub-act">${right}</div></div>`;
}

function pubTotals(t) {
  if (!t) return "";
  return `<div class="card"><div class="row"><b class="grow">💰 What all your videos cost to make</b>
      <span class="meta">estimates from your price settings - Google's bill is the truth</span></div>
    <div class="kpis"><div class="kpi"><div class="n">${money(t.videos_usd)}</div><div class="l">all ${t.videos} video${t.videos === 1 ? "" : "s"}</div></div>
      <div class="kpi"><div class="n">${t.per_finished_video != null ? money(t.per_finished_video) : "-"}</div><div class="l">per finished video</div></div>
      <div class="kpi"><div class="n">${t.per_finished_minute != null ? money(t.per_finished_minute) : "-"}</div><div class="l">per finished minute</div></div>
      <div class="kpi"><div class="n">${money(t.other_usd)}</div><div class="l">not tied to a video (ideas, analysis, chats)</div></div></div>
    ${t.deleted_videos_usd ? `<div class="meta">Plus ${money(t.deleted_videos_usd)} spent on videos you deleted.</div>` : ""}</div>`;
}

async function pubCostDetail(slug) {
  const box = $(`#cost-${CSS.escape(slug)}`);
  if (!box) return;
  if (!box.hidden) { box.hidden = true; return; }
  box.hidden = false;
  box.innerHTML = `<div class="meta">Counting…</div>`;
  let r;
  try { r = await api("GET", `/api/projects/${encodeURIComponent(slug)}/cost-review`); } catch (e) { box.innerHTML = `<div class="err">${esc(e.message)}</div>`; return; }
  const tip = (t) => `<li class="cost-${t.kind}"><b>${esc(t.title)}</b>${t.usd ? ` <span class="pill ${t.kind === "keep" ? "ok" : "wait"}">${t.kind === "keep" ? "saved" : "wasted"} ~${money(t.usd)}</span>` : ""}
      <div class="meta">${esc(t.detail)}</div></li>`;
  const avoid = r.tips.filter((t) => t.kind === "avoid"), keep = r.tips.filter((t) => t.kind === "keep"), info = r.tips.filter((t) => t.kind === "info");
  const fx = r.fix || {};
  box.innerHTML = `<div class="card flush" style="margin-top:8px"><div class="card-head">Why it cost ${money(r.usd)} <span class="meta">${r.calls} AI calls${r.minutes ? ` · ${r.minutes} min` : ""}</span></div>
    <div style="padding:8px 14px"><table class="grid">${r.steps.map((s) => `<tr><td>${esc(s.label)}</td><td style="width:45%"><div class="bar"><i style="width:${Math.max(2, Math.round(s.share * 100))}%"></i></div></td>
      <td style="text-align:right">${money(s.usd)}</td><td class="meta" style="text-align:right">${Math.round(s.share * 100)}%</td></tr>`).join("")}</table>
    ${avoid.length ? `<h4>⚠️ Avoid</h4><ul class="cost-list">${avoid.map(tip).join("")}</ul>` : ""}
    ${keep.length ? `<h4>✅ Keep</h4><ul class="cost-list">${keep.map(tip).join("")}</ul>` : ""}
    ${info.length ? `<h4>💡 Option</h4><ul class="cost-list">${info.map(tip).join("")}</ul>` : ""}
    <h4>One-click fix: teach the agents</h4>
    ${fx.applied ? `<div class="meta">✓ Applied ${new Date(fx.applied.at * 1000).toLocaleString()}: ${fx.applied.rules.map((x) => esc(x.rule)).join(" · ")}</div>
        <button class="small" data-costundo="${esc(slug)}">↶ Undo</button>`
      : fx.can_apply ? `<div class="meta">Adds ${fx.plan.length} permanent rule${fx.plan.length > 1 ? "s" : ""} from this video's real numbers. Every script, storyboard, picture and title step reads them from now on. Undo removes exactly these.</div>
        <ul class="cost-list">${fx.plan.map((x) => `<li>${esc(x.rule)}<div class="meta">${esc(x.evidence)}</div></li>`).join("")}</ul>
        <button class="small primary" data-costfix="${esc(slug)}">⚡ Teach the agents</button>`
      : `<div class="meta">Nothing in this video's cost needs a fix.</div>`}
    <div class="meta" style="margin-top:6px">${esc(r.estimate_note)}</div></div></div>`;
  $$("[data-costfix]", box).forEach((b) => (b.onclick = async () => {
    if (!confirm("Add these rules for the agents? You can undo it.")) return;
    try { await api("POST", `/api/projects/${encodeURIComponent(slug)}/cost-review/fix`); toast("The agents will follow these from the next video"); box.hidden = true; pubCostDetail(slug); }
    catch (e) { toast("⚠️ " + e.message); }
  }));
  $$("[data-costundo]", box).forEach((b) => (b.onclick = async () => {
    try { await api("POST", `/api/projects/${encodeURIComponent(slug)}/cost-review/undo`); toast("Rules removed"); box.hidden = true; pubCostDetail(slug); }
    catch (e) { toast("⚠️ " + e.message); }
  }));
}

function pubRender() {
  const p = PUB;
  const chName = (CHANNELS.find((c) => c.id === p.channel) || {}).name;
  const block = (title, items, mode, empty) => `<div class="card flush"><div class="card-head">${title} <span class="tag">${items.length}</span></div>
    ${items.length ? items.map((x) => pubRow(x, mode)).join("") : `<div class="meta" style="padding:14px 16px">${empty}</div>`}</div>`;
  $("#main").innerHTML = `<div class="ph"><div><h1>Publish</h1><div class="sub">${chName ? `📺 ${esc(chName)} - ` : "All channels - "}videos ready to go out, almost ready, and already on YouTube.</div></div></div>
    ${pubTotals(p.cost_total)}
    ${block("Ready to publish", p.ready, "ready", "Nothing waiting. Approved videos and episodes appear here.")}
    ${p.almost.length ? block("Almost ready - waiting for your final approval", p.almost, "almost", "") : ""}
    ${block("Scheduled & published", p.done, "done", "Nothing uploaded yet.")}
    <div class="meta" style="margin-top:8px">Uploads only happen on your click. Until your Google Cloud project passes YouTube's free API audit, YouTube keeps uploads private.</div>`;
  $$(".pub-up").forEach((box) => {
    const sel = $(".pub-priv", box), when = $(".pub-when", box);
    sel.onchange = () => { when.hidden = sel.value !== "schedule"; };
    $(".pub-go", box).onclick = async () => {
      const x = p.ready.find((r) => r.slug === box.dataset.slug);
      const v = sel.value;
      if (v === "schedule" && !when.value) return toast("Pick the date and time it goes public");
      if (!confirm(`Upload "${x.title}" to ${x.destination} (${v === "schedule" ? "scheduled for " + new Date(when.value).toLocaleString() : v})?`)) return;
      try {
        await api("POST", `/api/projects/${encodeURIComponent(x.slug)}/upload`, { privacy: v === "schedule" ? "private" : v,
          publish_at: v === "schedule" ? new Date(when.value).toISOString() : null, made_for_kids: $(".pub-kids", box).checked });
        toast("Uploading…"); pubLoad();
      } catch (e) { toast("⚠️ " + e.message); }
    };
  });
  $$("[data-whycost]").forEach((b) => (b.onclick = () => pubCostDetail(b.dataset.whycost)));
  $$("[data-pubshort]").forEach((b) => (b.onclick = async () => {
    const [slug, n] = b.dataset.pubshort.split("|");
    if (!confirm("Upload this Short (private)?")) return;
    try { await api("POST", `/api/projects/${encodeURIComponent(slug)}/upload`, { privacy: "private", short: +n }); toast("Uploading the Short…"); pubLoad(); }
    catch (e) { toast("⚠️ " + e.message); }
  }));
}
