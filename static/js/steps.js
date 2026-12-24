// The step screens: research → script → voice → test image → images → test video → clips → review → done.
// ---------------- 1. research

function renderResearch() {
  const r = data.research;
  if (!r || r.skipped) return busy() ? (r?.skipped || data.research_skip ? waiting("Gemini is writing your script…")
      : waiting("Gemini is researching the topic on the web and checking sources…")
        + `<div class="empty"><button class="small" id="skipResearch">⏭ Stop research - write the script without it</button></div>`)
    : `<div class="empty">No research yet.<br><br><button class="small" id="skipResearch">Skip research (facts won't be web-verified)</button></div>`;
  const badge = (s) => `<span class="badge ${s === "verified_multiple_sources" ? "done" : s === "disputed" ? "failed" : "running"}">${esc(s.replaceAll("_", " "))}</span>`;
  const list = (title, arr) => arr?.length ? `<h3>${title}</h3><ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
  return `
    <div class="card ${r.sufficient ? "" : "warn"}">
      <b>${r.sufficient ? "✅ Enough reliable evidence for the script" : "⚠️ Gemini says the evidence is NOT sufficient"}</b>
      <div style="margin-top:6px">${esc(r.note_to_user)}</div>
      <div class="meta">${r.facts.length} facts · ${r.sources.length} sources · ${r.search_result_count} search results · saved to research/sources.md and research/research-notes.md</div>
    </div>
    <div class="card"><h3 style="margin-top:0">Fact brief</h3><div class="md">${esc(r.summary_md)}</div></div>
    <div class="card"><h3 style="margin-top:0">Facts</h3>
      ${r.facts.map((f) => `<div class="fact"><b>${esc(f.id)}</b> ${badge(f.status)} ${f.reliability ? `<span class="tag" title="What kind of claim this is">${esc(f.reliability)}</span> ` : ""}${esc(f.claim)} <span class="meta">(${esc(f.source_ids.join(", "))})</span></div>`).join("")}
      ${list("Caveats", r.caveats)}${list("Conflicting evidence", r.conflicts)}${list("Could not be verified (will not be stated as fact)", r.unverified)}
    </div>
    <div class="card"><h3 style="margin-top:0">Sources</h3>
      ${r.sources.map((s) => `<div class="fact"><b>${esc(s.id)}</b> <a href="${esc(safeUrl(s.url))}" target="_blank" rel="noopener">${esc(s.title)}</a>
        <span class="meta">${esc(s.publisher)}${s.date ? " · " + esc(s.date) : ""}</span>
        ${s.seen_in_search ? "" : `<span class="badge failed" title="This URL was not in the actual search results">verify manually</span>`}
        <div class="meta">Supports: ${esc(s.supports)}</div></div>`).join("")}
    </div>
    <h2>Need more or different research?</h2>
    <div class="card"><textarea id="feedback" placeholder="e.g. Find official ISRO sources on Chandrayaan-3's landing date. Check the number of planets claim."></textarea>
      <button id="reviseResearch" style="margin-top:8px" ${busy() ? "disabled" : ""}>🔎 Research again with this</button></div>
    ${footer(`<span class="grow meta">Approving lets Gemini write the Hindi script using only these facts.</span>
      <button id="skipResearch" ${busy() ? "disabled" : ""}>⏭ Skip research</button>
      <button class="primary" id="approveResearch" ${busy() ? "disabled" : ""}>✅ Approve research → write script</button>`)}`;
}

// ---------------- 2. script editor

function renderScript() {
  const sc = data.script;
  if (!sc) return busy() ? waiting("Gemini is writing your Hindi script from the verified research…") : `<div class="empty">No script yet.</div>`;
  const words = sc.scenes.reduce((n, s) => n + s.narration_hi.split(/\s+/).filter(Boolean).length, 0);
  const est = sc.scenes.reduce((n, s) => n + (s.est_seconds || 0), 0);
  const facts = Object.fromEntries((data.research?.facts || []).map((f) => [f.id, f]));
  const chars = (sc.characters || []).map((c, i) => `
    <div class="card" data-char="${i}">
      <div class="row"><input class="c-name" value="${esc(c.name)}" style="max-width:200px" /><code class="meta">${esc(c.id)}</code>
        <select class="c-gender">${["male", "female"].map((g) => `<option ${c.gender === g ? "selected" : ""}>${g}</option>`).join("")}</select>
        <select class="c-age">${["child", "young", "adult", "old"].map((g) => `<option ${c.age === g ? "selected" : ""}>${g}</option>`).join("")}</select>
        <input class="c-pers grow" value="${esc(c.personality || "")}" placeholder="voice & personality, e.g. booming, arrogant" /></div>
      <textarea class="c-desc" placeholder="English visual description">${esc(c.description_en)}</textarea>
      <div class="meta">Their voice is cast by the AI from gender, age and personality when the voice-over is recorded - you can change it in the Voice step.</div>
    </div>`).join("");
  const scenes = sc.scenes.map((s, i) => `
    <div class="card scene-edit" data-i="${i}">
      <div class="scene-head"><span class="scene-num">Scene ${i + 1}</span>
        <span class="meta">${s.narration_hi.split(/\s+/).filter(Boolean).length} words · ~${Math.round(s.est_seconds || 0)}s · characters: ${esc((s.characters || []).join(", ") || "-")}</span>
        <button class="small danger s-del">Remove</button></div>
      <label>Narration, dialogue & sound effects <span class="meta">(in order - the narrator hands over to characters and takes back)</span></label>
      ${beatsEditor(s)}
      <label>Visual (English, for the image/video AI)</label>
      <textarea class="s-vis">${esc(s.visual_en)}</textarea>
      ${(s.fact_ids || []).length ? `<div class="meta" style="margin-top:6px">Facts: ${s.fact_ids.map((f) => `<span title="${esc(facts[f]?.claim || "")}"><b>${esc(f)}</b></span>`).join(", ")}</div>` : ""}
    </div>`).join("");
  return `
    <div class="card">
      <div class="meta">Draft v${data.script_version || 1} · ${sc.scenes.length} scenes · ${words} words · estimated runtime <b>${(est / 60).toFixed(1)} min</b> (target ${data.settings.duration_min} min)
        ${data.research?.skipped ? ` · <span class="badge failed">research skipped - facts not web-verified</span>` : ""}</div>
      <button class="small" data-readscript style="margin:8px 0">📖 Read full script</button>
      ${data.settings.own_script ? `<div class="card ${(sc.source_check?.words_kept ?? 1) < 0.97 ? "warn" : ""}" style="margin:8px 0">📝 <b>Your own script</b> -
        ${sc.source_check ? `${(sc.source_check.words_kept * 100).toFixed(1)}% of your words kept as written` : "used as written"}.
        The AI added scenes, who speaks each line, delivery, sound effects and visuals. Revising keeps your words. Your original: <code>script/source-script.md</code></div>` : ""}
      ${structureCard()}
      <div data-micro="story"></div>
      ${intakeCard(data.script_intake)}
      <div class="row" style="align-items:flex-end"><label class="grow">Hindi title</label>
        <button class="small ghost" id="sTitleNew" title="Write 5 fresh title options (one small AI call)">↻ New titles</button></div>
      <input id="sTitle" class="hi" value="${esc(sc.title_hi)}" />${titleAsk("sTitle")}<div id="sTitleIdeas" class="title-ideas"></div>
      <label>Visual style (applies to every image)</label><textarea id="sStyle">${esc(sc.style_bible)}</textarea>
    </div>
    ${chars ? `<h2>Characters</h2>${chars}` : ""}
    <h2>Scenes</h2>
    ${scenes}
    <button id="addScene">+ Add scene</button>
    <h2>Not happy? Ask Gemini to revise</h2>
    <div class="card"><textarea id="feedback" placeholder="e.g. Make the opening more dramatic, shorter sentences."></textarea>
      <button id="reviseBtn" style="margin-top:8px" ${busy() ? "disabled" : ""}>${data.settings.own_script ? "🔁 Re-adapt (your words stay the same)" : "🔁 Revise script (this draft is set aside)"}</button></div>
    ${footer(`<button id="saveScript">💾 Save edits</button>
      <button data-readscript>📖 Read full script</button>
      <span class="grow meta">Approving records the ${esc(videoLang(data.settings) === "en" ? "English" : "Hindi")} voice-over only (cheap). Nothing else is generated until you approve the voice.</span>
      <button class="primary" id="approveScript" ${busy() ? "disabled" : ""}>✅ Approve script</button>`)}`;
}

// your own words for what the title should be like
const titleAsk = (id) => `<div class="row" style="margin-top:6px"><input id="${id}Wish" class="grow hi" maxlength="500" placeholder="What should the title be like? e.g. about the statue, mysterious, 4-5 words, no names"><button class="small" id="${id}Ask">Ask BHIM</button></div>`;
function bindTitleAsk(id, target, box, input, onPick) {
  const run = () => {
    const wish = $(`#${id}Wish`).value.trim();
    if (!wish) return toast("Write what you want in the title first");
    newTitles(target, $(`#${id}Ask`), box, input, onPick, wish);
  };
  $(`#${id}Ask`).onclick = run;
  $(`#${id}Wish`).onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); run(); } };
}

// fresh title options on request (one small AI call); picking one only fills the field - Save keeps it
async function newTitles(target, btn, box, input, onPick, wish = "") {
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "↻ Writing…";
  try {
    const r = await api("POST", `/api/projects/${current}/titles`, { target, wish });
    box.innerHTML = r.titles.map((t, i) => `<button class="tag hi" data-newtitle="${i}" title="${esc(t.why)}">${esc(t.title_hi)}
      <small class="meta">${esc(t.title_hinglish)}</small></button>`).join("");
    $$("[data-newtitle]", box).forEach((b) => (b.onclick = () => {
      input.value = r.titles[+b.dataset.newtitle].title_hi;
      input.dispatchEvent(new Event("input"));
      if (onPick) onPick();
      toast("Title set - save to keep it");
    }));
  } catch (e) { toast("⚠️ " + e.message); }
  btn.disabled = false; btn.textContent = label;
}

function collectScript() {
  const sc = data.script;
  return {
    title_hi: $("#sTitle").value,
    style_bible: $("#sStyle").value,
    characters: $$("[data-char]").map((el) => ({
      ...sc.characters[+el.dataset.char],
      name: $(".c-name", el).value,
      description_en: $(".c-desc", el).value,
      gender: $(".c-gender", el).value, age: $(".c-age", el).value, personality: $(".c-pers", el).value,
    })),
    scenes: $$(".scene-edit").map((el) => {
      const beats = collectBeats($(".beats", el));
      return {
        ...(sc.scenes[+el.dataset.i] || { characters: [], fact_ids: [] }),
        beats, space: $(".b-space", el)?.value || "none",
        narration_hi: beats.filter((b) => b.kind === "line").map((b) => b.text_hi).join(" "),
        visual_en: $(".s-vis", el).value,
      };
    }),
  };
}

async function saveScript(silent) {
  data = await api("PUT", `/api/projects/${current}/script`, collectScript());
  if (!silent) toast("Saved");
}

// ---------------- 3. voice

function voiceSettings(open) {
  const d = data;
  const voices = voiceOptions(d.settings.voice, d.settings.genre, videoLang(d.settings));
  const pron = Object.entries(d.settings.pronunciations || {});
  const recVoices = [...new Set((d.script?.scenes || []).filter((x) => x.audio).map((x) => voiceName(x.voice || d.settings.voice)))];
  const recordedWith = recVoices.join(", ");
  const canRedo = ["voice", "test_image", "images", "test_video", "clips", "review"].includes(d.stage) && recVoices.length;
  return `
    <details class="card" id="voiceCard" ${open ? "open" : ""}>
      <summary><b>🎙️ Voice, pronunciation & output settings</b> <span class="meta">${recordedWith ? `- recorded with ${esc(recordedWith)}` : ""}</span></summary>
      <div class="row"><div><label>Voice</label><div class="row" style="gap:6px"><select id="voiceSel">${voices}</select>
          <button class="small" id="hearSample" title="Hear a short sample in this voice">▶ Sample</button>
          ${d.script?.scenes?.length ? `<button class="small" id="hearScript" title="Hear the start of your first scene in this voice">▶ My script</button>` : ""}</div>
          <audio id="voicePrev" controls style="display:none;margin-top:6px"></audio>
          ${recordedWith ? `<div class="meta" id="recWith" data-rec="${esc(recordedWith)}">Current recordings: <b>${esc(recordedWith)}</b></div>` : ""}</div>
        <div class="grow"><label>Background sounds (ambience) ${d.settings.ambience_volume === 0 ? "- off" : ""}</label><input id="ambVol" type="range" min="0" max="0.8" step="0.02" value="${d.settings.ambience_volume ?? 0.2}" /></div>
        <div class="grow"><label>Sound effects ${d.settings.sfx_volume === 0 ? "- off" : ""}</label><input id="sfxVol" type="range" min="0" max="1.5" step="0.05" value="${d.settings.sfx_volume ?? 1}" /></div>
        <div class="grow"><label>Your music file volume</label><input id="musicVol" type="range" min="0" max="0.5" step="0.02" value="${d.settings.music_volume ?? 0.18}" /></div>
        <div><label>Burn subtitles</label><select id="burnSel" ${SYS.can_burn_subtitles ? "" : "disabled title='Your ffmpeg has no libass - .srt is exported instead'"}>
          <option value="true" ${d.settings.burn_subtitles !== false ? "selected" : ""}>Yes</option><option value="false" ${d.settings.burn_subtitles === false ? "selected" : ""}>No</option></select></div></div>
      ${castCard()}
      <label class="inline" style="margin-top:10px"><input type="checkbox" id="titleCard" ${d.settings.title_card !== false ? "checked" : ""}>
        🎬 Show the video's title after the intro <span class="meta">- cinematic, in a ${esc(genreInfo(d.settings.genre).label)} font; it fades away as the story continues</span></label>
      <div class="row" style="gap:6px"><input id="titleText" class="hi grow" placeholder="${esc(d.script?.title_hi || "Title")}" value="${esc(d.settings.title_card_text || "")}" maxlength="120" title="Leave empty to use the script's title" />
        <button type="button" class="small" id="titlePrev">▶ Preview title</button></div>
      <video id="titleVid" controls style="display:none;margin-top:6px;max-width:100%;border-radius:8px"></video>
      <label>Pronunciation fixes (written → spoken)</label>
      <div id="pronRows">${pron.map(([a, b]) => pronRow(a, b)).join("")}${pronRow("", "")}</div>
      <div class="row"><button class="small" id="saveSettings">💾 Save settings</button>
        ${canRedo ? `<button class="small primary" id="redoVoiceAll" ${busy() ? "disabled" : ""}>🎙️ Re-record whole voice-over</button>` : ""}
        ${d.script?.scenes?.[0]?.shots ? `<button class="small" id="repickSounds" ${busy() ? "disabled" : ""}>🔊 Re-pick background sounds</button>` : ""}
        <span class="meta">Music: put a file in <code>assets/music/</code> (all videos) or the project folder (this video).</span></div>
    </details>`;
}

function renderVoice() {
  const sc = data.script;
  const total = sc.scenes.reduce((n, s) => n + (s.scene_duration || 0), 0);
  const ready = sc.scenes.every((s) => s.audio);
  return `
    ${voiceSettings(true)}
    <div class="meta">Narration length: <b>${(total / 60).toFixed(1)} min</b> (target ${data.settings.duration_min} min). The measured length of each scene sets how many video clips it needs.</div>
    ${speechCard()}
    ${sc.scenes.map((s, i) => `
      <div class="card">
        <div class="scene-head"><span class="scene-num">Scene ${i + 1}</span>
          <span class="meta">${s.audio_duration ? `${s.audio_duration.toFixed(1)}s · 🎙️ ${esc(voiceName(s.voice || data.settings.voice))}` : "recording…"}</span>
          <button class="small rerec" data-scene="${s.id}" ${busy() || isLocked(voiceFile(s.id)) ? "disabled" : ""}>${isLocked(voiceFile(s.id)) ? "🔒 Locked" : "🎙️ Re-record"}</button>${sceneButtons(s)}</div>
        ${sceneEditor(s)}
        ${beatsView(s)}
        ${s.audio ? `<audio controls preload="none" src="${file(s.audio)}?v=${s.audio_v || 0}"></audio>` : ""}
        ${linesBlock(s)}
      </div>`).join("")}
    ${footer(`<button id="backScript">← Back to script</button>
      <span class="grow meta">Approving plans the shots and draws <b>one test image</b> only.</span>
      <button class="primary" id="approveVoice" ${!ready || busy() ? "disabled" : ""}>✅ Approve voice → draw test image</button>`)}`;
}

function pronRow(a, b) {
  return `<div class="pron-row"><input class="p-a" value="${esc(a)}" placeholder="e.g. AI" /><input class="p-b hi" value="${esc(b)}" placeholder="e.g. ए आई" /></div>`;
}

// ---------------- 4. test image

const backToScript = () => `<button id="backScript" ${busy() ? `disabled title="Press Stop first"` : ""}>← Back to script</button>`;

function charCards() {
  const cards = (data.script.characters || []).filter((c) => c.ref_image).map((c) => `
    <div class="char"><img src="${file(c.ref_image)}" /><b>${esc(c.name)}</b></div>`).join("");
  return cards ? `<h2>Character sheets</h2><div class="chars">${cards}</div>` : "";
}

function shotInfo(sh) {
  const scene = data.script.scenes.find((s) => s.id === sh.scene);
  return `<div class="meta">Scene ${sh.scene}, part ${sh.part} · ${sh.duration}s clip</div>
    <div class="hi small-hi">${esc(sh.narration_part || scene?.narration_hi || "")}</div>`;
}

function rejectBox(kind, sh, extra = "") {
  const key = kind === "image" ? "image_prompt_en" : "motion_prompt_en";
  return `
    <label>${kind === "image" ? "Image prompt" : "Motion prompt"} (edit if you like)</label>
    <textarea id="tPrompt">${esc(sh[key])}</textarea>
    <label>What's wrong? Gemini rewrites the prompt from this</label>
    <textarea id="tFeedback" placeholder="${kind === "image" ? "e.g. The owl looks too cartoonish; make it realistic. The sky should be night, not day." : "e.g. Too much camera shake; the owl should fly left to right, slowly."}"></textarea>
    <div class="row" style="margin-top:8px"><button id="rejectTest" ${busy() ? "disabled" : ""}>✖ Reject & regenerate${extra}</button>
      <span class="meta">The rejected ${kind} is kept, out of use.</span></div>`;
}

function renderTestImage() {
  const t = data.test?.image;
  const shots = data.script.scenes.flatMap((s) => s.shots || []);
  if (!t) return charCards() + waiting("Gemini is planning the shots; then the character sheets and one test image are drawn…") + footer(backToScript());
  const sh = shots.find((s) => s.id === t.shot_id);
  const media = t.file ? `<img src="${file(t.file)}" />` : `<span>${t.status === "failed" ? "⚠️ failed - click Resume" : "⏳ drawing…"}</span>`;
  return `
    ${voiceSettings(false)}
    ${charCards()}
    <h2>Test image #${t.n} · shot ${esc(t.shot_id)}</h2>
    <div class="test">
      <div class="test-media">${media}</div>
      <div class="card">${shotInfo(sh)}${rejectBox("image", sh)}</div>
    </div>
    <div class="meta">Plan: ${shots.length} shots in total · see <code>production/scene-plan.md</code></div>
    ${footer(`${backToScript()}<span class="grow meta">Approving uses this image as the style reference and draws the other <b>${shots.length - 1}</b> images
        (≈ ${money((shots.length - 1) * IMAGE_USD)} now${SYS.economy_batches ? `, or ≈ ${money((shots.length - 1) * IMAGE_USD / 2)} in economy - same pictures, ready within minutes to hours` : ""}).</span>
      ${SYS.economy_batches ? `<button class="${SYS.prefs?.IMAGE_MODE_DEFAULT === "now" ? "" : "primary"}" id="approveTestEco" ${!t.file || busy() ? "disabled" : ""} title="Gemini Batch mode: identical pictures at half price; usually minutes to a few hours, at most 24 h">💰 Approve → economy (half price)</button>` : ""}
      <button class="${SYS.prefs?.IMAGE_MODE_DEFAULT === "now" || !SYS.economy_batches ? "primary" : ""}" id="approveTestImage" ${!t.file || busy() ? "disabled" : ""}>✅ Approve → draw now</button>`)}`;
}

// ---------------- the narrator circle: the channel's narrator face, lip-synced to every narrator line

function narratorCard() {
  // what the narrator circle needs from you; html`` escapes every value
  const n = data.narrator_circle;
  if (!n) return "";
  const face = n.portrait ? html`<img src="${safeUrl(n.portrait)}" alt="" style="width:64px;height:64px;border-radius:50%;object-fit:cover;flex:none">` : "";
  if (n.no_narrator) return String(html`<div class="card"><div class="row">${face}<div class="grow"><h3 style="margin:0">Narrator circle</h3>
    <div class="meta">This video has no narrator (characters only), so there is no circle.</div></div></div></div>`);
  if (n.error) return String(html`<div class="card"><h3 style="margin-top:0">Narrator circle</h3><div class="err">${n.error}</div></div>`);
  const all = n.made >= n.pieces - n.too_long;
  const buttons = n.running ? html`<div class="meta">⏳ Making the narrator clips… each takes a few minutes.</div>` : html`<div class="row" style="margin-top:8px">
      ${!all && n.test.length && n.test.length < n.missing.length ? html`<button class="small" id="narTest" data-usd="${n.test_usd}">🧪 Test the first ~20 s (~${money(n.test_usd)})</button>` : ""}
      ${!all ? html`<button class="small primary" id="narMake" data-usd="${n.missing_usd}" data-n="${n.missing.length}">🗣 Make ${n.made ? "the remaining " : "all "}${n.missing.length} narrator clips (~${money(n.missing_usd)})</button>` : ""}
      <button class="small ghost" id="narUse" data-use="${n.on ? 0 : 1}">${n.on ? "Turn the circle off" : "Turn the circle on"}</button></div>`;
  return String(html`<div class="card" id="narratorCard"><div class="row" style="align-items:flex-start">${face}<div class="grow">
      <h3 style="margin:0">Narrator circle <span class="meta">${n.on ? "on" : "off"}</span></h3>
      <div class="meta">The channel's narrator says every narrator line, lip-synced, in a circle at the bottom right. It hides while a character speaks and for the end screen.</div>
      <div style="margin-top:6px"><b>${n.made}</b> of <b>${n.pieces}</b> narrator pieces made · ${n.seconds}s of narration · all of them ≈ <b>${money(n.total_usd)}</b>${n.score != null ? ` · average lip match ${n.score}` : ""}</div>
      ${n.score != null && n.score < 0.7 ? html`<div class="err">Some lips may not match well - watch the video before approving.</div>` : ""}
      ${n.failed ? html`<div class="err">${n.failed} piece(s) failed - the circle hides there. Make them again below.</div>` : ""}
      ${n.stale ? html`<div class="meta">${n.stale} earlier clip(s) are not used: their line or the narrator face changed. They are kept.</div>` : ""}
      ${n.too_long ? html`<div class="meta">${n.too_long} piece(s) are too long for one clip; the circle hides there.</div>` : ""}
      ${buttons}
    </div></div></div>`);
}

// ---------------- 5/7/8. shot grid

function talkBlock(sh) {
  const t = sh.talk, o = data.talking?.options?.[sh.id];
  if (!t && !o) return "";
  const buy = o?.words ? `<button class="small sh-talk" data-usd="${o.usd}">🗣 ${t?.file ? "Make again" : "Make talking clip"} (~${money(o.usd)})</button>` : "";
  if (t?.status === "running") return `<div class="meta">🗣 Making the talking clip… takes a few minutes.</div>`;
  if (t?.status !== "done") {
    return `<div class="talk">${o?.words ? `<div class="meta hi">🗣 ${esc(o.name)} can say on camera: «${esc(o.words)}»</div>`
      : o?.why ? `<div class="meta">🗣 No talking clip here: ${esc(o.why)}.</div>` : ""}
      ${t?.error ? `<div class="err">${esc(t.error)}</div>` : ""}${buy}</div>`;
  }
  const stale = data.talking?.stale?.includes(sh.id);
  return `<div class="talk">
    <div class="meta hi">🗣 «${esc(t.words)}»</div>
    ${t.preview ? `<video controls preload="metadata" poster="${file(sh.image)}" src="${file(t.preview)}"></video>` : ""}
    ${stale ? `<div class="err">The picture or the line changed after this clip was made, so it is not used.</div>`
      : t.score != null && t.score < 0.7 ? `<div class="err">The lips may not match well - watch it before using it.</div>` : ""}
    ${t.error ? `<div class="err">${esc(t.error)}</div>` : ""}
    <div class="row"><button class="small sh-talk-use" data-use="${t.off ? 1 : 0}">${t.off ? "Use the talking clip" : "Show the picture instead"}</button>${buy}</div>
  </div>`;
}

function renderShot(sh, mode) {
  const clipReady = sh.clip_status === "done" && sh.clip;
  const showClip = (mode !== "images" || SYS.stills_mode) && clipReady;    // clips you already have stay visible
  const mediaHtml = showClip
    ? `<video controls preload="metadata" poster="${sh.image ? file(sh.image) : ""}" src="${file(sh.clip)}"></video>`
    : sh.image ? `<img src="${file(sh.image)}" loading="lazy" />`
    : `<span>${sh.image_status === "failed" ? "⚠️ image failed" : "⏳ drawing…"}</span>`;
  const st = (s) => `<span class="badge ${esc(s)}">${esc(s || "pending")}</span>`;
  const isTest = data.test?.image?.shot_id === sh.id;
  return `
    <div class="shot" data-shot="${esc(sh.id)}">
      <div class="media">${mediaHtml}</div>
      <div class="body">
        <div class="row"><b>Shot ${esc(sh.id)}</b>${isLocked(shotFile(sh, "picture")) ? `<span class="badge running">🔒 picture</span>` : ""}${isLocked(shotFile(sh, "clip")) ? `<span class="badge running">🔒 clip</span>` : ""}${isTest ? `<span class="badge done">approved test</span>` : ""}<span class="meta">${sh.duration}s</span>
          <span class="grow"></span>image ${st(sh.image_status)} ${mode !== "images" ? `clip ${st(sh.clip_status)}` : ""}</div>
        ${sh.error ? `<div class="err">${esc(sh.error)}</div>` : ""}
        ${sh.qa?.auto_fixed ? `<div class="meta" title="${esc(sh.qa.auto_fixed)}">🛠 Auto-fixed by the inspector: ${esc(sh.qa.auto_fixed.slice(0, 90))}</div>` : ""}
        ${sh.qa && sh.qa.ok === false ? `<div class="err">Inspector: ${esc((sh.qa.fix || "").slice(0, 140))} - check before approving</div>` : ""}
        ${talkBlock(sh)}
        <details><summary class="meta">Prompts & reject</summary>
          <label>Image prompt</label><textarea class="sh-img">${esc(sh.image_prompt_en)}</textarea>
          <label>Motion prompt</label><textarea class="sh-mot">${esc(sh.motion_prompt_en)}</textarea>
          <label>What's wrong? (optional - Gemini rewrites the prompt)</label><textarea class="sh-fb" placeholder="e.g. wrong time of day; character's shirt should be red"></textarea>
          <div class="row" style="margin-top:6px">
            <button class="small sh-redraw" ${isLocked(shotFile(sh, "picture")) || isLocked(shotFile(sh, "clip")) ? `disabled title="Locked - unlock in the Takes tab"` : ""}>✖ Reject image & redraw</button>
            ${mode !== "images" ? `<button class="small sh-reclip" ${isLocked(shotFile(sh, "clip")) ? "disabled" : ""}>✖ Reject clip & redo (~${money(sh.duration * SYS.veo_price_per_second)})</button>` : ""}
          </div>
          <div class="meta">Rejected pictures and clips are kept (Files tab: takes, video/kept).</div>
        </details>
      </div>
    </div>`;
}

function shotGrid(mode) {
  return data.script.scenes.map((s, i) => `
    <div class="card">
      <div class="scene-head"><span class="scene-num">Scene ${i + 1}</span><span class="meta">voice ${s.audio_duration?.toFixed(1)}s · ${(s.shots || []).length} shot(s)</span>
        <button class="small rerec" data-scene="${s.id}" ${busy() || isLocked(voiceFile(s.id)) ? "disabled" : ""}>${isLocked(voiceFile(s.id)) ? "🔒 Voice locked" : "🎙️ Re-record voice"}</button>${sceneButtons(s)}</div>
      ${sceneEditor(s)}
      ${soundEditor(s)}
      ${beatsView(s, true)}
      ${s.audio ? `<audio controls preload="none" src="${file(s.audio)}?v=${s.audio_v || 0}"></audio>` : ""}
      <div class="shots">${(s.shots || []).map((sh) => renderShot(sh, mode)).join("")}</div>
    </div>`).join("");
}

function renderImages() {
  const shots = data.script.scenes.flatMap((s) => s.shots || []);
  const done = shots.every((s) => s.image_status === "done");
  const prev = data.preview ? `
    <h2>Free preview (still images + voice)</h2>
    <div class="card final"><video controls src="${file(data.preview.video)}"></video>
    <div class="meta">${data.preview.duration}s · no Veo cost</div></div>` : "";
  return `
    ${voiceSettings(false)}
    ${charCards() + narratorCard()}
    ${prev}
    <div data-micro="board"></div>
    <h2>All images</h2>
    ${shotGrid("images")}
    ${shots.some((s) => s.image_status === "failed") ? `<button id="retryImgs" ${busy() ? "disabled" : ""}>↻ Retry failed images</button>` : ""}
    ${footer(`<button id="previewBtn" ${!done || busy() ? "disabled" : ""}>🎞️ Free preview</button>
      ${SYS.stills_mode
        ? `<span class="grow meta">Free stills mode: approving animates each image with a smooth zoom/pan and assembles the video. No AI video, no cost.</span>
      <button class="primary" id="approveImages" ${!done || busy() ? "disabled" : ""}>✅ Approve all images → build video (free)</button>`
        : `<span class="grow meta">Approving makes <b>one test video</b> (≈ ${money(data.cost?.test_usd || 0)}). The other clips wait for your approval.</span>
      <button class="primary" id="approveImages" ${!done || busy() ? "disabled" : ""}>✅ Approve all images → make test video</button>`}`)}`;
}

// ---------------- 6. test video

// Making a video again over a finished one needs a yes; returns false when the creator says no.
function remake(path, label, before) {      // `before` saves what is on screen - only after the yes
  const has = !!data.final?.video;
  if (has && !confirm("This replaces your finished video. A copy of the old one is kept in publish/previous. Continue?")) return false;
  act(async () => { if (before) await before(); return api("POST", path + (has ? "?replace=true" : "")); }, label);
}

function stillsSwitch() {
  return `<div class="card"><h3 style="margin-top:0">🆓 Free stills mode is on</h3>
    <div>AI video is switched off, so no more clips will be paid for. Your ${data.script.scenes.flatMap((s) => s.shots || []).length} approved images
      will each get a smooth zoom or pan, synced to the ${esc(videoLang(data.settings) === "en" ? "English" : "Hindi")} voice-over, and the video is assembled for review.</div>
    ${data.test?.video?.file ? `<div class="meta" style="margin-top:6px">The unused test video is kept, out of use.</div>` : ""}
    <button class="primary" id="useStills" style="margin-top:10px" ${busy() ? "disabled" : ""}>🎞️ Build video free from the images</button></div>`;
}

const backToImages = () => `<button id="backImages" ${busy() ? `disabled title="Press Stop first"` : ""}>← Back to pictures</button>`;

function renderTestVideo() {
  if (SYS.stills_mode) return stillsSwitch() + footer(backToImages());
  const t = data.test?.video;
  if (!t) return waiting("Veo is animating the test video…") + footer(backToImages());
  const shots = data.script.scenes.flatMap((s) => s.shots || []);
  const sh = shots.find((s) => s.id === t.shot_id);
  const media = t.file ? `<video controls autoplay muted loop src="${file(t.file)}"></video>`
    : `<span>${t.status === "failed" ? "⚠️ failed - click Resume" : "⏳ Veo is animating (a few minutes)…"}</span>`;
  const c = data.cost || {};
  return `
    <h2>Test video #${t.n} · shot ${esc(t.shot_id)}</h2>
    <div class="test">
      <div class="test-media">${media}</div>
      <div class="card">${shotInfo(sh)}${t.seconds ? `<div class="meta">Actual length ${t.seconds}s</div>` : ""}
        ${rejectBox("video", sh, ` (~${money(c.test_usd || 0)})`)}</div>
    </div>
    ${footer(`${backToImages()}<span class="grow meta">Approving makes the other <b>${Math.max(0, (c.clips_to_make || 1) - 1)}</b> clips: ≈ <b>${money(Math.max(0, (c.usd || 0) - (c.test_usd || 0)))}</b> at ${money(c.price_per_second || 0)}/s.</span>
      <button class="primary" id="approveTestVideo" ${!t.file || busy() ? "disabled" : ""}>✅ Approve test video → make all clips</button>`)}`;
}

// ---------------- 7. clips

function renderClips() {
  if (SYS.stills_mode) return busy() ? waiting("Building the video from your images…") : stillsSwitch();
  const c = data.cost || {};
  const shots = data.script.scenes.flatMap((s) => s.shots || []);
  const pending = shots.filter((s) => s.clip_status !== "done" && s.clip_status !== "running").length;
  return `
    ${voiceSettings(false)}
    <div data-micro="board"></div>
    <h2>All clips</h2>
    ${shotGrid("clips")}
    ${footer(`<span class="grow meta">${c.clips_to_make ? `${c.clips_to_make} clip(s) not done (≈ ${money(c.usd)})` : "All clips done"}</span>
      ${pending ? `<button id="makePending" ${busy() ? "disabled" : ""}>🎬 Make missing clips</button>` : ""}
      <button class="primary" id="assembleBtn" ${busy() ? "disabled" : ""}>🧩 Assemble review copy</button>`)}`;
}

// ---------------- 8. review

function renderReview() {
  const f = data.final;
  if (!f) return waiting("Assembling the review copy…");
  const checks = (f.checks || []).map((c) => `<tr><td>${c.ok ? "✅" : "⚠️"}</td><td>${esc(c.name)}</td><td class="meta">${esc(c.detail)}</td></tr>`).join("");
  return `
    <h2>Review copy</h2>
    ${f.stale ? `<div class="card warn"><b>⚠️ Scenes, voice or sounds changed after this copy was made.</b> Click <b>🧩 Re-assemble</b> to update the video before approving.</div>` : ""}
    <div class="card final">
      <video controls src="${file(f.video)}"></video>
      <div class="meta" style="margin-top:6px">${f.duration}s · subtitles ${f.subtitles_burned ? "burned in" : "as .srt"} · music: ${esc(f.music || "none")}</div>
      ${f.fallback_shots?.length ? `<div class="err">These shots used a still image because their clip was missing: ${esc(f.fallback_shots.join(", "))}</div>` : ""}
    </div>
    ${readinessCard() + narratorCard()}
    <div data-micro="board"></div>
    <div class="card"><h3 style="margin-top:0">Quality checks</h3><table class="checks">${checks}</table>
      <div class="meta">Saved to production/quality-checks.md</div></div>
    <details class="card" ${f.stale ? "open" : ""}><summary><b>✏️ Edit scenes / fix something</b> <span class="meta">- edit, add or remove a scene, re-record a voice or redraw ${SYS.stills_mode ? "an image" : "an image or clip"}, then re-assemble</span></summary>
      ${voiceSettings(false)}
      ${shotGrid(SYS.stills_mode ? "images" : "review")}
    </details>
    ${footer(`<button id="assembleBtn" ${busy() || data.script.scenes.some((s) => (s.shots || []).some((x) => x.image_status !== "done")) ? "disabled" : ""}>🧩 Re-assemble</button>
      <span class="grow meta">Approving writes the YouTube kit. <b>Every file is kept</b> (images, ${SYS.stills_mode ? "" : "clips, "}voice, tests), so the video can be re-opened and edited - files go only when you delete the project.</span>
      <button class="primary" id="approveFinal" ${busy() || f.stale ? "disabled" : ""}>✅ Approve final video</button>`)}`;
}

// ---------------- 9. done

function renderDone() {
  const f = data.final;
  const yt = f.youtube;
  const copy = (id, text, hi = true, max = 0) => `
    <div class="copybox"><textarea id="${id}" class="${hi ? "hi" : ""}" rows="${Math.min(14, String(text).split("\n").length + 1)}"
      ${max ? `maxlength="${max}" data-max="${max}"` : ""}>${esc(text)}</textarea>
    <button class="small" data-copy="${id}">Copy</button>
    ${max ? `<div class="meta counter" data-for="${id}">${[...String(text)].length} / ${max}</div>` : ""}</div>`;
  return `
    <h2>🎉 Final video</h2>
    <div class="card final">
      <video controls src="${file(f.video)}"></video>
      <div class="row" style="margin-top:10px">
        <a href="${file(f.video)}" download><button>⬇️ Video (.mp4)</button></a>
        <a href="${file(f.srt)}" download><button>⬇️ Hindi subtitles (.srt)</button></a>

        <span class="meta">${f.duration}s · subtitles ${f.subtitles_burned ? "burned in" : "as .srt (upload to YouTube)"}${f.intro ? ` · intro ${f.intro_seconds.toFixed(1)}s` : ""}${f.outro ? ` · ending ${f.outro_seconds.toFixed(1)}s` : ""}</span>
      </div>
    </div>
    ${yt ? `<div class="card">
      <h3 style="margin-top:0">YouTube upload kit <span class="meta">(edit freely before copying; also in publish/youtube-metadata.md)</span></h3>
      ${f.thumbnail ? `<div class="thumbs">
        <div><img src="${file(f.thumbnail_title || f.thumbnail)}" /><div class="row"><b>Thumbnail</b><span class="grow"></span>
          <a href="${file(f.thumbnail_title || f.thumbnail)}" download="thumbnail-title.jpg"><button class="small">⬇️ Download</button></a></div></div>
      </div>
      ${socialThumbs(f)}
      ${f.thumbnail_title && !f.title_ok ? `<div class="err">The AI's title lettering couldn't be verified - check the spelling, or redraw it below.</div>` : ""}
      ${f.thumbnail_title ? `<div class="row"><input id="thumbText" class="hi grow" value="${esc(f.thumbnail_title_text || "")}" />
        <button id="redoThumb" ${busy() ? "disabled" : ""}>🔁 Redraw title</button></div>
        <div class="meta">Edit the text (e.g. a shorter title) and redraw - the YouTube, Instagram and Status versions are all redrawn. The pictures stay the same.</div>` : ""}` : ""}
      <label>Title options <span class="meta">(max 100 characters)</span></label>${yt.title_options.map((t, i) => copy("ytT" + i, t, true, 100)).join("")}
      <label>Description <span class="meta">(chapters, sources, hashtags · max 5000 characters)</span></label>${copy("ytD", yt.full_description || yt.description, true, 5000)}
      ${yt.sources && yt.sources_shown != null && yt.sources_shown < yt.sources.length ? `<div class="meta">${yt.sources.length - yt.sources_shown} of ${yt.sources.length} sources left out to fit 5000 characters - all are in research/sources.md.</div>` : ""}
      <label>Tags</label>${copy("ytG", yt.tags.join(", "))}
      <label>Pinned comment</label>${copy("ytP", yt.pinned_comment)}
      <div class="meta">Category: ${esc(yt.category)} · On upload, mark "Altered or synthetic content" = Yes.</div>
    </div>` : ""}
    <div class="card row"><div class="grow"><b>Finished with this video?</b>
      <div class="meta">Download what you need first (⬇️ Downloads below), then remove it to free up space. This removes the final video, thumbnails, YouTube kit, research and script for this video.</div></div>
      <button class="danger" id="delBtn2">🗑️ Delete this video</button></div>
    ${data.cleanup ? `<div class="card meta">Cleanup done: deleted ${esc(data.cleanup.deleted.join(", ") || "nothing")}. Kept: ${esc(data.cleanup.kept.join(", "))}.</div>` : ""}`;
}


// what BHIM separated from the creator's own script: instructions are used, never spoken
function intakeCard(it) {
  if (!it) return "";
  const dirs = it.directions || [], heads = it.headings || [], glob = it.global || [];
  const n = dirs.length + heads.length + glob.length;
  if (!n) return `<div class="meta" style="margin:6px 0">🧠 BHIM read your script: everything in it is spoken content (no studio instructions found).</div>`;
  const icon = { visual: "🖼", sound: "🔊", music: "🎵", delivery: "🎙", pause: "⏸", camera: "🎥" };
  return `<details class="card intake" style="margin:8px 0"><summary>🧠 <b>BHIM found ${n} instruction${n > 1 ? "s" : ""} in your script</b> -
      used for visuals, sounds and delivery, <b>not spoken</b>${it.ai ? "" : ` <span class="meta">(AI unavailable - only obvious notes were caught)</span>`}</summary>
    ${glob.length ? `<div style="margin-top:8px"><b>For the whole video</b> <span class="meta">(added to the video's instructions)</span><ul>${glob.map((g) => `<li>${esc(g)}</li>`).join("")}</ul></div>` : ""}
    ${heads.length ? `<div style="margin-top:8px"><b>Headings</b> <span class="meta">(start a new scene)</span><ul>${heads.map((h) => `<li>${esc(h)}</li>`).join("")}</ul></div>` : ""}
    ${dirs.length ? `<div style="margin-top:8px"><b>Directions</b><ul>${dirs.map((d) => `<li>${icon[d.about] || "📝"} <span class="meta">line ${d.line}</span> ${esc(d.text)}</li>`).join("")}</ul></div>` : ""}
    <div class="meta">If something here should be spoken, add it to that scene's narration below (or tell BHIM).</div></details>`;
}
