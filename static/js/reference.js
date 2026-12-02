// 🎬 Study a video: upload one, read its scrutiny and the plan for a similar, original video.

let refTimer = null;

const refList = (items) => (items || []).map((x) => `<div>• ${esc(x)}</div>`).join("") || `<div class="meta">None</div>`;
const refState = { done: ["ok", "studied"], studying: ["run", "studying"], error: ["bad", "not finished"] };

async function renderReferencePage(id) {
  clearTimeout(refTimer);
  if (id) return renderStudy(id);
  setTop([["Study a video"]]);
  let r;
  try { r = await api("GET", "/api/references"); } catch (e) { return toast("⚠️ " + e.message); }
  if (ROUTE[0] !== "reference" || ROUTE[1]) return;
  const note = $("#refNote")?.value || "";
  $("#main").innerHTML = `
    <div class="ph"><div><h1>Study a video</h1><div class="sub">Upload a video of any genre. The studio measures it, the AI scrutinises it,
      and you get a plan to make a similar, original one.</div></div></div>
    <div class="card"><label for="refNote">What do you want yours to be about? (optional)</label>
      <textarea id="refNote" rows="2" maxlength="600" placeholder="Example: the same style, but about a haunted fort in Rajasthan">${esc(note)}</textarea>
      <div class="row" style="margin-top:10px;flex-wrap:wrap"><label class="btnlike">⬆ Choose a video
        <input type="file" id="refFile" accept="video/*,.mkv" hidden></label>
        <span class="meta">Up to ${r.max_minutes} minutes and ${+(r.max_mb / 1024).toFixed(1)} GB. One AI call per video; the same file again is free.
        A small copy goes to Google for the study and is deleted there after.</span></div></div>
    <div class="card flush"><table class="grid"><tr><th>Video</th><th>Status</th><th>Length</th></tr>
      ${r.items.map((x) => `<tr class="click" data-ref="${esc(x.id)}"><td><b>${esc(x.title || x.name)}</b><div class="meta">${esc(x.name)}</div></td>
        <td><span class="pill ${refState[x.state]?.[0] || ""}">${esc(refState[x.state]?.[1] || x.state)}</span></td>
        <td class="meta">${Math.floor(x.seconds / 60)}:${String(Math.round(x.seconds % 60)).padStart(2, "0")}</td></tr>`).join("")
        || `<tr><td colspan="3" class="meta" style="text-align:center;padding:24px">No videos studied yet.</td></tr>`}</table></div>`;
  $$("[data-ref]").forEach((tr) => (tr.onclick = () => (location.hash = `#reference/${tr.dataset.ref}`)));
  $("#refFile").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const rec = await uploadVideo("/api/references", f, { note: $("#refNote").value });
      location.hash = `#reference/${rec.id}`;
    } catch (err) { toast("⚠️ " + err.message); e.target.value = ""; }
  };
}

async function renderStudy(id) {
  setTop([["Study a video", "#reference"], ["Study"]]);
  let d;
  try { d = await api("GET", `/api/references/${encodeURIComponent(id)}`); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  if (ROUTE[0] !== "reference" || ROUTE[1] !== id) return;
  const head = `<div class="ph"><div><h1>${esc(d.title || d.name)}</h1><div class="sub">${esc(d.name)}</div></div></div>`;
  const video = `<div class="card"><video controls preload="metadata" style="width:100%" src="/api/references/${encodeURIComponent(id)}/video"></video></div>`;
  if (d.state !== "done") {
    $("#main").innerHTML = head + (d.state === "studying"
      ? `<div class="card"><div class="row"><span class="dots"><span></span><span></span><span></span></span><b>Studying the video</b></div>
          <div class="meta" style="margin-top:6px">${esc(d.message || "")} You can leave this page; it keeps going. Stop it from Runs &amp; queue.</div></div>`
      : `<div class="card"><div class="err">${esc(d.message || "The study did not finish")}</div>
          <div class="row" style="margin-top:10px"><button class="primary" id="refAgain">↻ Study again</button><button class="ghost" id="refDel">Delete</button></div></div>`) + video;
    if (d.state === "studying") refTimer = setTimeout(() => { if (ROUTE[0] === "reference" && ROUTE[1] === id) renderStudy(id); }, 4000);
    else $("#refAgain").onclick = async () => { await api("POST", `/api/references/${encodeURIComponent(id)}/study`).catch((e) => toast("⚠️ " + e.message)); renderStudy(id); };
    return bindRefDelete(id);
  }
  const s = d.study, p = d.plan, n = d.numbers;
  const kv = (rows) => `<dl class="kv">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>`;
  $("#main").innerHTML = head + `
    <div class="two-col"><div>
      <div class="card"><h3>🔍 What it is</h3><div>${esc(s.summary)}</div>
        <div class="chips" style="margin-top:8px"><span class="tag">${esc(genreInfo(s.genre).label)}</span><span class="tag">${esc(s.format)}</span><span class="tag">${esc(s.language)}</span></div>
        ${kv([["Audience", s.audience], ["Hook", s.hook], ["Pacing", s.pacing], ["Visual style", s.visual_style], ["Camera and editing", s.camera_and_editing],
          ["Transitions and effects", s.transitions_and_effects], ["Narration", s.narration], ["Sound and music", s.sound_and_music], ["On-screen text", s.on_screen_text]])}
        <b>What keeps viewers watching</b>${refList(s.retention_devices)}</div>
      <div class="card"><h3>🕰 Moment by moment</h3>${s.timeline.map((t) => `<div class="fact"><span class="pill">${esc(t.at)}</span> ${esc(t.what)}
        <div class="meta">${esc(t.why_it_works)}</div></div>`).join("")}</div>
      <div class="card"><h3>🎬 Plan for a similar video</h3><div>${esc(p.recipe)}</div>
        <dl class="kv"><dt>Structure</dt><dd>${refList(p.structure)}</dd><dt>Look</dt><dd>${esc(p.look)}</dd><dt>Narration</dt><dd>${esc(p.narration)}</dd>
          <dt>Camera</dt><dd>${esc(p.camera)}</dd><dt>Sound</dt><dd>${esc(p.sound)}</dd><dt>Thumbnail</dt><dd>${esc(p.thumbnail)}</dd>
          <dt>Steps</dt><dd>${refList(p.steps)}</dd><dt>The studio can't do</dt><dd>${refList(p.studio_cannot)}</dd><dt>Do not copy</dt><dd>${refList(p.do_not_copy)}</dd></dl></div>
    </div><div class="side-col">
      <div class="card approve-card">${d.safety?.verdict === "refuse" ? `<div class="err">This can't be made under the studio's content rules: ${esc((d.safety.issues || []).join("; "))}</div>`
        : `<h3>Make one like it</h3>${p.ideas.map((x, i) => `<label class="fact" style="display:flex;gap:10px;align-items:flex-start;cursor:pointer"><input type="radio" name="refIdea" value="${i}" ${i ? "" : "checked"} style="width:auto;flex:none;margin-top:3px"><span>
            <b>${esc(x.title_hinglish)}</b><div class="meta">${esc(x.logline)}</div></span></label>`).join("")}
          <div class="row"><label style="margin:0">Length</label><input id="refMin" type="number" min="0.5" max="15" step="0.5" value="${Math.min(15, p.minutes || 3)}" style="width:90px"><span class="meta">min</span></div>
          <div class="row" style="margin-top:8px"><button class="primary" id="refGo">✅ Make this video</button></div>
          <div class="meta" style="margin-top:6px">Every step still waits for your approval.</div>
          ${d.made ? `<div style="margin-top:6px">Last started: <a href="#p/${esc(d.made)}">open it →</a></div>` : ""}`}</div>
      <div class="card"><h3>📊 Scrutiny</h3>${d.scores.map((x) => `<div class="fact"><span class="pill ${x.score >= 7 ? "ok" : x.score >= 5 ? "wait" : "bad"}">${esc(x.score)}/10</span> <b>${esc(x.area)}</b>
        <div class="meta">${esc(x.why)}</div></div>`).join("")}<b>Strengths</b>${refList(d.strengths)}<b>Weaknesses</b>${refList(d.weaknesses)}</div>
      <div class="card"><h3>📏 Measured</h3>${kv([["Length", `${n.seconds} s`], ["Picture", n.size], ["Cuts", n.cuts], ["Average shot", `${n.average_shot_seconds} s`],
        ["Cuts in first 30 s", n.cuts_in_first_30_seconds], ...(n.has_sound ? [["Loudness", `${n.loudness_lufs ?? "?"} LUFS`], ["Silence", `${n.silence_percent}%`]] : [["Sound", "none"]])])}</div>
      ${video}
      <button class="ghost" id="refDel">Delete this study</button>
    </div></div>`;
  const go = $("#refGo");
  if (go) go.onclick = async () => {
    go.disabled = true;
    try {
      const r = await api("POST", `/api/references/${encodeURIComponent(id)}/make`, { idea: +$("[name=refIdea]:checked").value, minutes: +$("#refMin").value });
      toast("Video started from the plan"); await loadOverview(); openProject(r.slug);
    } catch (e) { toast("⚠️ " + e.message); go.disabled = false; }
  };
  bindRefDelete(id);
}

function bindRefDelete(id) {
  const b = $("#refDel");
  if (b) b.onclick = async () => {
    if (!confirm("Delete this video and its study? A copy stays in workspace/references/.trash.")) return;
    try { await api("DELETE", `/api/references/${encodeURIComponent(id)}`); location.hash = "#reference"; } catch (e) { toast("⚠️ " + e.message); }
  };
}
