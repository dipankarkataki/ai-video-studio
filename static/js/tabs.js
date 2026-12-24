// The project tabs: Overview, Script, Scenes, Voice & audio, Takes, Continuity, Publish, Files, History.

const STEP_SCREEN = () => ({
  research: renderResearch, script: renderScript, voice: renderVoice, test_image: renderTestImage, images: renderImages,
  test_video: renderTestVideo, clips: renderClips, review: renderReview, done: renderFinished,
}[data.stage] || renderResearch);

function renderTab() {
  const t = { overview: tabOverview, script: tabScript, scenes: tabScenes, voice: tabVoice, takes: tabTakes, continuity: tabContinuity, publish: tabPublish,
    files: tabFiles, history: tabHistory }[TAB] || tabOverview;
  return t();
}

function bindTab() {
  bind();                 // the step screens' buttons (safe when they're not on the page)
  bindBumpers();
  bindDownloads();
  bindAdvisor();
  bindImpact();
  loadStructure();
  loadMicro();
  bindLines();
  loadSpeech();
  loadMusic();
  loadReadiness();
  bindSceneEditor();
  if (TAB === "scenes") bindBoard();
  if (TAB === "takes") { bindTakeButtons(); loadTakes(); }
  if (TAB === "continuity") loadContinuity();
  if (TAB === "publish") { bindPublish(); loadPackaging(); }
  if (TAB === "overview") loadStorage();
  bindEstimate();
  bindApproval();
  bindPaidStep();
  const pc = $("#detailChannel");
  if (pc) pc.onchange = async () => {
    try { await api("PATCH", `/api/projects/${current}/settings`, { channel_id: pc.value }); toast(longVideo() ? "Channel updated for the whole long video (every part)" : "Channel updated"); }
    catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
  const dm = $("#detailMode"), dd = $("#detailDisc");
  const saveSet = async (body, msg) => {
    try { await api("PATCH", `/api/projects/${current}/settings`, body); toast(msg); } catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
  const im = $("#detailImgMode");
  if (im) im.onchange = async () => {
    if (im.value === "now" && data.image_batch) return drawNow();   // a batch is waiting: ask before cancelling it
    saveSet({ image_mode: im.value }, im.value === "now" ? "Pictures will be drawn right away (normal price)" : "Pictures will use economy (half price, later)");
  };
  if (dm) dm.onchange = () => saveSet({ story_mode: dm.value }, "Story type saved - used by the next script draft and the disclaimer");
  if (dd) dd.onchange = () => saveSet({ disclaimer: dd.checked }, dd.checked ? "Disclaimer added - re-assemble to include it" : "Disclaimer removed - re-assemble to apply");
  const ps = $("#detailStill");
  if (ps) ps.onchange = async () => {
    try {
      await api("PATCH", `/api/projects/${current}/settings`, { still_seconds: +ps.value });
      toast(`One picture every ~${ps.value} s${longVideo() ? " in every part" : ""} - used for images not drawn yet`);
    } catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
  const del = $("#delProject");
  if (del) del.onclick = removeProject;
}

// ------------------------------------------------------------------ Overview

function tabOverview() {
  const d = data;
  const main = d.kind === "series" && (d.stage !== "done" || d.series.full_video === "skipped") ? renderParts() : STEP_SCREEN()();
  // full width when it needs you; otherwise in the side column (the main column can be very narrow)
  const needsAmount = d.spend_gate && (d.spend_gate.approved_usd === null || d.spend_gate.blocked);
  return `${paidStepCard() + (needsAmount ? approvalCard() : "")}<div class="two-col"><div>${advisorCard()}${planCard()}${["script", "voice"].includes(d.stage) ? impactCard() : ""}${main}</div>
    <div class="side-col">${needsAmount ? "" : approvalCard()}${pipelineCard()}${detailsCard()}${d.kind === "series" || d.part_of || d.stage === "done" ? "" : bumperCard()}${estimateCard()}${storageCard()}</div></div>`;
}

function renderFinished() {
  // a finished video: the player with its timeline, and where to go next
  const f = data.final || {};
  return `${playerWithTimeline(f)}
    <div class="card row" style="margin-top:16px"><div class="grow"><b>Ready to upload</b>
      <div class="meta">Title, description, tags, thumbnails and Instagram/Status images are on the Publish tab.</div></div>
      <a href="#p/${data.slug}/publish"><button class="primary">Open Publish →</button></a></div>
    <div class="card row"><div class="grow"><b>Releasing this story in episodes?</b>
      <div class="meta">The next episode continues from this one - same characters, voices and look, and the story picks up where this ended.</div></div>
      <a href="#new/next/${data.slug}"><button>▶ Make the next episode</button></a></div>
    ${narratorCard() + (data.narrator_circle ? `<div class="meta" style="margin:-8px 0 14px">After the narrator clips are made, re-open this video and re-make it to add the circle. The approved copy is kept.</div>` : "") + reopenCard()}
    ${data.cleanup ? `<div class="meta" style="margin-top:10px">Working files were cleaned up after approval: ${esc(data.cleanup.deleted.join(", ") || "nothing")}.</div>` : ""}`;
}

function reopenCard() {
  // approved videos keep every working file, so they can be edited again (files go only when the project is deleted)
  if (data.kind === "series") return `<div class="card row"><div class="grow"><b>Need to change something?</b>
      <div class="meta">Open the part you want to change (bar above) and re-open it. After you approve it again, merge the parts again.</div></div></div>`;
  if (data.cleaned) return `<div class="card row"><div class="grow"><b>Can't be re-opened</b>
      <div class="meta">This video was approved before working files were kept, so its images, clips and voice were deleted.</div></div></div>`;
  const action = { label: "Re-open for editing", method: "POST", url: `/api/projects/${data.slug}/reopen`,
    confirm: "Re-open this video for editing?\n\nIt goes back to the review step with all its files. Edit scenes, voice or images, re-assemble, then approve again - the YouTube details and thumbnails are made again."
      + (data.part_of ? "\n\nThis is a part of a long video: after approving it again, merge the parts again." : "") };
  return `<div class="card row"><div class="grow"><b>Need to change something?</b>
      <div class="meta">All working files are kept. Re-open to edit scenes, voice or images and re-assemble${data.part_of ? " (then merge the parts again)" : ""}.</div></div>
      <button data-action='${esc(JSON.stringify(action))}'>✏️ Re-open for editing</button></div>`;
}

function playerWithTimeline(f) {
  if (!f.video) return "";
  const scenes = data.script?.scenes || [];
  const total = (f.intro_seconds || 0) + scenes.reduce((a, s) => a + (s.scene_duration || 0), 0) + (f.outro_seconds || 0) || f.duration || 1;
  const seg = (cls, secs, label) => `<div class="${cls}" style="flex:${Math.max(secs, total * 0.012)}" title="${esc(label)} · ${fmtDur(secs)}">${secs / total > 0.06 ? esc(label) : ""}</div>`;
  return `<div class="player"><video controls preload="metadata" src="${file(f.video)}" ${f.thumbnail ? `poster="${file(f.thumbnail)}"` : ""}></video></div>
    <div class="timeline"><div class="row"><b>Timeline</b><span class="grow"></span><span class="meta">${scenes.length} scenes</span></div>
      <div class="tl-bar">${f.intro_seconds ? seg("intro", f.intro_seconds, "Intro") : ""}${scenes.map((s, i) => seg("", s.scene_duration || 0, `${i + 1}`)).join("")}
        ${f.outro_seconds ? seg("outro", f.outro_seconds, "Ending") : ""}</div>
      <div class="row meta"><span>0:00</span><span class="grow"></span><span>${fmtDur(f.duration || total)}</span></div></div>`;
}

function pipelineCard() {
  const d = data;
  if (d.kind === "series") {
    const s = seriesInfo(d);
    return `<div class="card"><h3>Parts</h3><ul class="pipe">${(s?.parts || []).map((p) => `<li class="${p.slug ? "" : "todo"}">
      <span class="st ${p.cls === "ok" ? "done" : p.cls === "run" ? "run" : p.slug ? "now" : ""}">${p.cls === "ok" ? "✓" : p.cls === "run" ? "●" : ""}</span>
      ${p.slug ? `<a href="#p/${p.slug}">Part ${p.k}</a>` : `Part ${p.k}`}<span class="v">${esc(p.label)}</span></li>`).join("")}
      <li class="${d.stage === "done" ? "" : "todo"}"><span class="st ${d.stage === "done" ? "done" : ""}">${d.stage === "done" ? "✓" : ""}</span>Complete video<span class="v">${d.series.full_video === "skipped" ? "not needed" : d.stage === "done" ? "merged" : "after all parts"}</span></li></ul></div>`;
  }
  const idx = STAGE_INDEX[d.stage] ?? 0;
  const running = busy();
  const shots = (d.script?.scenes || []).flatMap((s) => s.shots || []);
  const items = [
    ["research", "Research", (d.research || {}).skipped ? "skipped" : d.research?.sources ? `${d.research.sources.length} sources` : ""],
    ["script", "Script", d.script ? (idx > 1 ? "approved" : `draft v${d.script_version || 1}`) : ""],
    ["voice", "Voice", idx > 2 ? voiceName(d.settings.voice) : ""],
    ["test_image", "Look", d.style_ref ? "approved" : ""],
    ["images", "Images", shots.length ? `${shots.filter((x) => x.image_status === "done").length} / ${shots.length}` : ""],
    ...(SYS.stills_mode ? [] : [["clips", "AI clips", ""]]),
    ["review", "Assemble", d.final ? (d.final.stale ? "out of date" : "ready") : ""],
    ["done", "Publish kit", d.final?.youtube ? "ready" : ""],
  ];
  return `<div class="card"><h3>Pipeline</h3><ul class="pipe">${items.map(([k, label, v]) => {
    const i = STAGE_INDEX[k];
    const st = i < idx || d.stage === "done" ? "done" : i === idx ? (running ? "run" : "now") : "";
    return `<li class="${st ? "" : "todo"}"><span class="st ${st}">${st === "done" ? "✓" : st === "run" ? "●" : ""}</span>${label}<span class="v">${esc(v)}</span></li>`;
  }).join("")}</ul></div>`;
}

function detailsCard() {
  const d = data, s = d.settings;
  const g = genreInfo(s.genre);
  const style = ((SYS.language_styles || []).find((x) => x.id === s.language_style) || {}).label || s.language_style || "";
  return `<div class="card"><h3>Details</h3><dl class="kv">
    <dt>Channel${longVideo() ? ` <span class="meta" title="One channel for the whole long video">· all parts</span>` : ""}</dt><dd><select id="detailChannel" class="small" ${busy() || d.stage === "done" ? "disabled" : ""} style="padding:5px 8px">
      <option value="">- none -</option>${channelChoices(s.channel_id).map((c) => `<option value="${esc(c.id)}" ${c.id === s.channel_id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select></dd>
    ${SYS.stills_mode ? `<dt>Pictures${longVideo() ? ` <span class="meta">· all parts</span>` : ""}</dt><dd><select id="detailStill" class="small" ${busy() ? "disabled" : ""} style="padding:5px 8px"
        title="How long each picture stays on screen. Used for images not drawn yet; fewer pictures cost less.">
      ${[6, 8, 10, 12, 14, 16, 20].map((v) => `<option value="${v}" ${v === Math.round(s.still_seconds || SYS.still_seconds || 14) ? "selected" : ""}>one every ~${v} s</option>`).join("")}</select></dd>` : ""}
    ${d.part_of ? `<dt>Series</dt><dd><a href="#p/${d.part_of.id}">Part ${d.part_of.k} of ${d.part_of.n}</a></dd>` : ""}
    <dt>Story type</dt><dd><select id="detailMode" class="small" ${busy() || d.stage === "done" ? "disabled" : ""} style="padding:5px 8px">
      ${STORY_MODES.map(([k, l]) => `<option value="${k}" ${k === (s.story_mode || defaultStoryMode(s.genre)) ? "selected" : ""}>${esc(l.split(" - ")[0])}</option>`).join("")}</select></dd>
    <dt>Pictures</dt><dd><select id="detailImgMode" class="small" ${d.stage === "done" ? "disabled" : ""} style="padding:5px 8px">
      ${[["economy", "💰 Economy - half price, later"], ["now", "⚡ Now - normal price, right away"]].filter(([k]) => k !== "economy" || SYS.economy_batches).map(([k, l]) =>
        `<option value="${k}" ${k === (s.image_mode || SYS.prefs?.IMAGE_MODE_DEFAULT || "economy") ? "selected" : ""}>${l}</option>`).join("")}</select></dd>
    <dt>Disclaimer</dt><dd><label class="check" style="margin:0"><input type="checkbox" id="detailDisc" ${s.disclaimer ? "checked" : ""} ${busy() || d.stage === "done" ? "disabled" : ""}> after the intro</label></dd>
    <dt>Genre</dt><dd>${esc(g.label || "")}</dd>
    ${(SYS.art_styles || []).length ? `<dt>Picture style${longVideo() ? ` <span class="meta">· all parts</span>` : ""}</dt><dd>${esc(SYS.art_styles.find((x) => x.id === s.art_style)?.label || "Auto")}
      <button class="small ghost" id="detailArt" ${busy() || d.stage === "done" ? "disabled" : ""}>Change</button></dd>` : ""}
    <dt>Language</dt><dd>${esc(style)}</dd>
    <dt>Narrator</dt><dd>${esc(voiceName(s.voice))}</dd>
    <dt>Visuals</dt><dd>${SYS.stills_mode ? "Free stills · zoom/pan" : "AI video clips"}</dd>
    <dt>Subtitles</dt><dd>${SYS.can_burn_subtitles ? "Burned in + .srt" : ".srt only"}</dd>
    <dt>Folder</dt><dd><code style="font-size:12px">projects/${esc(d.slug)}/</code></dd></dl></div>`;
}

function storageCard() {
  return `<div class="card"><h3>Storage</h3><dl class="kv"><dt>Working files</dt><dd id="stWork">…</dd><dt>Earlier takes</dt><dd id="stTakes">…</dd><dt>Final + kit</dt><dd id="stFinal">…</dd></dl>
    <div class="meta" style="margin:10px 0">Approving the final video deletes nothing: working files are kept, so you can re-open and edit it.
    Redrawing, re-recording and rejecting keep the earlier files too (in takes), so videos use more disk over time; you can remove takes on the Takes tab.
    A video moved to the Trash can be restored for 30 days; after that the studio deletes it.</div>
    <button class="small danger" id="delProject">🗑 Move to trash</button></div>`;
}

async function loadStorage() {
  if (!$("#stWork")) return;
  try {
    const s = await api("GET", `/api/projects/${current}/storage`);
    $("#stWork").textContent = `${s.working_mb} MB`; $("#stFinal").textContent = `${s.final_mb} MB`;
    $("#stTakes").textContent = `${s.takes_mb} MB`;
  } catch { /* not important */ }
}

// ------------------------------------------------------------------ Script

function tabScript() {
  const d = data;
  if (d.stage === "research" || !d.script) return d.stage === "research" ? renderResearch() : waiting("The script is being written…");
  if (d.stage === "script") return renderScript();
  const r = d.research || {};
  return `<div class="card row"><div class="grow"><b>Approved script</b> <span class="meta">· draft v${d.script_version || 1} · ${d.script.scenes.length} scenes</span>
      <div class="meta">To change a scene now, use the Scenes tab - only that scene's voice${SYS.stills_mode ? " and images" : ""} are redone.</div></div>
      <button class="primary" data-readscript>📖 Read full script</button>
      <a href="#p/${d.slug}/scenes"><button>Edit scenes →</button></a></div>
    ${d.script.scenes.map((s, i) => `<div class="card"><div class="row" style="margin-bottom:8px"><b>Scene ${i + 1}</b><span class="meta">${s.scene_duration ? fmtDur(s.scene_duration) : ""}</span></div>
      ${beatsView(s)}</div>`).join("")}
    ${r.sources?.length ? `<details class="card"><summary><b>Research</b> <span class="meta">· ${r.facts.length} facts · ${r.sources.length} sources</span></summary>
      ${r.sources.map((x) => `<div class="fact"><b>${esc(x.id)}</b> <a href="${esc(safeUrl(x.url))}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="meta">${esc(x.publisher)}</span></div>`).join("")}</details>` : ""}`;
}

// ------------------------------------------------------------------ Scenes (storyboard + inspector)

let SCENE_SEL = null;

function tabScenes() {
  const d = data;
  const scenes = d.script?.scenes || [];
  if (!scenes.length) return waiting("Scenes appear once the script is written.");
  if (["research", "script"].includes(d.stage)) {
    return `<div class="banner">✎ <span class="grow">The script isn't approved yet - edit scenes in the Script tab. After approval you can edit, add and remove scenes here.</span>
      <a href="#p/${d.slug}/script"><button class="small">Open Script</button></a></div>${board(scenes)}`;
  }
  if (SCENE_SEL == null || !scenes.some((s) => s.id === SCENE_SEL)) SCENE_SEL = scenes[0].id;
  const idx = scenes.findIndex((s) => s.id === SCENE_SEL);
  const mode = SYS.stills_mode || ["images", "voice", "test_image"].includes(d.stage) ? "images" : "review";
  const tmp = document.createElement("div");
  tmp.innerHTML = shotGrid(mode);
  const editor = tmp.children[idx]?.outerHTML || "";
  const total = scenes.reduce((a, s) => a + (s.scene_duration || 0), 0);
  return `<div class="board-wrap"><div>
      <div class="row" style="margin-bottom:14px"><h2 style="margin:0">Storyboard</h2><span class="meta">${scenes.length} scenes${total ? " · " + fmtDur(total) + " narration" : ""}</span></div>
      ${board(scenes)}</div>
    <div class="inspector"><div class="row" style="margin-bottom:10px"><b style="font-size:16px">Scene ${idx + 1}</b><span class="grow"></span>
        <button class="small ghost" data-step="-1" ${idx === 0 ? "disabled" : ""}>‹</button><button class="small ghost" data-step="1" ${idx === scenes.length - 1 ? "disabled" : ""}>›</button></div>
      ${editor}
      ${d.stage === "review" || d.final?.stale ? `<button class="primary wide" id="assembleBtn2" ${busy() ? "disabled" : ""}>🧩 Re-make the video with these changes</button>` : ""}</div></div>`;
}

function board(scenes) {
  return `<div class="board">${scenes.map((s, i) => {
    const img = (s.shots || []).find((x) => x.image && x.image_status === "done");
    return `<div class="scard ${s.id === SCENE_SEL ? "on" : ""}" data-pick="${s.id}">
      <div class="img" style="${img ? `background-image:url('${file(img.image)}')` : ""}"><span class="n">${i + 1}</span>${s.scene_duration ? `<span class="d">${fmtDur(s.scene_duration)}</span>` : ""}</div>
      <div class="txt">${esc((s.narration_hi || "").slice(0, 160))}</div></div>`;
  }).join("")}</div>`;
}

function bindBoard() {
  $$("[data-pick]").forEach((c) => (c.onclick = () => { SCENE_SEL = +c.dataset.pick; render(); }));
  $$("[data-step]").forEach((b) => (b.onclick = () => {
    const sc = data.script.scenes, i = sc.findIndex((s) => s.id === SCENE_SEL) + +b.dataset.step;
    if (sc[i]) { SCENE_SEL = sc[i].id; render(); }
  }));
  const a = $("#assembleBtn2");
  if (a) a.onclick = () => remake(`/api/projects/${current}/assemble`, "Re-making the video (free, local)…");
  $$(".sc-box[data-edit]").forEach((x) => (x.hidden = false));   // the inspector shows the editor open
}

// ------------------------------------------------------------------ Voice & audio

function tabVoice() {
  const d = data;
  if (d.stage === "voice") return renderVoice();
  const scenes = d.script?.scenes || [];
  if (!scenes.some((s) => s.audio)) return `${castCard()}${waiting("The voice-over is recorded after you approve the script.")}`;
  return `${voiceSettings(true)}${castCard()}${speechCard()}
    <h2>Scenes</h2>${scenes.map((s, i) => `<div class="card row"><b style="width:70px">Scene ${i + 1}</b>
      ${s.audio ? `<audio controls preload="none" src="${file(s.audio)}?v=${s.audio_v || 0}" style="flex:1"></audio>` : `<span class="meta grow">not recorded</span>`}
      <span class="meta">${s.audio_duration ? s.audio_duration.toFixed(1) + "s" : ""}</span>
      ${isLocked(voiceFile(s.id)) ? `<span class="badge running">🔒 Locked</span>` : ""}
      ${d.stage !== "done" ? `<button class="small rerec" data-scene="${s.id}" ${busy() || isLocked(voiceFile(s.id)) ? "disabled" : ""}>🎙 Re-record</button>` : ""}
      <span class="scene-music" data-music="${s.id}"></span>
      ${d.stage !== "done" ? linesBlock(s) : ""}</div>`).join("")}`;
}

// ------------------------------------------------------------------ Publish

function tabPublish() {
  const d = data, f = d.final || {}, yt = f.youtube;
  if (!yt) {
    return `<div class="empty"><b>The upload kit is made when you approve the final video.</b><br><br>
      Then you get the title, description with chapters, tags, pinned comment, thumbnails and Instagram/WhatsApp Status images here.
      ${d.stage === "review" ? `<br><br><a href="#p/${d.slug}"><button class="primary">Review the final video →</button></a>` : ""}</div>`;
  }
  const checks = [
    [!!f.video, `Final video ${f.duration ? "· " + fmtDur(f.duration) : ""} · 1080p`],
    [!!f.srt, `Hindi subtitles (.srt) ${f.subtitles_burned ? "burned in and attached" : "- upload as captions"}`],
    [!!f.thumbnail, `Thumbnail ${data.settings.orientation === "vertical" ? "720×1280" : "1280×720"}`],
    [!f.stale, f.stale ? "The video is older than your latest edits - re-make it" : "Video matches your latest edits"],
    [!!d.settings.channel_id, d.settings.channel_id ? "Channel set - its hashtags and call to action are included" : "No channel set - channel hashtags and call to action missing"],
    [true, `Mark "Altered or synthetic content" = Yes when uploading`],
    ...(genreIds(d.settings.genre).includes("kids") ? [[true, `Mark "Made for kids" when uploading`]] : []),
  ];
  const L = f.launch || {};
  const launch = L.score == null ? "" : `<div class="card launch"><div class="row"><b>🚀 Launch check</b>
      <span class="pill ${L.score >= 7 ? "ok" : L.score >= 5 ? "wait" : "bad"}">thumbnail ${L.score}/10</span>
      ${L.redrawn_from != null ? `<span class="meta">redrawn automatically (was ${L.redrawn_from}/10)</span>` : ""}
      <span class="meta">${L.readable_small ? "✓ clear on a phone" : "⚠ hard to read on a phone"}</span></div>
    ${(L.issues || []).length ? `<div class="meta">${esc(L.issues.slice(0, 3).join(" · "))}</div>` : ""}
    ${L.best_title ? `<div style="margin-top:6px"><b>Best title with this thumbnail:</b> <span class="hi">${esc(L.best_title)}</span>
      ${L.best_title !== yt.title ? `<button class="small" id="useBestTitle">Use it</button>` : `<span class="pill ok">in use</span>`}</div>` : ""}
    ${(L.titles || []).length > 1 ? `<div class="meta" style="margin-top:4px">${L.titles.slice(0, 4).map((t) => `${t.score}/10 ${esc(t.title.slice(0, 50))}`).join(" · ")}</div>` : ""}</div>`;
  return `${launch}<div id="packBox"></div><div class="pub-grid"><div>
    <div class="card"><div class="row"><h3 style="margin:0">Metadata</h3><span class="grow"></span>
      <button class="small" id="copyAll">Copy all</button><button class="small primary" id="saveYt" ${busy() ? "disabled" : ""}>Save</button></div>
      <div class="field-h"><span>Title <button class="small ghost" id="ytTitleNew" title="Write 5 fresh title options (one small AI call)">↻ New titles</button></span><span id="cTitle">${[...(yt.title || "")].length} / 100</span></div>
      <input id="ytTitle" class="hi" maxlength="100" value="${esc(yt.title || "")}">${titleAsk("ytTitle")}<div id="ytTitleIdeas" class="title-ideas"></div>
      ${(yt.title_options || []).filter((t) => t !== yt.title).length ? `<div class="meta" style="margin-top:6px">Alternatives: ${yt.title_options.filter((t) => t !== yt.title)
        .map((t) => `<button class="tag hi" data-alt="${esc(t)}" style="cursor:pointer;font-size:13px">${esc(t)}</button>`).join("")}</div>` : ""}
      <div class="field-h"><span>Description</span><span id="cDesc">${[...(yt.full_description || "")].length} / 5000</span></div>
      <textarea id="ytDesc" class="hi" rows="10" maxlength="5000">${esc(yt.full_description || yt.description || "")}</textarea>
      <div class="meta">Chapters come from the scene timeline.</div>
      <div class="field-h"><span>Tags</span><span id="cTags"></span></div>
      <div class="tagbox" id="tagBox">${(yt.tags || []).map((t) => `<span class="tag">${esc(t)}<a data-untag>×</a></span>`).join("")}<input id="tagIn" placeholder="Add tag"></div>
      <div class="field-h"><span>Pinned comment</span></div>
      <textarea id="ytPin" class="hi" rows="2">${esc(yt.pinned_comment || "")}</textarea></div>
    <div class="card"><h3>Thumbnails</h3>
      ${f.thumbnail ? `<div class="thumbs">
        <figure class="on"><img src="${file(f.thumbnail_title || f.thumbnail)}"><figcaption>Used for YouTube <a href="${file(f.thumbnail_title || f.thumbnail)}" download style="float:right">⬇</a></figcaption></figure></div>
        ${f.thumbnail_title ? `<div class="row" style="margin-top:12px"><input id="thumbText" class="hi grow" value="${esc(f.thumbnail_title_text || "")}" />
          <button id="redoThumb" ${busy() ? "disabled" : ""}>Redraw title</button></div>` : ""}` : `<div class="meta">No thumbnail.</div>`}
      <div id="thumbChoices"></div>
      <div style="margin-top:14px">${socialThumbs(f)}</div></div>
      ${d.kind === "series" && !d.final ? "" : `<div id="uploadCard"></div>`}
      ${d.kind === "series" ? "" : shortsCard(f)}
    </div>
    <div class="side-col">
      ${f.thumbnail ? `<div class="card" style="padding:0;overflow:hidden"><img src="${file(f.thumbnail_title || f.thumbnail)}" style="width:100%;display:block">
        <div style="padding:12px 16px"><b class="hi" id="ytPrevTitle">${esc(yt.title)}</b><div class="meta">YouTube preview · ${f.duration ? fmtDur(f.duration) : ""}</div></div></div>` : ""}
      <div class="card"><h3>Before you publish</h3><ul class="checklist">${checks.map(([ok, t]) =>
        `<li><span class="i ${ok ? "ok" : "warn"}">${ok ? "✓" : "!"}</span>${esc(t)}</li>`).join("")}</ul>
        <div class="meta" style="margin-top:12px">Category: ${esc(yt.category || "")}</div></div>
      <a href="/api/projects/${encodeURIComponent(d.slug)}/download.zip?folder=publish"><button class="primary wide">⬇ Download upload kit (ZIP)</button></a>
      <div class="meta">Video, subtitles, thumbnails, social images and the YouTube text - everything to upload.</div>
    </div></div>`;
}

function shortsCard(f) {
  const s = f.shorts || [];
  return `<div class="card"><div class="row"><h3 style="margin:0">📱 Shorts</h3><span class="meta grow">Vertical 9:16 moments cut from this video - no new pictures or voice, almost free. Shorts bring new viewers to the channel.</span>
      <button class="small ${s.length ? "" : "primary"}" id="makeShorts" ${busy() ? "disabled" : ""}>${s.length ? "↻ Make again" : "✂️ Make Shorts"}</button></div>
    ${s.length ? `<div class="shorts">${s.map((x, i) => `<div class="short"><video controls preload="metadata" src="${file(x.file)}"></video>
      <b class="hi">${esc(x.title_hi)}</b><div class="meta">${x.seconds}s · scenes ${x.scenes.join(", ")}${x.captions ? " · captions" : ""}</div>
      <div class="meta">${esc(x.why)}</div><div class="row"><a href="${file(x.file)}" download><button class="small">⬇️ Download</button></a>
      ${(data.uploads || {})[`short-${i + 1}`]?.video_id ? `<a href="${esc(data.uploads[`short-${i + 1}`].url)}" target="_blank" rel="noopener" class="small">▶ on YouTube</a>`
        : data.stage === "done" ? `<button class="small" data-upshort="${i + 1}" ${busy() ? "disabled" : ""}>📤 Upload</button>` : ""}</div></div>`).join("")}</div>` : ""}</div>`;
}

async function loadUploadCard() {
  const box = $("#uploadCard");
  if (!box || data.stage !== "done") { if (box) box.innerHTML = ""; return; }
  let u;
  try { u = await api("GET", `/api/projects/${current}/upload`); } catch { return; }
  const done = (u.uploads || {}).video;
  const dest = u.destination;
  const accounts = u.accounts || [];
  const resumable = done?.session && !done.video_id;
  let body;
  if (done?.video_id) {
    body = `<div class="row"><span class="pill ok">✓ Uploaded</span><a href="${esc(done.url)}" target="_blank" rel="noopener">${esc(done.url)}</a></div>
      <div class="meta">${esc(done.channel_title)} · ${esc(done.privacy)}${done.publish_at ? ` · goes public ${new Date(done.publish_at).toLocaleString()}` : ""}
        ${done.thumbnail ? ` · thumbnail ${esc(done.thumbnail)}` : ""}</div>
      <div class="meta">Pinned comment and captions are on this page to copy (YouTube needs a wider permission to post them).</div>`;
  } else if (!accounts.length) {
    body = `<div class="meta">Connect your YouTube channel on the <a href="#grow">Grow page</a> first.</div>`;
  } else if (!dest) {
    body = `<div class="meta">Several YouTube channels are connected - choose which one this channel profile uploads to on the
      <a href="#channels">Channels page</a> (YouTube channel).${data.settings.channel_id ? "" : " This video has no channel profile yet: set one in Details."}</div>`;
  } else if (!dest.can_upload) {
    body = `<div class="meta">Reconnect <b>${esc(dest.title)}</b> on the <a href="#grow">Grow page</a> to allow uploading.</div>`;
  } else if (resumable) {
    const status = done.status || {};
    const how = [status.privacyStatus || "private", status.publishAt && `scheduled for ${new Date(status.publishAt).toLocaleString()}`,
      status.selfDeclaredMadeForKids && "made for kids"].filter(Boolean).join(" · ");
    body = `<div class="row"><span class="meta">To</span><b>📺 ${esc(dest.title)}</b></div>
      <div class="meta">Continue with the original settings: ${esc(how)}</div>
      <button class="primary" id="upGo" ${busy() ? "disabled" : ""}>📤 Continue the upload</button>`;
  } else {
    body = `<div class="row"><span class="meta">To</span><b>📺 ${esc(dest.title)}</b></div>
      <div class="row up-privacy">${[["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"], ["schedule", "Schedule"]]
        .map(([v, l]) => `<label class="check"><input type="radio" name="upPriv" value="${v}" ${v === (SYS.prefs?.DEFAULT_UPLOAD_PRIVACY || "private") ? "checked" : ""}> ${l}</label>`).join("")}
        <input type="datetime-local" id="upWhen" hidden></div>
      <label class="check"><input type="checkbox" id="upKids" ${u.kids ? "checked" : ""}> Made for kids</label>
      <div class="meta">Title, description with chapters, tags, category, Hindi language and the thumbnail go with it.
        "Altered or synthetic content" is declared automatically (AI voice and pictures).</div>
      <div class="meta" id="upAudit" ${(SYS.prefs?.DEFAULT_UPLOAD_PRIVACY || "private") === "private" ? "hidden" : ""}>⚠ Until your Google Cloud project passes YouTube's free API audit, YouTube keeps API uploads private -
        <a href="https://support.google.com/youtube/contact/yt_api_form" target="_blank" rel="noopener">request the audit</a>, or switch it to public in YouTube Studio once allowed.</div>
      <button class="primary" id="upGo" ${busy() ? "disabled" : ""} style="margin-top:8px">📤 Upload to YouTube</button>`;
  }
  box.innerHTML = `<div class="card upload"><h3 style="margin-top:0">📤 YouTube</h3>${body}</div>`;
  $$("[name=upPriv]").forEach((r) => (r.onchange = () => {
    const v = $("[name=upPriv]:checked").value;
    $("#upWhen").hidden = v !== "schedule";
    $("#upAudit").hidden = v === "private";
  }));
  const go = $("#upGo");
  if (go) go.onclick = () => {
    if (resumable) {
      if (!confirm(`Continue uploading "${data.final.youtube.title}" to ${dest.title} with the original settings?`)) return;
      return act(() => api("POST", `/api/projects/${current}/upload`, { resume: true }), "Uploading to YouTube…");
    }
    const v = $("[name=upPriv]:checked").value;
    const when = $("#upWhen").value;
    if (v === "schedule" && !when) return toast("Pick the date and time it goes public");
    const label = v === "schedule" ? `scheduled for ${new Date(when).toLocaleString()}` : v;
    if (!confirm(`Upload "${data.final.youtube.title}" to ${dest.title} (${label})?`)) return;
    act(() => api("POST", `/api/projects/${current}/upload`, { privacy: v === "schedule" ? "private" : v,
      publish_at: v === "schedule" ? new Date(when).toISOString() : null, made_for_kids: $("#upKids").checked }), "Uploading to YouTube…");
  };
}

function bindPublish() {
  loadUploadCard();
  $$("[data-upshort]").forEach((b) => (b.onclick = () => {
    if (!confirm("Upload this Short to YouTube (private - publish it from YouTube Studio)?")) return;
    act(() => api("POST", `/api/projects/${current}/upload`, { privacy: "private", short: +b.dataset.upshort }), "Uploading the Short…");
  }));
  const ms = $("#makeShorts");
  if (ms) ms.onclick = () => act(() => api("POST", `/api/projects/${current}/shorts`), "Cutting Shorts from the video…");
  const ub = $("#useBestTitle");
  if (ub) ub.onclick = () => { $("#ytTitle").value = data.final.launch.best_title; $("#ytTitle").dispatchEvent(new Event("input")); toast("Title set - click Save"); };
  if (!$("#ytTitle")) return;          // the YouTube kit isn't made yet: its fields and buttons don't exist, nothing more to bind
  const tags = () => $$("#tagBox .tag").map((t) => t.firstChild.textContent.trim());
  const count = () => {
    $("#cTitle").textContent = `${[...$("#ytTitle").value].length} / 100`;
    $("#cDesc").textContent = `${[...$("#ytDesc").value].length} / 5000`;
    // YouTube's own count: a tag with a space counts as if in quotes, and the commas count
    $("#cTags").textContent = `${tags().reduce((n, t) => n + [...t].length + (t.includes(" ") ? 2 : 0), Math.max(0, tags().length - 1))} / 500`;
    if ($("#ytPrevTitle")) $("#ytPrevTitle").textContent = $("#ytTitle").value;
  };
  ["#ytTitle", "#ytDesc"].forEach((s) => $(s).addEventListener("input", count));
  const bindTags = () => $$("[data-untag]").forEach((a) => (a.onclick = () => { a.parentElement.remove(); count(); }));
  bindTags();
  $("#tagIn").onkeydown = (e) => {
    if (e.key !== "Enter" && e.key !== ",") return;
    e.preventDefault();
    const v = e.target.value.trim().replace(/,$/, "");
    if (!v) return;
    e.target.insertAdjacentHTML("beforebegin", `<span class="tag">${esc(v)}<a data-untag>×</a></span>`);
    e.target.value = ""; bindTags(); count();
  };
  $$("[data-alt]").forEach((b) => (b.onclick = () => { $("#ytTitle").value = b.dataset.alt; count(); }));
  $("#ytTitleNew").onclick = () => newTitles("youtube", $("#ytTitleNew"), $("#ytTitleIdeas"), $("#ytTitle"), count);
  bindTitleAsk("ytTitle", "youtube", $("#ytTitleIdeas"), $("#ytTitle"), count);
  $("#saveYt").onclick = () => act(() => api("PATCH", `/api/projects/${current}/youtube`, {
    title: $("#ytTitle").value, description: $("#ytDesc").value, tags: tags(), pinned_comment: $("#ytPin").value,
  }), "Saved - publish/youtube-metadata files updated");
  $("#copyAll").onclick = () => {
    const text = `${$("#ytTitle").value}\n\n${$("#ytDesc").value}\n\nTags: ${tags().join(", ")}\n\nPinned comment: ${$("#ytPin").value}`;
    navigator.clipboard.writeText(text).then(() => toast("Copied"), () => toast("Couldn't copy"));
  };
  count();
}

// ------------------------------------------------------------------ Files / History

function tabFiles() {
  setTimeout(() => { const c = $("#dlCard"); if (c && !c.open) c.querySelector("summary")?.click(); }, 0);
  return downloadsCard();
}

function tabHistory() {
  const log = (data.log || []).slice().reverse();
  const day = (t) => new Date(t * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  return `<div class="card flush"><div class="card-head">History <span class="meta">· newest first${data.log?.length >= 300 ? " · older entries in log-archive.jsonl" : ""}</span></div>
    <table class="grid">${log.map((e) => `<tr><td class="meta" style="width:150px;white-space:nowrap">${day(e.at)}</td><td>${esc(e.event)}</td></tr>`).join("")}</table></div>`;
}
