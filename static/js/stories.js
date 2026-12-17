// 🔎 Unique story ideas: the full research brief for one idea, and approving it into a video.

const CROWD = { open: ["🟢", "Open - almost nobody has told it"], some: ["🟡", "A few videos exist"],
  crowded: ["🔴", "Crowded - many big videos"], unknown: ["⚪", "Not checked (connect YouTube)"] };
let storyTimer = null;

function storyBadge(level) {
  const [dot, text] = CROWD[level] || CROWD.unknown;
  return `<span class="crowd ${esc(level || "unknown")}" title="${esc(text)}">${dot} ${esc(text.split(" - ")[0])}</span>`;
}

async function renderStoryPage(id) {
  clearTimeout(storyTimer);
  setTop([["📈 Grow", "#grow"], ["Story idea"]]);
  $("#main").innerHTML = waiting("Loading the idea…");
  let d;
  try { d = await api("GET", `/api/stories/${encodeURIComponent(id)}`); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  if (d.state === "new") {
    try { await api("POST", `/api/stories/${encodeURIComponent(id)}/research`); } catch (e) { toast("⚠️ " + e.message); }
    d = { ...d, state: "researching", message: "Starting the research…" };
  }
  const idea = d.idea || {};
  const head = `<div class="ph"><div><h1>${esc(idea.title_hinglish || idea.title_hi || "")}</h1>
      <div class="sub">${esc(idea.logline || "")}</div>
      <div class="chips" style="margin-top:8px">${storyBadge(idea.crowding?.level)}<span class="tag">${esc(genreInfo(idea.genre).label)}</span>
        <span class="tag">${esc((idea.kind || "").replaceAll("_", " "))}</span>${idea.region ? `<span class="tag">📍 ${esc(idea.region)}</span>` : ""}</div></div></div>`;
  if (d.state === "researching") {
    $("#main").innerHTML = head + `<div class="card"><div class="row"><span class="dots"><span></span><span></span><span></span></span>
      <b>BHIM is researching this story</b></div><div class="meta" style="margin-top:6px">${esc(d.message || "")} - about a minute. You can leave this page; it keeps going.</div>
      <div class="meta" style="margin-top:8px"><b>Why it's unique:</b> ${esc(idea.why_unique || "")}</div></div>`;
    storyTimer = setTimeout(() => { if (ROUTE[0] === "story") renderStoryPage(id); }, 4000);
    return;
  }
  if (d.state === "error") {
    $("#main").innerHTML = head + `<div class="card"><div class="err">The research stopped: ${esc(d.message || "")}</div>
      <button class="primary" id="stRetry" style="margin-top:10px">↻ Research again</button></div>`;
    $("#stRetry").onclick = async () => { await api("POST", `/api/stories/${encodeURIComponent(id)}/research`).catch(() => {}); renderStoryPage(id); };
    return;
  }
  const st = d.story, v = d.video, im = d.impact;
  const factCls = { verified: "ok", reported: "", legend: "wait", disputed: "bad" };
  const total = v.minutes * (v.episodes || 1);
  $("#main").innerHTML = head + `
    <div class="two-col"><div>
      <div class="card"><h3>📖 The story</h3><div class="story-text">${esc(st.summary_en)}</div>
        ${st.summary_hi ? `<details style="margin-top:8px"><summary class="meta">In Hindi (as it will be told)</summary><div class="hi">${esc(st.summary_hi)}</div></details>` : ""}
        <div class="meta" style="margin-top:10px"><b>Setting:</b> ${esc(st.setting)}</div>
        ${st.characters.length ? `<div class="meta"><b>People:</b> ${st.characters.map((c) => `${esc(c.name)} (${esc(c.role)})`).join(" · ")}</div>` : ""}</div>
      <div class="card"><h3>🕰 Timeline</h3><ol class="tl">${st.timeline.map((t) => `<li>${esc(t)}</li>`).join("")}</ol></div>
      <div class="card"><h3>🔍 Facts & sources</h3>
        ${st.facts.map((f) => `<div class="fact"><span class="pill ${factCls[f.status] || ""}">${esc(f.status)}</span> ${esc(f.claim)}
          <div class="meta">${/^https?:/.test(f.source) ? `<a href="${esc(f.source)}" target="_blank" rel="noopener">${esc(f.source.slice(0, 80))}</a>` : esc(f.source)}</div></div>`).join("")}
        <div class="meta" style="margin-top:8px"><b>Legend vs fact:</b> ${esc(st.legend_vs_fact)}</div>
        ${(d.sources || []).length ? `<details style="margin-top:8px"><summary class="meta">${d.sources.length} sources read</summary>${d.sources.map((s) => `<div><a href="${esc(safeUrl(s.url))}" target="_blank" rel="noopener">${esc(s.title || s.url)}</a></div>`).join("")}</details>` : ""}</div>
      <div class="card"><h3>🎬 What will be made</h3><dl class="kv">
        <dt>Titles</dt><dd>${(v.titles_hinglish?.length ? v.titles_hinglish : v.titles_hi).map((t) => `<div>${esc(t)}</div>`).join("")}</dd>
        <dt>First line</dt><dd>${esc(v.hook_hinglish || v.hook_hi)}</dd>
        <dt>Length</dt><dd>${v.episodes > 1 ? `${v.episodes} episodes × ~${v.minutes} min` : `~${v.minutes} min`}</dd>
        <dt>Structure</dt><dd>${v.structure.map((s) => `<div>• ${esc(s)}</div>`).join("")}</dd>
        <dt>Key scenes</dt><dd>${v.key_scenes.map((s) => `<div>• ${esc(s)}</div>`).join("")}</dd>
        <dt>Look</dt><dd>${esc(v.look)}</dd><dt>Narration</dt><dd>${esc(v.narration)}</dd><dt>Thumbnail</dt><dd>${esc(v.thumbnail)}</dd></dl></div>
    </div><div class="side-col">
      <div class="card"><h3>📈 Expected impact</h3>
        <div><span class="pill ${im.potential === "high" ? "ok" : im.potential === "medium" ? "wait" : "bad"}">${esc(im.potential)} potential</span></div>
        <div class="meta" style="margin-top:6px">${esc(im.potential_why)}</div>
        <dl class="kv" style="margin-top:8px"><dt>Who</dt><dd>${esc(im.audience)}</dd><dt>Why they click</dt><dd>${esc(im.why_click)}</dd>
          <dt>Why they stay</dt><dd>${esc(im.why_stay)}</dd><dt>When</dt><dd>${esc(im.when_to_publish)}</dd></dl>
        ${im.risks.length ? `<div class="meta" style="margin-top:6px"><b>Risks:</b> ${im.risks.map(esc).join(" · ")}</div>` : ""}</div>
      <div class="card"><h3>📺 Similar videos on YouTube</h3>${storyBadge(idea.crowding?.level)}
        ${(d.similar || []).length ? d.similar.slice(0, 6).map((s) => `<a class="sim" href="https://youtu.be/${esc(s.id)}" target="_blank" rel="noopener">
          ${s.thumb ? `<img src="${esc(s.thumb)}" alt="">` : ""}<div><div>${esc(s.title)}</div><div class="meta">${esc(s.channel)} · ${fmtN(s.views)} views · ${esc(s.published)}</div></div></a>`).join("")
          : `<div class="meta" style="margin-top:6px">No similar videos found.</div>`}
        <div class="meta" style="margin-top:8px"><b>Our angle:</b> ${esc(d.our_angle)}</div></div>
      <div class="card"><h3>🛡 Content rules</h3>
        <div><span class="pill ${d.safety?.verdict === "refuse" ? "bad" : d.safety?.verdict === "adjust" ? "wait" : "ok"}">${esc(d.safety?.verdict === "refuse" ? "not allowed" : d.safety?.verdict === "adjust" ? "allowed with care" : d.safety ? "allowed" : "checked when the video starts")}</span>
          <span class="tag">${esc((STORY_MODES.find(([k]) => k === d.story_mode) || [, d.story_mode || ""])[1].split(" - ")[0])}</span></div>
        ${(d.safety?.issues || []).length ? `<div class="meta" style="margin-top:6px">${esc(d.safety.issues.join(" · "))}</div>` : ""}
        ${d.safety?.how_to_make_safe ? `<div class="meta" style="margin-top:4px"><b>How:</b> ${esc(d.safety.how_to_make_safe)}</div>` : ""}</div>
      <div class="card approve-card">${d.safety?.verdict === "refuse" ? `<div class="err">This story can't be made under the studio's content rules (Indian law and YouTube's guidelines).</div>` : d.made ? `<div>✅ Video started: <a href="#p/${esc(d.made)}">open it →</a></div>`
        : `<h3>Make this video?</h3><div class="row"><label style="margin:0">Total length</label>
          <input id="stMin" type="number" min="1" max="120" step="0.5" value="${total}" style="width:90px"> <span class="meta">min${total > (SYS.video_target_min || 15) ? " - split into ≤15-min episodes" : ""}</span></div>
          <div class="meta" style="margin:6px 0">It starts with this research and plan on <b>${esc((CHANNELS.find((c) => c.id === ACTIVE_CH) || {}).name || "no channel - pick one in the switcher")}</b>. Every step still waits for your approval.</div>
          <div class="row"><button class="primary" id="stGo">✅ Approve & start the video</button><button class="ghost" id="stDrop">Dismiss</button></div>`}</div>
    </div></div>`;
  const go = $("#stGo");
  if (go) go.onclick = async () => {
    go.disabled = true;
    try {
      const r = await api("POST", `/api/stories/${encodeURIComponent(id)}/approve`, { minutes: +$("#stMin").value });
      toast("Video started with the research"); await loadOverview(); openProject(r.slug);
    } catch (e) { toast("⚠️ " + e.message); go.disabled = false; }
  };
  const drop = $("#stDrop");
  if (drop) drop.onclick = async () => { await api("POST", `/api/stories/${encodeURIComponent(id)}/dismiss`); location.hash = "#grow"; };
}
