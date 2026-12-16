// 📈 Grow: how the channel is doing, what to make next, what to fix, what BHIM has learned.
// Simple on purpose: three blocks first (Health, Make next, Fix), the details below.

let GROW = null;
let growTimer = null;

async function renderGrowPage() {
  setTop([["📈 Grow"]], `<span class="meta" id="growJob"></span>`);
  $("#main").innerHTML = waiting("Loading your channel…");
  await growLoad();
}

// A redraw would close the sign-in box and lose what was pasted: the background refresh waits while it is in use.
const ytEditing = () => !!($("#ytAdd:not([hidden])") || $("#ytClient")?.value);

async function growLoad(poll = false) {
  clearTimeout(growTimer);
  if (ROUTE[0] !== "grow") return;
  const later = () => { growTimer = setTimeout(() => growLoad(true), 3000); };
  if (poll && ytEditing()) return later();
  try { GROW = await api("GET", "/api/grow"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  if (poll && ytEditing()) return later();          // opened while the data was loading
  growRender();
  if (GROW.job.state === "running") later();
}

const fmtN = (n) => n == null ? "-" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(Math.round(n));
const cut = (t, n) => (t || "").length > n ? t.slice(0, n - 1).trimEnd() + "…" : (t || "");
const pct = (x) => x == null ? "-" : `${Math.round(x)}%`;

function spark(points, w = 120, h = 28) {
  if (!points || points.length < 2) return "";
  const max = Math.max(1, ...points);
  const d = points.map((p, i) => `${i ? "L" : "M"}${(i * w / (points.length - 1)).toFixed(1)},${(h - (p / max) * h).toFixed(1)}`).join("");
  return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><path d="${d}" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>`;
}

function growRender() {
  const g = GROW, yt = g.youtube, ins = g.insights || {};
  const active = (g.job.tasks || []).filter((t) => ["queued", "running"].includes(t.state));
  const job = active.length ? `<div class="banner agents">${active.map((t) => `<div class="row"><span>${t.state === "queued" ? "⏳" : "▶"}</span>
      <b>${esc(t.title)}</b><span class="meta grow">${esc(t.message)}</span></div>`).join("")}
      <div class="meta">Agents work side by side - you can start others meanwhile. <a href="#runs">Runs &amp; queue ›</a></div></div>`
    : g.job.state === "error" ? `<div class="banner bad">⚠️ <span class="grow">${esc(g.job.error)}</span></div>` : "";
  $("#growJob").textContent = yt.synced_at ? `synced ${new Date(yt.synced_at * 1000).toLocaleString()}` : "";
  $("#main").innerHTML = `<div class="ph"><div><h1>Grow</h1><div class="sub">BHIM studies what really happens on YouTube and makes every next video better.</div></div></div>
    ${job}
    ${g.profile?.needs_link ? `<div class="banner">🔗 <span class="grow"><b>${esc(g.profile.name)}</b> isn't linked to a YouTube channel yet -
      choose it on the <a href="#channels">Channels page</a> (YouTube channel), then Sync now.</span></div>` : ""}
    ${yt.connected ? growKpis(g) : growConnect(g)}
    ${growData(g)}
    <div class="grow-3">${growHealth2(ins)}${growNext2(ins)}${growFix2(ins)}</div>
    ${growDemand2()}
    ${yt.connected ? growVideos(g) : ""}
    ${growAttention()}
    ${growSmarter()}
    ${evidenceCard(g)}
    ${productionCard()}
    ${planningCards()}
    <div class="two-col"><div>${growPlaybook(g)}${yt.connected ? growMarket(g) : ""}</div><div class="side-col">${growReport(g)}${growTrends(ins)}</div></div>`;
  growBind();
  bindInsight();
  loadSmarter();
  loadProduction();
  loadPlanning();
  bindAutopsy();
  loadAttention();
}

function growConnect(g) {
  const yt = g.youtube;
  return `<div class="card connect">
    <h2 style="margin-top:0">Connect your YouTube channel</h2>
    <div class="meta">Read-only: BHIM can see your videos' views, watch time, retention and click-through - it can't change anything.
      Your sign-in stays on this computer and only talks to Google.</div>
    <ol class="steps-list">
      <li>Open <a href="https://console.cloud.google.com/apis/library" target="_blank" rel="noopener">Google Cloud → APIs</a> (the same project as your Gemini key) and <b>enable</b>:
        <i>YouTube Data API v3</i>, <i>YouTube Analytics API</i> and <i>YouTube Reporting API</i>.</li>
      <li>Signed in as the channel's Google login, open <a href="https://console.cloud.google.com/auth/overview/personal" target="_blank" rel="noopener">Personal mode</a>,
        create a <b>Desktop app</b> client and <b>download its JSON</b>. No domain or verification needed.</li>
      <li>Paste the JSON here:</li></ol>
    ${yt.client ? `<div class="row"><span class="pill ok">✓ OAuth client added</span><span class="grow"></span><button class="small ghost" id="ytClientRedo">Replace</button></div>` : ""}
    <div id="ytClientBox" ${yt.client ? "hidden" : ""}><textarea id="ytClient" rows="4" placeholder='{"installed":{"client_id":"….apps.googleusercontent.com","client_secret":"…"}}'></textarea>
      <button class="small" id="ytClientSave">Save client</button></div>
    <div class="row" style="margin-top:12px"><a href="/api/youtube/connect"><button class="primary" ${yt.client ? "" : "disabled"}>▶ Connect YouTube</button></a>
      <span class="meta grow">In Google's window pick the login that created the client.</span>
      <button class="small" id="growIdeas">✨ Ideas without YouTube</button></div></div>`;
}

const ytReconnect = (a) => `/api/youtube/connect?channel=${encodeURIComponent(a.id)}`;

function ytState(a) {
  if (a.needs_reconnect) return `<span class="pill bad">sign-in expired</span> <a href="${ytReconnect(a)}"><button class="small">Reconnect</button></a>`;
  return a.can_upload ? `<span class="pill ok">can upload</span>` : `<a href="${ytReconnect(a)}"><button class="small">Reconnect to upload</button></a>`;
}

// Add a channel: from another Google login (its own client) or from a login that is already connected.
function ytAddBox(accs) {
  return `<div id="ytAdd" hidden style="margin-top:10px">
    <b>Another Google login</b>
    <div class="meta">Signed in as that login: open <a href="https://console.cloud.google.com/auth/overview/personal" target="_blank" rel="noopener">Personal mode</a>,
      create a <b>Desktop app</b> client, enable the three YouTube APIs in its project
      (<a href="https://console.cloud.google.com/apis/library" target="_blank" rel="noopener">API library</a>: Data v3, Analytics, Reporting),
      then paste the downloaded JSON. Channels already connected stay connected.</div>
    <textarea id="ytAddClient" rows="3" placeholder='{"installed":{"client_id":"….apps.googleusercontent.com","client_secret":"…"}}'></textarea>
    <button class="small" id="ytAddSave">Save and sign in</button>
    ${accs.length ? `<div style="margin-top:8px"><b>Another channel of a connected login</b></div>
      <div class="row">${accs.map((a) => `<a href="${ytReconnect(a)}"><button class="small ghost">Same login as ${esc(a.title)}</button></a>`).join("")}</div>` : ""}
  </div>`;
}

function ytAddBind() {
  const open = $("#ytAddOpen"), save = $("#ytAddSave");
  if (open) open.onclick = () => { $("#ytAdd").hidden = !$("#ytAdd").hidden; };
  if (save) save.onclick = async () => {
    let raw;
    try { raw = JSON.parse($("#ytAddClient").value); } catch { return toast("Paste the whole downloaded JSON file"); }
    try { await api("POST", "/api/youtube/client", { raw }); location.href = "/api/youtube/connect"; } catch (e) { toast("⚠️ " + e.message); }
  };
}

function growKpis(g) {
  const ch = g.channel || {}, days = g.daily || [];
  const sum = (k) => days.reduce((a, d) => a + (+d[k] || 0), 0);
  const recent = (g.videos || []).filter((v) => !v.short && v.avg_pct != null).slice(0, 10);
  const avg = recent.length ? recent.reduce((a, v) => a + v.avg_pct, 0) / recent.length : null;
  const tile = (n, l, extra = "") => `<div class="kpi"><div class="n">${n}</div><div class="l">${l}</div>${extra}</div>`;
  return `<div class="card"><div class="row"><b>📺 ${esc(ch.title || "")}</b>
      <span class="meta">${g.profile?.name ? `profile: ${esc(g.profile.name)}` : "all channels - pick one in the switcher (top left) to see its own data"}</span>
      <span class="grow"></span><button class="small" id="growSync" ${growBusy("sync") ? "disabled" : ""}>↻ Sync now</button></div>
    <div class="yt-accounts">${(g.youtube.accounts || []).map((a) => `<span class="yt-acc"><img src="${esc(a.thumb || "")}" alt="">${esc(a.title)}
        ${a.id === g.profile?.youtube ? `<span class="pill">shown</span>` : ""}
        ${ytState(a)}
        <button class="small ghost" data-ytdisc="${esc(a.id)}" title="Disconnect">✕</button></span>`).join("")}
      <button class="small" id="ytAddOpen">＋ Add a channel</button></div>
    ${ytAddBox(g.youtube.accounts || [])}
    <div class="kpis">${tile(fmtN(ch.subscribers), "subscribers")}${tile(fmtN(sum("views")), "views · 28 days", spark(days.map((d) => +d.views)))}
      ${tile(fmtN(sum("estimatedMinutesWatched") / 60), "watch hours · 28 days")}${tile(`+${fmtN(sum("subscribersGained"))}`, "new subscribers · 28 days")}
      ${tile(pct(avg), "watched on average · last 10")}</div></div>`;
}

function growHealth(ins) {
  const h = ins.health;
  if (!h) return `<div class="card"><h3>🩺 Channel health</h3><div class="meta">No analysis yet. ${GROW.youtube.connected ? "Click Sync now." : "Connect YouTube, or get ideas without it."}</div></div>`;
  const cls = h.score >= 70 ? "ok" : h.score >= 45 ? "wait" : "bad";
  return `<div class="card"><h3>🩺 Channel health <span class="pill ${cls}">${h.score}/100</span> <span class="meta">${{ up: "↗ growing", down: "↘ slowing", flat: "→ steady", new: "new channel" }[h.trend] || ""}</span></h3>
    <div title="${esc(h.summary)}">${esc(cut(h.summary, 260))}</div>
    ${(ins.working || []).slice(0, 2).map((x) => `<div class="tip ok" title="${esc(x.evidence)}"><span class="tip-icon">✓</span><div class="grow">${esc(cut(x.insight, 140))}</div></div>`).join("")}
    ${(ins.not_working || []).slice(0, 2).map((x) => `<div class="tip warn" title="${esc(x.evidence)}"><span class="tip-icon">✕</span><div class="grow">${esc(cut(x.insight, 140))}</div></div>`).join("")}
    <div class="meta" style="margin-top:6px">Analysed ${ins.at ? new Date(ins.at * 1000).toLocaleDateString() : ""} · ${ins.videos_analyzed || 0} videos</div></div>`;
}

function scoreLine(o) {
  if (!o) return "";
  if (o.score == null) return `<div class="meta">No score: nothing to measure it by yet.</div>`;
  const parts = o.inputs.map((i) => `${i.label}: ${i.value == null ? "missing" : Math.round(i.value * 100)}`).join(" · ");
  const why = o.inputs.map((i) => `${i.label} - ${i.source}`).join("\n");
  return `<div class="meta" title="${esc(why)}"><b>Opportunity ${o.score}/100</b> (${esc(o.confidence)} confidence) · ${esc(parts)}</div>`;
}

function evidenceCard(g) {
  const e = g.evidence;
  if (!e || !e.genres.length) return "";
  const row = (name, x) => `<tr><td>${esc(name)}</td><td>${x.videos}</td><td>${x.views ? fmtN(x.views) : "-"}</td><td>${pct(x.avg_pct)}</td><td>${x.subs_per_1000 ?? "-"}</td><td>${x.usd == null ? "-" : money(x.usd)}</td><td class="meta">${x.confidence === "low" ? "low" : "fair"}</td></tr>`;
  const table = (head, rows) => `<div class="tscroll"><table class="grid"><tr><th>${head}</th><th>Videos</th><th>Views</th><th>Watched</th><th>Subs / 1k</th><th>Cost</th><th>Confidence</th></tr>${rows}</table></div>`;
  return `<div class="card"><h3>📊 By genre and length</h3>
    <div class="meta">Your own videos. Under ${e.enough} videos on YouTube a row is marked low confidence.</div>
    ${table("Genre", e.genres.map((x) => row(genreInfo(x.genre).label, x)).join(""))}
    ${table("Length", e.lengths.map((x) => row(x.length, x)).join(""))}
    ${e.videos.length ? `<details><summary class="meta">Subscribers per 1,000 views, each video</summary>${e.videos.map((v) => `<div class="row"><a class="grow" href="#p/${esc(v.slug)}">${esc(v.title || v.slug)}</a><span class="meta">${v.subs_per_1000 == null ? "not measured" : `${v.subs_per_1000} (${v.subs} of ${fmtN(v.views)} views)`}</span></div>`).join("")}</details>` : ""}</div>`;
}

function growNext(ins) {
  const stories = (GROW.stories || {}).ideas || [];
  const busyJob = GROW.job.state === "running";
  if (stories.length) {
    return `<div class="card"><h3>🎯 Make next <span class="meta">unique stories, researched</span></h3>
      ${stories.map((s) => `<a class="story-row" href="#story/${esc(s.id)}"><div class="grow"><b class="hi">${esc(s.title_hi)}</b>
          <div class="meta">${storyBadge(s.crowding?.level)} · ${esc(genreInfo(s.genre).label)}${s.region ? " · 📍 " + esc(s.region) : ""}</div>
          <div class="meta">${esc(cut(s.logline, 140))}</div>${scoreLine(s.opportunity)}</div><span class="story-go">Read the brief ›</span></a>`).join("")}
      <div class="row" style="margin-top:8px"><button class="small" id="growStories" ${busyJob ? "disabled" : ""}>🔎 Find more unique stories</button>
        <span class="meta">${GROW.stories.at ? "found " + new Date(GROW.stories.at * 1000).toLocaleDateString() : ""}</span></div></div>`;
  }
  const ideas = ins.next_videos || [];
  return `<div class="card"><h3>🎯 Make next</h3>
    <button class="small primary" id="growStories" ${busyJob ? "disabled" : ""} style="margin-bottom:8px">🔎 Find unique stories (web research)</button>
    ${ideas.length ? ideas.slice(0, 6).map((n, i) => `<div class="idea-row"><div class="grow"><b class="hi">${esc(n.title_hi)}</b>
        <div class="meta">${esc(genreInfo(n.genre).label)} · ${n.minutes} min · <span class="pill ${n.potential === "high" ? "ok" : n.potential === "medium" ? "" : "wait"}">${esc(n.potential)}</span></div>
        <div class="meta" title="${esc(n.why + (n.signal ? " - " + n.signal : ""))}">${esc(cut(n.why, 130))}</div></div>
        <button class="small primary" data-make="${i}">Make →</button></div>`).join("")
      : `<div class="meta">Ideas appear after the first analysis.</div>`}
    <button class="small" id="growRefresh" ${growBusy("analyze", "sync") ? "disabled" : ""} style="margin-top:8px">✨ New ideas</button></div>`;
}

function growFix(ins) {
  const fx = ins.fixes || [];
  return `<div class="card"><h3>🛠 Fix next</h3>
    ${fx.length ? fx.slice(0, 6).map((f) => `<div class="tip ${f.priority === "now" ? "warn" : "info"}"><span class="tip-icon">${f.priority === "now" ? "❗" : "💡"}</span>
      <div class="grow" title="${esc(f.detail)}"><b>${esc(f.title)}</b><div class="meta">${esc(cut(f.detail, 130))}</div></div></div>`).join("") : `<div class="meta">Nothing yet.</div>`}
    ${(ins.experiments || []).length ? `<div class="meta" style="margin-top:8px" title="${esc(ins.experiments.map((x) => x.idea + " → " + x.measure).join("\n"))}"><b>Try next:</b> ${esc(cut(ins.experiments[0].idea, 120))}</div>` : ""}</div>`;
}

function growData(g) {            // how fresh the YouTube data is, what is missing, links to confirm, reviews due
  const yt = g.youtube;
  if (!yt.connected) return "";
  const when = (t) => (t ? new Date(t * 1000).toLocaleString() : "never");
  const failed = yt.last_error && yt.last_error.at > (yt.synced_at || 0);
  const gaps = (yt.problems || []).map((p) => `<li><b>${esc(p.report)}</b>${p.videos > 1 ? ` (${p.videos} videos)` : ""}: ${esc(p.why)}</li>`)
    .concat((yt.not_collected || []).map((x) => `<li class="meta">Not collected: ${esc(x)}</li>`)).join("");
  const links = (g.suggestions || []).map((x, i) => `<div class="row"><span class="grow">${esc(x.title)} → <b>${esc(x.video_title)}</b>
      <span class="meta">${x.why === "upload" ? "uploaded by the studio" : "similar title"}</span></span>
      <button class="small primary" data-confirm="${i}">Confirm link</button><button class="small ghost" data-reject="${i}">Not this video</button></div>`).join("");
  return `<div class="card"><div class="meta">YouTube data last synced: ${esc(when(yt.synced_at))}</div>
    ${failed ? `<div class="banner bad">⚠️ <span class="grow">The last sync failed (${esc(when(yt.last_error.at))}): ${esc(yt.last_error.why)}</span></div>` : ""}
    ${gaps ? `<details><summary class="meta">What is missing from the data</summary><ul>${gaps}</ul></details>` : ""}
    ${links ? `<h4>Is this the same video?</h4>${links}` : ""}
    ${g.reviews?.due ? `<div class="row"><span class="grow meta">${g.reviews.due} published video(s) not yet compared with their prediction.</span>
      <button class="small" id="runReviews">Compare (about $${g.reviews.usd_at_most} at most)</button></div>` : ""}</div>`;
}

function growVideos(g) {
  const vids = (g.videos || []).slice(0, 40);
  const studio = (OVERVIEW.projects || []).filter((p) => p.stage === "done");
  if (!vids.length) return "";
  return `<div class="card flush"><div class="row" style="padding:14px 16px 0"><h3 style="margin:0">🎬 Your videos</h3><span class="meta grow">retention = % still watching; ★ = vs similar videos on YouTube</span></div>
    <div id="autopsyBox"></div>
    <table class="tbl"><thead><tr><th></th><th>Video</th><th>Views</th><th>Watched</th><th>At 30 s</th><th>CTR</th><th>Retention</th><th>Studio video</th></tr></thead><tbody>
    ${vids.map((v) => {
      const r = v.retention || {}, p = v.predicted;
      const worst = (r.worst_scenes || [])[0];
      return `<tr><td><img src="${esc(v.thumb || "")}" class="yt-thumb" alt=""></td>
        <td><a href="https://youtu.be/${esc(v.id)}" target="_blank" rel="noopener">${esc(v.title)}</a><div class="meta">${esc(v.published)}${v.short ? " · Short" : ""}
          ${worst ? ` · most left in <a href="#p/${esc(v.slug)}/scenes">scene ${worst.scene}</a> (−${worst.lost_pct}%)` : ""} · <button class="small ghost" data-autopsy="${esc(v.id)}">Autopsy</button>
          ${v.postmortem ? ` · <span title="${esc(v.postmortem.biggest_drop || "")}">${esc((v.postmortem.verdict || "").slice(0, 90))}</span>` : ""}</div></td>
        <td>${fmtN(v.views)}</td>
        <td>${pct(v.avg_pct)}${p?.avg_pct ? `<div class="meta">predicted ${p.avg_pct}%</div>` : ""}</td>
        <td>${pct(r.at_30s)}${r.vs_similar != null ? `<div class="meta">★ ${r.vs_similar >= 0.55 ? "above" : r.vs_similar >= 0.45 ? "average" : "below"}</div>` : ""}</td>
        <td>${v.ctr != null ? (v.ctr * 100).toFixed(1) + "%" : "-"}</td>
        <td class="spark-cell">${spark(v.curve)}</td>
        <td><select class="small" data-link="${esc(v.id)}"><option value="">-</option>${studio.map((s) => `<option value="${esc(s.slug)}" ${s.slug === v.slug ? "selected" : ""}>${esc(projectTitle(s)).slice(0, 40)}</option>`).join("")}</select></td></tr>`;
    }).join("")}</tbody></table></div>`;
}

function growPlaybook(g) {
  const use = g.lesson_use || {};
  const state = (x) => x.superseded_by ? `<span class="pill" title="A newer lesson says it better">replaced</span>`
    : x.active === false ? "" : use[x.id] === "used" ? `<span class="pill ok" title="Sent to the AI on every script, picture and title">in use</span>`
    : use[x.id] ? `<span class="pill wait" title="${esc(use[x.id])}">waiting</span>` : "";
  const row = (x, scope) => `<div class="lesson ${x.active === false || x.superseded_by ? "off" : ""}"><span class="tag">${esc(x.area)}</span>
    <div class="grow">${esc(x.lesson)} ${state(x)}${x.pinned || ["creator", "fix", "inspector"].includes(x.source) ? ` <span class="pill" title="Always used">📌 rule</span>` : ""}
      <div class="meta">${esc(x.source)} · confidence ${Math.round((x.confidence || 0) * 100)}%${x.evidence ? " · " + esc(x.evidence.slice(0, 120)) : ""}${use[x.id] && use[x.id] !== "used" ? " · waiting: " + esc(use[x.id]) : ""}</div></div>
    <button class="small ghost" data-ltoggle="${esc(x.id)}" data-scope="${scope}" data-on="${x.active === false ? 0 : 1}" title="Switch on/off">${x.active === false ? "Off" : "On"}</button>
    <button class="small ghost" data-ldel="${esc(x.id)}" data-scope="${scope}" title="Delete">✕</button></div>`;
  return `<div class="card"><h3>📘 Playbook - what BHIM has learned</h3>
    <div class="meta">Every script, picture, title and edit follows the lessons <b>in use</b>: your rules always, then the strongest per area.
      Repeated lessons are merged and older wordings replaced by each analysis. Switch off anything you disagree with, or add your own rule.</div>
    ${(g.playbook || []).map((x) => row(x, "channel")).join("") || `<div class="meta" style="margin:8px 0">No channel lessons yet - they come from your YouTube results.</div>`}
    ${(g.studio_rules || []).length ? `<div class="meta" style="margin-top:10px"><b>Studio-wide rules</b> (learned by the picture inspector and others)</div>${g.studio_rules.map((x) => row(x, "studio")).join("")}` : ""}
    <div class="row" style="margin-top:10px"><select id="lArea" class="small">${["hook", "pacing", "structure", "topic", "title", "thumbnail", "visuals", "voice", "length", "audience"].map((a) => `<option>${a}</option>`).join("")}</select>
      <input id="lText" class="grow" placeholder="Add a rule, e.g. 'Always end with a question for the comments'"><button class="small" id="lAdd">Add</button></div></div>`;
}

function growMarket(g) {
  const m = g.market || [];
  return `<div class="card"><h3>🔭 Market watch</h3>
    <div class="meta">Channels you compete with. Videos far above their channel's usual views show what audiences want right now.</div>
    <div class="row" style="margin:8px 0"><input id="compIn" class="grow" placeholder="@handle, @handle2 … (up to 10)" value="${esc((g.competitors || []).join(", "))}">
      <button class="small" id="compSave">Save</button></div>
    ${(g.tracking || []).map((t) => `<div class="row prod-row"><span class="grow">${esc(t.channel)}</span><span class="meta">${[["subs", "subscribers"], ["videos", "videos"]].map(([k, w]) => t[k] == null ? "" : `${fmtN(t[k])} ${w}${t.change[k] == null ? "" : ` (${t.change[k] >= 0 ? "+" : ""}${fmtN(t.change[k])} since ${esc(t.since)})`}`).filter(Boolean).join(" · ")} · ${t.uploads_28d} upload${t.uploads_28d === 1 ? "" : "s"} in 28 days</span></div>`).join("")}
    ${m.length ? m.map((x) => `<div class="idea-row" style="flex-wrap:wrap"><img src="${esc(x.thumb || "")}" class="yt-thumb" alt="">
      <div class="grow" style="min-width:160px"><a href="https://youtu.be/${esc(x.id)}" target="_blank" rel="noopener">${esc(x.title)}</a>
        <div class="meta">${esc(x.channel)} · ${fmtN(x.views)} views · <b>${x.outlier}×</b> their usual · ${esc(x.published)}</div></div></div>`).join("")
      : `<div class="meta">${(g.competitors || []).length ? "Shown after the next sync." : "Add a few channels to watch."}</div>`}</div>`;
}

function growReport(g) {
  const r = g.report || {};
  const kinds = Object.entries(r.auto_fix_kinds || {}).map(([k, n]) => `${k} ×${n}`).join(", ");
  return `<div class="card"><h3>🧠 How BHIM is doing</h3><dl class="kv">
    <dt>Finished videos</dt><dd>${r.finished_videos ?? 0}</dd>
    <dt>Pictures auto-fixed</dt><dd>${r.auto_fixed_pictures ?? 0}${kinds ? `<div class="meta">${esc(kinds)}</div>` : ""}</dd>
    <dt>Pictures you rejected</dt><dd>${r.pictures_rejected_by_you ?? 0}</dd>
    <dt>Script rewrites</dt><dd>${r.script_rewrites ?? 0}</dd>
    <dt>Prediction accuracy</dt><dd>${r.predictions_checked ? `${r.prediction_bias > 0 ? "+" : ""}${r.prediction_bias} points vs real on ${esc(r.prediction_shape || "")} videos (${r.predictions_checked} videos)` : "checked once videos are on YouTube"}</dd>
    <dt>AI spend this month</dt><dd>${r.spend?.usd != null ? money(r.spend.usd) : "-"}</dd></dl></div>`;
}

function growTrends(ins) {
  const t = ins.trends || [];
  if (!t.length) return "";
  return `<div class="card"><h3>🔥 Trending now</h3>${t.slice(0, 6).map((x) => `<div class="trend"><b>${esc(x.topic)}</b><div class="meta">${esc(x.why_now)}</div></div>`).join("")}</div>`;
}

function growBind() {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  const job = async (url) => { try { await api("POST", url); growLoad(); } catch (e) { toast("⚠️ " + e.message); } };
  on("#growSync", () => job("/api/grow/sync"));
  on("#growRefresh", () => job("/api/grow/analyze"));
  on("#growStories", () => job("/api/stories/discover"));
  on("#growIdeas", () => job("/api/grow/analyze"));
  $$("[data-ytdisc]").forEach((b) => (b.onclick = async () => {
    if (confirm("Disconnect this YouTube channel? The data already pulled stays.")) { await api("POST", "/api/youtube/disconnect", { channel_id: b.dataset.ytdisc }); growLoad(); }
  }));
  ytAddBind();
  on("#ytClientRedo", () => { $("#ytClientBox").hidden = false; });
  on("#ytClientSave", async () => {
    let raw;
    try { raw = JSON.parse($("#ytClient").value); } catch { return toast("Paste the whole downloaded JSON file"); }
    try { await api("POST", "/api/youtube/client", { raw }); toast("OAuth client saved"); growLoad(); } catch (e) { toast("⚠️ " + e.message); }
  });
  $$("[data-make]").forEach((b) => (b.onclick = () => {
    const n = GROW.insights.next_videos[+b.dataset.make];
    sessionStorage.setItem("prefill", JSON.stringify({ topic: n.topic_hi, genre: n.genre, minutes: n.minutes,
      notes: `Hook: ${n.hook}\nWorking title: ${n.title_hi}\nWhy: ${n.why}` }));
    location.hash = "#new";
  }));
  $$("[data-confirm]").forEach((b) => (b.onclick = async () => {
    const x = GROW.suggestions[+b.dataset.confirm];
    try { await api("POST", "/api/grow/link", { slug: x.slug, video_id: x.video_id }); toast("Linked - results now map to its scenes"); growLoad(); }
    catch (e) { toast("⚠️ " + e.message); }
  }));
  $$("[data-reject]").forEach((b) => (b.onclick = async () => {
    const x = GROW.suggestions[+b.dataset.reject];
    try { await api("POST", "/api/grow/link", { slug: x.slug, video_id: x.video_id, reject: true }); growLoad(); }
    catch (e) { toast("⚠️ " + e.message); }
  }));
  on("#runReviews", async () => {
    const r = GROW.reviews;
    if (!confirm(`Compare the prediction with the real result for ${r.due} video(s)? This uses AI: at most about $${r.usd_at_most}.`)) return;
    try { await api("POST", "/api/grow/reviews", { count: r.due }); toast("Reviewing…"); growLoad(); }
    catch (e) { toast("⚠️ " + e.message); }
  });
  $$("[data-link]").forEach((s) => (s.onchange = async () => {
    const prev = GROW.videos.find((v) => v.id === s.dataset.link)?.slug;
    try {
      if (prev && prev !== s.value) await api("POST", "/api/grow/link", { slug: prev, video_id: null });
      if (s.value) await api("POST", "/api/grow/link", { slug: s.value, video_id: s.dataset.link });
      toast("Linked - results now map to its scenes"); growLoad();
    } catch (e) { toast("⚠️ " + e.message); }
  }));
  $$("[data-ltoggle]").forEach((b) => (b.onclick = async () => {
    await api("PATCH", `/api/playbook/${b.dataset.ltoggle}`, { active: b.dataset.on !== "1", scope: b.dataset.scope }); growLoad();
  }));
  $$("[data-ldel]").forEach((b) => (b.onclick = async () => {
    if (confirm("Delete this lesson?")) { await api("DELETE", `/api/playbook/${b.dataset.ldel}?scope=${b.dataset.scope}`); growLoad(); }
  }));
  on("#compSave", async () => {
    try {
      const r = await api("POST", "/api/grow/competitors", { handles: $("#compIn").value.split(/[,\s]+/).filter(Boolean) });
      toast(`Watching ${r.handles.length} channel(s) - pulled at the next sync`); growLoad();
    } catch (e) { toast("⚠️ " + e.message); }
  });
  on("#lAdd", async () => {
    const t = $("#lText").value.trim();
    if (!t) return;
    try { await api("POST", "/api/playbook", { area: $("#lArea").value, lesson: t, scope: "channel" }); growLoad(); } catch (e) { toast("⚠️ " + e.message); }
  });
}
