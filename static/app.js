// Hindi Video Studio - single-page UI (no build step)
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STAGES = [
  ["research", "1 · Research"],
  ["script", "2 · Script"],
  ["voice", "3 · Voice"],
  ["test_image", "4 · Test image"],
  ["images", "5 · All images"],
  ["test_video", "6 · Test video"],
  ["clips", "7 · All clips"],
  ["review", "8 · Final review"],
  ["done", "9 · Done"],
];
const STAGE_INDEX = Object.fromEntries(STAGES.map(([k], i) => [k, i]));

let SYS = null;
let current = null;      // slug
let data = null;         // project json
let lastSig = "";
let pollTimer = null;

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = json.detail;
    const msg = Array.isArray(d)   // validation errors → readable text
      ? d.map((e) => `${(e.loc || []).filter((x) => x !== "body").join(" › ")}: ${e.msg}`).join("; ")
      : d;
    throw new Error(msg || res.statusText);
  }
  return json;
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), 3500);
}

async function act(fn, okMsg) {
  try {
    const r = await fn();
    if (okMsg) toast(okMsg);
    await refresh(true);
    return r;
  } catch (e) {
    toast("⚠️ " + e.message);
  }
}

const file = (p) => `/files/${encodeURIComponent(data.slug)}/${esc(p)}`;
const money = (x) => `$${Number(x).toFixed(2)}`;

// ------------------------------------------------------------------ sidebar

let PROJECTS = [];
async function loadSidebar() {
  const list = await api("GET", "/api/projects");
  PROJECTS = list;
  $("#projectList").innerHTML = list.length
    ? list.map((p) => `
      <div class="proj ${p.slug === current ? "active" : ""}" data-slug="${esc(p.slug)}">
        <div class="t">${p.kind === "series" ? "🧩 " : p.part_of ? "↳ " : ""}${esc(p.title_hi || p.topic)}</div>
        <div class="s">${p.kind === "series" ? (p.stage === "done" ? "✓ Complete video" : `Long video · ${p.parts} parts`) : esc(stageLabel(p.stage))}${p.part_of ? ` · part ${p.part_of.k}/${p.part_of.n}` : ""}${p.job?.state === "running" ? " · ⏳" : ""}${p.job?.state === "error" ? " · ⚠️" : ""}${p.job?.state === "paused" ? " · ⏸" : ""}</div>
      </div>`).join("")
    : `<div class="meta">No videos yet.</div>`;
  $$(".proj").forEach((el) => (el.onclick = () => openProject(el.dataset.slug)));
}

function stageLabel(stage) {
  return (STAGES[STAGE_INDEX[stage] ?? 0] || [])[1] || stage;
}

async function loadSystem() {
  SYS = await api("GET", "/api/system");
  $("#systemStatus").innerHTML = `
    Gemini key: ${SYS.gemini_key ? "✅" : "❌ missing"}<br>
    Subtitle burn-in: ${SYS.can_burn_subtitles ? "✅" : "- (.srt only)"}<br>
    Video: ${SYS.stills_mode ? "free stills (zoom/pan)" : "AI clips (paid)"}<br>
    <span title="${esc(JSON.stringify(SYS.models, null, 1))}">Models ⓘ</span>`;
}

// ------------------------------------------------------------------ new project

function showNew() {
  current = null;
  data = null;
  document.body.classList.add("no-project");
  history.replaceState(null, "", "/" + location.hash);
  loadSidebar();
  const voices = voiceOptions(SYS.genres[0].voice, SYS.genres[0].id);
  $("#main").innerHTML = `
    <h1>New Hindi video</h1>
    <div class="sub">Pick a genre - it sets the script's tone and pace, the voice, the visual style and the background sounds. Nothing is generated past each step until you approve it.</div>
    <div class="card">
      <label>📺 Channel</label>
      <div class="row"><select id="nChannel" class="grow"><option value="">No channel - write for a broad general audience</option></select>
        <a href="#channels"><button class="small" type="button">＋ Add / edit channels</button></a></div>
      <div id="channelInfo" class="meta"></div>
      <label>Genre</label>
      <div class="genres">${SYS.genres.map((g, i) => `<label class="genre ${i === 0 ? "on" : ""}" data-genre="${g.id}" title="${esc(g.about)}">
        <input type="radio" name="genre" value="${g.id}" ${i === 0 ? "checked" : ""} hidden>${esc(g.label)}</label>`).join("")}</div>
      <div class="meta" id="genreAbout">${esc(SYS.genres[0].about)}</div>
      <label class="inline"><input type="checkbox" id="nOwn"> 📝 I have my own script <span class="meta">- your words are used as written; the AI adds scenes, character voices, sound effects and visuals</span></label>
      <div id="ownBox" hidden>
        <textarea id="nScript" class="hi" rows="10" placeholder="Paste your full Hindi script here. Dialogue in quotes (or after 'X ने कहा') is given to that character's voice."></textarea>
        <div class="meta" id="nScriptInfo"></div>
      </div>
      <label>Topic or story idea (Hindi or English)</label>
      <input id="nTopic" placeholder="e.g. ब्लैक होल कैसे बनते हैं / How do black holes form?" />
      <div class="row">
        <div class="grow"><label>Final video length (minutes) - required</label><input id="nDur" type="number" min="0.5" max="120" step="0.5" placeholder="e.g. 3" /></div>
        <div class="grow"><label>Language style</label>
          <select id="nStyle">
            <option value="conversational">Conversational Hindi (recommended)</option>
            <option value="hinglish">Hinglish</option>
            <option value="shuddh">Shuddh / formal Hindi</option>
          </select></div>
        <div class="grow"><label>Narrator voice</label>
          <div class="row"><select id="nVoice" class="grow">${voices}</select><button id="previewVoice" class="small">▶ Hear</button></div>
        </div>
      </div>
      <audio id="voiceAudio" controls style="display:none"></audio>
      <label>Audience (optional)</label>
      <input id="nAud" placeholder="e.g. school students, 10-16 years" />
      <label>Extra instructions (optional)</label>
      <textarea id="nNotes" placeholder="e.g. Use a curious owl as the narrator character. Realistic cinematic look."></textarea>
      <label class="inline" style="margin-top:12px"><input type="checkbox" id="nResearch" checked> 🔎 Research facts on the web first <span class="meta">(untick to skip research and go straight to the script - on by default for factual genres, off for stories and your own script)</span></label>
      <div class="row" style="margin-top:14px"><button class="primary" id="createBtn">🔎 Research & write script</button>
        <span class="meta" id="nWords"></span></div>
    </div>
    <h2>🎬 Default intro & ending video</h2>
    <div class="card" id="defaultBumpers"><div class="meta">Loading…</div></div>`;
  loadDefaultBumpers();
  const genreOf = () => SYS.genres.find((g) => g.id === ($("input[name=genre]:checked") || {}).value) || SYS.genres[0];
  const words = () => {
    const v = $("#nDur").value;
    const parts = Math.max(2, Math.ceil(v / (SYS.max_video_min - 2)));
    $("#nWords").textContent = v ? `≈ ${Math.round(v * genreOf().wpm)} Hindi words for ${v} minutes`
      + (v > SYS.max_video_min ? ` · made in ${parts} parts, one after another, then joined into one video` : "") : "";
  };
  const syncBtn = () => ($("#createBtn").textContent = $("#nResearch").checked ? "🔎 Research & write script" : "✍️ Write script");
  $("#nDur").oninput = words;
  loadChannelPicker(words);
  $("#nResearch").onchange = syncBtn;
  $$(".genre").forEach((el) => (el.onclick = () => {
    $$(".genre").forEach((x) => x.classList.toggle("on", x === el));
    $("input", el).checked = true;
    const g = genreOf();
    $("#genreAbout").textContent = g.about;
    $("#nVoice").innerHTML = voiceOptions(g.voice, g.id);   // this genre's voices first, best one selected
    $("#nResearch").checked = !g.fiction;
    syncBtn(); words();
  }));

  $("#previewVoice").onclick = async () => {
    const b = $("#previewVoice");
    b.disabled = true;
    b.textContent = "…";
    try {
      const r = await api("POST", "/api/voice-preview", { voice: $("#nVoice").value });
      const a = $("#voiceAudio");
      a.style.display = "block";
      a.src = r.url;
      a.play();
    } catch (e) { toast("⚠️ " + e.message); }
    b.disabled = false;
    b.textContent = "▶ Hear";
  };
  const own = () => $("#nOwn").checked && $("#nScript").value.trim();
  const ownInfo = () => {
    const t = $("#nScript").value.trim();
    const w = t ? t.split(/\s+/).length : 0;
    const min = w / genreOf().wpm;
    const parts = Math.max(2, Math.ceil(min / (SYS.max_video_min - 2)));
    $("#nScriptInfo").innerHTML = w ? `${w} words · about <b>${min.toFixed(1)} min</b> at this genre's pace${
      min > SYS.max_total_min ? ` · <span class="err">over the ${SYS.max_total_min}-minute maximum - please shorten it</span>`
      : min > SYS.max_video_min ? ` · made in <b>${parts} parts</b> (split at paragraph breaks, words unchanged), one after another, then joined into one video` : ""}` : "";
    if (w && !$("#nTopic").value.trim()) $("#nTopic").placeholder = t.split("\n")[0].slice(0, 80);
  };
  $("#nOwn").onchange = () => {
    const on = $("#nOwn").checked;
    $("#ownBox").hidden = !on;
    $("#nDur").disabled = on;
    $("#nDur").placeholder = on ? "measured from your script" : "e.g. 3";
    if (on) $("#nResearch").checked = false;
    syncBtn();
    if (on) $("#createBtn").textContent = "🎬 Use my script";
  };
  $("#nScript").oninput = ownInfo;
  $("#createBtn").onclick = async () => {
    const script = own();
    let topic = $("#nTopic").value.trim();
    if (script && topic.length < 3) topic = script.split("\n")[0].slice(0, 80);
    const dur = parseFloat($("#nDur").value);
    if (topic.length < 3) return toast("Please enter a topic");
    if ($("#nOwn").checked && !script) return toast("Paste your script, or untick 'I have my own script'");
    if (!script && !(dur >= 0.5)) return toast("Please enter the final video length in minutes");
    try {
      const r = await api("POST", "/api/projects", {
        topic, duration_min: script ? null : dur, script_text: script || null, language_style: $("#nStyle").value,
        genre: genreOf().id, research: $("#nResearch").checked, channel_id: $("#nChannel").value || null,
        audience: $("#nAud").value, notes: $("#nNotes").value, voice: $("#nVoice").value,
      });
      openProject(r.slug);
    } catch (e) { toast("⚠️ " + e.message); }
  };
}

// ------------------------------------------------------------------ project view

async function openProject(slug) {
  current = slug;
  lastSig = "";
  asSig = "";
  pendingFiles = [];
  document.body.classList.remove("no-project");
  history.replaceState(null, "", "/?p=" + encodeURIComponent(slug) + (location.hash || "#studio"));
  await refresh(true);
  loadSidebar();
}

function signature(d) {
  // everything except live progress text, so typing isn't interrupted by progress updates
  const j = d.job || {};
  return JSON.stringify([d.stage, d.research, d.script, d.test, d.final, d.preview, d.settings, d.branding, j.state, j.name, d.queue]);
}

async function refresh(force = false) {
  if (!current) return;
  let d;
  try { d = await api("GET", "/api/projects/" + encodeURIComponent(current)); }
  catch (e) { toast("⚠️ " + e.message); return; }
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
    if (prevState === "running" && d.job?.state !== "running") loadSidebar();
  }
  schedulePoll();
}

function busy() {
  return data && (data.job?.state === "running" || (data.queue || []).length > 0);
}

function schedulePoll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(() => refresh(false), busy() ? 2500 : 15000);
}

function renderJob() {
  const box = $("#jobBox");
  if (!box || !data) return;
  const j = data.job || {};
  const q = data.queue || [];
  if (j.state === "running" || q.length) {
    const pct = j.total ? Math.round((100 * j.done) / j.total) : 5;
    box.className = "job";
    box.innerHTML = `<div class="msg">⏳ ${esc(j.message || "Working…")}</div>
      ${q.length ? `<div class="meta">Queued next: ${esc(q.join(", "))}</div>` : ""}
      <div class="bar"><div style="width:${pct}%"></div></div>`;
  } else if (j.state === "error" || j.state === "paused") {
    box.className = "job error";
    box.innerHTML = `<div class="row"><div class="msg grow">${j.state === "paused" ? "⏸ Paused" : "⚠️ Failed"} during "${esc(j.name)}": ${esc(j.message)}</div>
      <button class="primary small" id="resumeBtn">↻ Resume</button></div>
      ${j.error ? `<details><summary class="meta">Details</summary><pre>${esc(j.error)}</pre></details>` : ""}`;
    $("#resumeBtn").onclick = () => act(() => api("POST", `/api/projects/${current}/resume`), "Resuming from the saved checkpoint…");
  } else if (j.warnings) {
    box.className = "job error";
    box.innerHTML = `<div class="msg">⚠️ ${esc(j.warnings)}</div>`;
  } else {
    box.className = "";
    box.innerHTML = "";
  }
}

function render() {
  const d = data;
  const sc = d.script;
  const idx = STAGE_INDEX[d.stage] ?? 0;
  const steps = STAGES.map(([key, label], i) => (SYS.stills_mode && ["test_video", "clips"].includes(key)) ? ""
    : `<div class="step ${i < idx ? "done" : i === idx ? "now" : ""}">${i < idx ? "✓ " : ""}${label}</div>`).join("");
  const R = {
    research: renderResearch, script: renderScript, voice: renderVoice, test_image: renderTestImage,
    images: renderImages, test_video: renderTestVideo, clips: renderClips, review: renderReview, done: renderDone,
  }[d.stage] || renderResearch;
  const RR = d.kind === "series" && d.stage !== "done" ? renderParts : R;

  $("#main").innerHTML = `
    <div class="row"><div class="grow">
      <h1 class="hi">${esc(sc?.title_hi || d.topic)}</h1>
      <div class="sub"><select id="projChannel" class="small" title="Who this video is for" ${busy() || d.stage === "done" ? "disabled" : ""}>
          <option value="">📺 No channel (broad audience)</option>
          ${CHANNELS.map((c) => `<option value="${esc(c.id)}" ${c.id === d.settings.channel_id ? "selected" : ""}>📺 ${esc(c.name)}</option>`).join("")}
        </select> · ${esc((SYS.genres.find((g) => g.id === d.settings.genre) || {}).label || "")} · ${esc(sc?.title_en || "")} · ${d.settings.duration_min} min · folder: <code>projects/${esc(d.slug)}/</code></div></div>
      <button class="small danger" id="delBtn">🗑️ ${d.stage === "done" ? "Delete video" : "Delete project"}</button></div>
    ${d.kind === "series" ? "" : `<div class="steps">${steps}</div>`}
    <div id="jobBox"></div>
    ${d.part_of ? `<div class="card">🧩 <b>Part ${d.part_of.k} of ${d.part_of.n}</b> of a long video -
      <a href="#" data-openpart="${esc(d.part_of.id)}">open the main project</a>. The intro, title, ending, YouTube kit and thumbnails are made once, for the complete video.
      ${d.part_of.k < d.part_of.n ? `After you approve this part's script you can start part ${d.part_of.k + 1} from the main project.`
        : "This is the last part: when every part is approved, merge them from the main project."}
      <div style="margin-top:8px"><button class="small" data-openpart="${esc(d.part_of.id)}">🧩 Go to the main project ›</button></div></div>` : ""}
    ${d.stage !== "done" && !d.part_of ? bumperCard() : ""}
    ${RR()}
    ${downloadsCard()}`;
  renderJob();
  $$("#delBtn, #delBtn2").forEach((b) => (b.onclick = removeProject));
  $$("[data-openpart]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openProject(a.dataset.openpart); }));
  $$("[data-startpart]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("POST", `/api/projects/${current}/parts/${b.dataset.startpart}/start`);
      await loadSidebar();
      openProject(r.slug);
    } catch (e) { toast("⚠️ " + e.message); b.disabled = false; }
  }));
  const mg = $("#mergeParts");
  if (mg) mg.onclick = () => confirm("Merge all parts into one complete video? Afterwards the part projects are removed (their scripts are kept).")
    && act(() => api("POST", `/api/projects/${current}/parts/merge`), "Joining the parts into one video…");
  const pc = $("#projChannel");
  if (pc) pc.onchange = async () => {
    try {
      await api("PATCH", `/api/projects/${current}/settings`, { channel_id: pc.value });
      const c = CHANNELS.find((x) => x.id === pc.value);
      alert(c ? `Channel set to ${c.name}.${c.intro || c.outro ? " Its intro/ending will be used." : ""}\nSteps generated from now on are tailored to this channel (use Revise to rewrite earlier ones).`
        : "No channel - steps generated from now on are written for a broad audience.");
    } catch (e) { alert(e.message); }
    openProject(current);
  };
  bind();
  bindBumpers();
  bindDownloads();
}

const waiting = (msg) => `<div class="empty">⏳ ${msg}</div>`;
const footer = (inner) => `<div class="footer-bar">${inner}</div>`;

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
      ${r.facts.map((f) => `<div class="fact"><b>${esc(f.id)}</b> ${badge(f.status)} ${esc(f.claim)} <span class="meta">(${esc(f.source_ids.join(", "))})</span></div>`).join("")}
      ${list("Caveats", r.caveats)}${list("Conflicting evidence", r.conflicts)}${list("Could not be verified (will not be stated as fact)", r.unverified)}
    </div>
    <div class="card"><h3 style="margin-top:0">Sources</h3>
      ${r.sources.map((s) => `<div class="fact"><b>${esc(s.id)}</b> <a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a>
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
      <div class="scene-head"><span class="scene-num">दृश्य ${i + 1}</span>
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
      ${data.settings.own_script ? `<div class="card ${(sc.source_check?.words_kept ?? 1) < 0.97 ? "warn" : ""}" style="margin:8px 0">📝 <b>Your own script</b> -
        ${sc.source_check ? `${(sc.source_check.words_kept * 100).toFixed(1)}% of your words kept as written` : "used as written"}.
        The AI added scenes, who speaks each line, delivery, sound effects and visuals. Revising keeps your words. Your original: <code>script/source-script.md</code></div>` : ""}
      <label>Hindi title</label><input id="sTitle" class="hi" value="${esc(sc.title_hi)}" />
      <label>Visual style (applies to every image)</label><textarea id="sStyle">${esc(sc.style_bible)}</textarea>
    </div>
    ${chars ? `<h2>Characters</h2>${chars}` : ""}
    <h2>Scenes</h2>
    ${scenes}
    <button id="addScene">+ Add scene</button>
    <h2>Not happy? Ask Gemini to revise</h2>
    <div class="card"><textarea id="feedback" placeholder="e.g. Make the opening more dramatic, shorter sentences."></textarea>
      <button id="reviseBtn" style="margin-top:8px" ${busy() ? "disabled" : ""}>${data.settings.own_script ? "🔁 Re-adapt (your words stay the same)" : "🔁 Revise script (this draft is deleted)"}</button></div>
    ${footer(`<button id="saveScript">💾 Save edits</button>
      <span class="grow meta">Approving records the Hindi voice-over only (cheap). Nothing else is generated until you approve the voice.</span>
      <button class="primary" id="approveScript" ${busy() ? "disabled" : ""}>✅ Approve script</button>`)}`;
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
  const voices = voiceOptions(d.settings.voice, d.settings.genre);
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
        🎬 Show the video's title after the intro <span class="meta">- cinematic, in a ${esc((SYS.genres.find((g) => g.id === d.settings.genre) || {}).label || "genre")} font; it fades away as the story continues</span></label>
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
    ${sc.scenes.map((s, i) => `
      <div class="card">
        <div class="scene-head"><span class="scene-num">दृश्य ${i + 1}</span>
          <span class="meta">${s.audio_duration ? `${s.audio_duration.toFixed(1)}s · 🎙️ ${esc(voiceName(s.voice || data.settings.voice))}` : "recording…"}</span>
          <button class="small rerec" data-scene="${s.id}" ${busy() ? "disabled" : ""}>🎙️ Re-record</button>${sceneButtons(s)}</div>
        ${sceneEditor(s)}
        ${beatsView(s)}
        ${s.audio ? `<audio controls preload="none" src="${file(s.audio)}?v=${s.audio_v || 0}"></audio>` : ""}
      </div>`).join("")}
    ${footer(`<button id="backScript">← Back to script</button>
      <span class="grow meta">Approving plans the shots and draws <b>one test image</b> only.</span>
      <button class="primary" id="approveVoice" ${!ready || busy() ? "disabled" : ""}>✅ Approve voice → draw test image</button>`)}`;
}

function pronRow(a, b) {
  return `<div class="pron-row"><input class="p-a" value="${esc(a)}" placeholder="e.g. AI" /><input class="p-b hi" value="${esc(b)}" placeholder="e.g. ए आई" /></div>`;
}

// ---------------- 4. test image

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
      <span class="meta">The rejected ${kind} is deleted immediately.</span></div>`;
}

function renderTestImage() {
  const t = data.test?.image;
  const shots = data.script.scenes.flatMap((s) => s.shots || []);
  if (!t) return charCards() + waiting("Gemini is planning the shots; then the character sheets and one test image are drawn…");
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
    ${footer(`<span class="grow meta">Approving uses this image as the style reference and draws the other <b>${shots.length - 1}</b> images.</span>
      <button class="primary" id="approveTestImage" ${!t.file || busy() ? "disabled" : ""}>✅ Approve test image → draw the rest</button>`)}`;
}

// ---------------- 5/7/8. shot grid

function renderShot(sh, mode) {
  const clipReady = sh.clip_status === "done" && sh.clip;
  const showClip = mode !== "images" && clipReady;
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
        <div class="row"><b>Shot ${esc(sh.id)}</b>${isTest ? `<span class="badge done">approved test</span>` : ""}<span class="meta">${sh.duration}s</span>
          <span class="grow"></span>image ${st(sh.image_status)} ${mode !== "images" ? `clip ${st(sh.clip_status)}` : ""}</div>
        ${sh.error ? `<div class="err">${esc(sh.error)}</div>` : ""}
        <details><summary class="meta">Prompts & reject</summary>
          <label>Image prompt</label><textarea class="sh-img">${esc(sh.image_prompt_en)}</textarea>
          <label>Motion prompt</label><textarea class="sh-mot">${esc(sh.motion_prompt_en)}</textarea>
          <label>What's wrong? (optional - Gemini rewrites the prompt)</label><textarea class="sh-fb" placeholder="e.g. wrong time of day; character's shirt should be red"></textarea>
          <div class="row" style="margin-top:6px">
            <button class="small sh-redraw">✖ Reject image & redraw</button>
            ${mode !== "images" ? `<button class="small sh-reclip">✖ Reject clip & redo (~${money(sh.duration * SYS.veo_price_per_second)})</button>` : ""}
          </div>
          <div class="meta">Rejected files are deleted immediately.${mode !== "images" ? " Redrawing an image also deletes its clip." : ""}</div>
        </details>
      </div>
    </div>`;
}

function shotGrid(mode) {
  return data.script.scenes.map((s, i) => `
    <div class="card">
      <div class="scene-head"><span class="scene-num">दृश्य ${i + 1}</span><span class="meta">voice ${s.audio_duration?.toFixed(1)}s · ${(s.shots || []).length} shot(s)</span>
        <button class="small rerec" data-scene="${s.id}" ${busy() ? "disabled" : ""}>🎙️ Re-record voice</button>${sceneButtons(s)}</div>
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
    ${charCards()}
    ${prev}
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

function stillsSwitch() {
  return `<div class="card"><h3 style="margin-top:0">🆓 Free stills mode is on</h3>
    <div>AI video is switched off, so no more clips will be paid for. Your ${data.script.scenes.flatMap((s) => s.shots || []).length} approved images
      will each get a smooth zoom or pan, synced to the Hindi voice-over, and the video is assembled for review.</div>
    ${data.test?.video?.file ? `<div class="meta" style="margin-top:6px">The unused test video is deleted.</div>` : ""}
    <button class="primary" id="useStills" style="margin-top:10px" ${busy() ? "disabled" : ""}>🎞️ Build video free from the images</button></div>`;
}

function renderTestVideo() {
  if (SYS.stills_mode) return stillsSwitch();
  const t = data.test?.video;
  if (!t) return waiting("Veo is animating the test video…");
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
    ${footer(`<span class="grow meta">Approving makes the other <b>${Math.max(0, (c.clips_to_make || 1) - 1)}</b> clips: ≈ <b>${money(Math.max(0, (c.usd || 0) - (c.test_usd || 0)))}</b> at ${money(c.price_per_second || 0)}/s.</span>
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
    <div class="card"><h3 style="margin-top:0">Quality checks</h3><table class="checks">${checks}</table>
      <div class="meta">Saved to production/quality-checks.md</div></div>
    <details class="card" ${f.stale ? "open" : ""}><summary><b>✏️ Edit scenes / fix something</b> <span class="meta">- edit, add or remove a scene, re-record a voice or redraw ${SYS.stills_mode ? "an image" : "an image or clip"}, then re-assemble</span></summary>
      ${voiceSettings(false)}
      ${shotGrid(SYS.stills_mode ? "images" : "review")}
    </details>
    ${footer(`<button id="assembleBtn" ${busy() || data.script.scenes.some((s) => (s.shots || []).some((x) => x.image_status !== "done")) ? "disabled" : ""}>🧩 Re-assemble</button>
      <span class="grow meta">Approving writes the YouTube kit, then <b>deletes all intermediate images, ${SYS.stills_mode ? "" : "clips, "}audio and test files</b>.</span>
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
        <div><img src="${file(f.thumbnail_title || f.thumbnail)}" /><div class="row"><b>With title</b><span class="grow"></span>
          <a href="${file(f.thumbnail_title || f.thumbnail)}" download="thumbnail-title.jpg"><button class="small">⬇️ Download</button></a></div></div>
        <div><img src="${file(f.thumbnail)}" /><div class="row"><b>Without title</b><span class="grow"></span>
          <a href="${file(f.thumbnail)}" download="thumbnail.jpg"><button class="small">⬇️ Download</button></a></div></div>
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

// ------------------------------------------------------------------ event binding

function bind() {
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  const P = `/api/projects/${current}`;

  // research
  on("#approveResearch", () => act(() => api("POST", `${P}/research/approve`), "Gemini is writing the script…"));
  on("#reviseResearch", () => {
    const fb = $("#feedback").value.trim();
    if (!fb) return toast("Write what to research");
    act(() => api("POST", `${P}/research/revise`, { feedback: fb }), "Researching…");
  });
  on("#skipResearch", () => confirm("Skip web research? The script's facts will not be verified against sources.")
    && act(() => api("POST", `${P}/research/skip`), "Writing script without research…"));

  // script
  on("#saveScript", () => act(() => saveScript()));
  on("#addScene", () => {
    data.script = collectScript();
    data.script.scenes.push({ narration_hi: "", visual_en: "", characters: [], fact_ids: [] });
    render();
  });
  $$(".s-del").forEach((b) => (b.onclick = () => {
    data.script = collectScript();
    data.script.scenes.splice(+b.closest(".scene-edit").dataset.i, 1);
    render();
  }));
  on("#reviseBtn", async () => {
    const fb = $("#feedback").value.trim();
    if (!fb) return toast("Write what to change");
    await act(async () => { await saveScript(true); return api("POST", `${P}/script/revise`, { feedback: fb }); }, "Gemini is revising…");
  });
  on("#approveScript", () => act(async () => { await saveScript(true); return api("POST", `${P}/script/approve`); }, "Approved! Recording voice-over…"));

  // voice
  on("#saveSettings", () => act(saveSettings, "Settings saved"));
  on("#redoVoiceAll", () => {
    const v = $("#voiceSel").value, n = data.script.scenes.length;
    const later = data.stage !== "voice";
    if (!confirm(`Re-record the whole voice-over (${n} scenes) with the voice "${voiceName(v)}"?\n\nThe current voice files are replaced.`
      + (later ? " Images stay as they are; the video must be re-assembled afterwards." : ""))) return;
    act(async () => { await saveSettings(); return api("POST", `${P}/voice/all`); }, `Re-recording all scenes with ${v}…`);
  });
  const hear = async (btn, text) => {
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = "…";
    try {
      const r = await api("POST", "/api/voice-preview", { voice: $("#voiceSel").value, text });
      const a = $("#voicePrev"); a.style.display = "block"; a.src = r.url; a.play();
    } catch (e) { toast("⚠️ " + e.message); }
    btn.disabled = false; btn.textContent = label;
  };
  on("#hearSample", () => hear($("#hearSample")));
  on("#hearScript", () => {
    const sc = data.script.scenes[0];
    let t = (sc.spoken_text || sc.narration_hi).slice(0, 260);
    const cut = Math.max(t.lastIndexOf("।"), t.lastIndexOf("?"), t.lastIndexOf("!"), t.lastIndexOf("…"));
    if (cut > 80) t = t.slice(0, cut + 1);
    hear($("#hearScript"), t);
  });
  const vs = $("#voiceSel");
  if (vs) vs.addEventListener("change", () => {
    const rec = $("#recWith");
    if (rec) rec.innerHTML = voiceName(vs.value) === rec.dataset.rec ? `Current recordings: <b>${esc(rec.dataset.rec)}</b>`
      : `Current recordings: <b>${esc(rec.dataset.rec)}</b> → click <b>Re-record whole voice-over</b> to switch to <b>${esc(voiceName(vs.value))}</b>`;
  });
  const vc = $("#voiceCard");
  if (vc) { if (sessionStorage.getItem("voiceOpen") === current) vc.open = true;
    vc.addEventListener("toggle", () => sessionStorage.setItem("voiceOpen", vc.open ? current : "")); }
  $$(".rerec").forEach((b) => (b.onclick = () => act(async () => { await saveSettings(); return api("POST", `${P}/voice/scene/${b.dataset.scene}`); }, "Re-recording…")));
  on("#backScript", () => confirm("Go back to the script? The voice-over will be deleted and re-recorded after you approve again.")
    && act(() => api("POST", `${P}/back-to-script`)));
  on("#approveVoice", () => act(async () => { await saveSettings(); return api("POST", `${P}/voice/approve`); }, "Planning shots & drawing the test image…"));
  const pr = $("#pronRows");
  if (pr) pr.addEventListener("input", () => {
    const rows = $$(".pron-row", pr);
    if ($(".p-a", rows[rows.length - 1]).value) pr.insertAdjacentHTML("beforeend", pronRow("", ""));
  });

  // test image / test video
  on("#rejectTest", () => {
    const body = { feedback: $("#tFeedback").value.trim(), prompt: $("#tPrompt").value.trim() };
    const kind = data.stage === "test_image" ? "test-image" : "test-video";
    if (kind === "test-video" && !confirm(`Delete this test video and make a new one (~${money(data.cost?.test_usd || 0)})?`)) return;
    act(() => api("POST", `${P}/${kind}/reject`, body), "Rejected & deleted. Regenerating…");
  });
  on("#approveTestImage", () => act(() => api("POST", `${P}/test-image/approve`), "Drawing the remaining images…"));
  on("#approveTestVideo", () => {
    const c = data.cost || {};
    if (!confirm(`Generate the remaining Veo clips (≈ ${money(Math.max(0, c.usd - c.test_usd))})?`)) return;
    act(() => api("POST", `${P}/test-video/approve`), "Veo is animating all clips…");
  });

  on("#useStills", () => act(() => api("POST", `${P}/use-stills`), "Building the video free from your images…"));

  bindSceneEditor();
  bindCast();
  on("#titlePrev", async () => {
    const b = $("#titlePrev");
    b.disabled = true; b.textContent = "Rendering…";
    try {
      const r = await api("POST", `${P}/title-card/preview`, { text: $("#titleText").value.trim() });
      const v = $("#titleVid"); v.style.display = "block"; v.src = r.url; v.play();
      toast(`Font: ${r.font}`);
    } catch (e) { toast("⚠️ " + e.message); }
    b.disabled = false; b.textContent = "▶ Preview title";
  });
  ["#titleCard", "#titleText"].forEach((s) => { const el = $(s); if (el) el.addEventListener("change", () => saveSettings().then(() => toast("Saved - re-assemble to apply"))); });
  on("#makeSocial", () => act(() => api("POST", `${P}/social-thumbnails`), "Making Instagram & WhatsApp Status thumbnails…"));

  on("#redoThumb", () => {
    const t = $("#thumbText").value.trim();
    if (!t) return toast("Type the title text");
    act(() => api("POST", `${P}/thumbnail-title`, { text: t }), "Redrawing the titled thumbnail…");
  });

  on("#repickSounds", () => act(async () => { await saveSettings(); return api("POST", `${P}/sounds/redesign`); }, "Choosing new background sounds…"));
  $$("[data-sndsave]").forEach((b) => (b.onclick = () => {
    const box = b.closest(".snd-edit");
    const layers = $$(".snd-row", box).map((r) => ({ id: $("select", r).value, volume: parseFloat($("input", r).value) }))
      .filter((l) => l.id);
    act(() => api("PUT", `${P}/scenes/${b.dataset.sndsave}/sound`, { layers }), "Scene sounds saved - re-assemble to hear them");
  }));

  // images / clips / review
  on("#previewBtn", () => act(() => api("POST", `${P}/preview`), "Building free preview…"));
  on("#approveImages", () => act(() => api("POST", `${P}/images/approve`), "Making the test video…"));
  on("#retryImgs", () => act(() => api("POST", `${P}/images/retry-failed`), "Retrying…"));
  on("#makePending", () => act(() => api("POST", `${P}/clips/make-pending`), "Making missing clips…"));
  on("#assembleBtn", () => act(async () => { if ($("#voiceSel")) await saveSettings(); return api("POST", `${P}/assemble`); }, "Assembling…"));
  on("#approveFinal", () => confirm("Approve the final video?\n\nThe YouTube kit is written, then all intermediate images, clips, voice files and test files are DELETED. This cannot be undone.")
    && act(() => api("POST", `${P}/final/approve`), "Approved! Writing YouTube kit & cleaning up…"));

  $$(".shot").forEach((el) => {
    const id = el.dataset.shot;
    const prompts = () => ({ image_prompt_en: $(".sh-img", el).value, motion_prompt_en: $(".sh-mot", el).value });
    $(".sh-img", el).onchange = () => api("PATCH", `${P}/shots/${id}`, prompts()).then(() => toast("Prompt saved"));
    $(".sh-mot", el).onchange = () => api("PATCH", `${P}/shots/${id}`, prompts()).then(() => toast("Prompt saved"));
    const fb = () => $(".sh-fb", el).value.trim();
    const rd = $(".sh-redraw", el);
    if (rd) rd.onclick = () => confirm(`Reject and delete the image of shot ${id}${data.stage !== "images" ? " (and its clip)" : ""}, then redraw?`)
      && act(() => api("POST", `${P}/shots/${id}/image/reject`, { feedback: fb(), prompt: $(".sh-img", el).value }), `Deleted. Redrawing ${id}…`);
    const rc = $(".sh-reclip", el);
    if (rc) rc.onclick = () => confirm(`Reject and delete the clip of shot ${id}, then make a new one?`)
      && act(() => api("POST", `${P}/shots/${id}/clip/reject`, { feedback: fb(), prompt: $(".sh-mot", el).value }), `Deleted. Animating ${id}…`);
  });

  $$("textarea[data-max]").forEach((t) => (t.oninput = () => {
    const n = [...t.value].length, c = $(`.counter[data-for="${t.id}"]`);
    if (c) { c.textContent = `${n} / ${t.dataset.max}`; c.style.color = n > +t.dataset.max ? "var(--bad)" : ""; }
  }));
  $$("[data-copy]").forEach((b) => (b.onclick = () => {
    navigator.clipboard.writeText($("#" + b.dataset.copy).value);
    toast("Copied");
  }));
}

async function saveSettings() {
  if (!$("#voiceSel")) return;
  const pron = {};
  $$(".pron-row").forEach((r) => {
    const a = $(".p-a", r).value.trim();
    const b = $(".p-b", r).value.trim();
    if (a && b) pron[a] = b;
  });
  return api("PATCH", `/api/projects/${current}/settings`, {
    voice: $("#voiceSel").value,
    pronunciations: pron,
    music_volume: parseFloat($("#musicVol").value),
    ambience_volume: parseFloat($("#ambVol").value),
    sfx_volume: parseFloat($("#sfxVol")?.value ?? 1),
    title_card: $("#titleCard") ? $("#titleCard").checked : undefined,
    title_card_text: $("#titleText") ? $("#titleText").value.trim() : undefined,
    burn_subtitles: $("#burnSel").value === "true",
  });
}

// ------------------------------------------------------------------ boot

(async function boot() {
  await loadSystem();
  await loadSounds();
  await loadChannels();
  $("#newBtn").onclick = showNew;
  const p = new URLSearchParams(location.search).get("p");
  if (p) openProject(p);
  else showNew();
  setInterval(loadSidebar, 20000);
})();

// ------------------------------------------------------------------ Video Assistant (chat panel)

let asSig = "";
let pendingFiles = [];   // [{id, name, mime, path}] uploaded, waiting to be sent
let asBusy = false;

function renderAssistant(force = false) {
  if (!data) return;
  const log = data.assistant || [];
  const sig = JSON.stringify([log.length, log.map((m) => (m.proposals || []).map((p) => p.status)), asBusy, data.job?.state, bhimState]);
  if (!force && sig === asSig) return;
  asSig = sig;
  const box = $("#asLog");
  const ups = Object.fromEntries((data.uploads || []).map((u) => [u.id, u]));
  const thumbs = (ids) => (ids || []).map((id) => ups[id]).filter(Boolean).map((u) => u.mime.startsWith("image/")
    ? `<img src="${file(u.path)}" title="${esc(u.name)}">` : `<span class="chip">📎 ${esc(u.name)}</span>`).join("");
  box.innerHTML = (log.length ? "" : `<div class="msg-a">नमस्ते! I'm your Video Assistant. Tell me what to change in this project:
voice, pronunciations, length, audience, requirements, script scenes, visual style, characters or any shot.
Attach an image (style or character reference, or a replacement image), audio (background music) or a PDF/text file (reference material).

Anything that costs money, deletes files or approves a step shows up as a button for you to confirm.

Things I can't do myself (new or edited images, music, a custom intro, research, captions, documents…) I hand to 🧠 BHIM, who reports back here.</div>`)
    + log.map((m) => m.from === "bhim" ? bhimMsg(m) : m.role === "user"
      ? `<div class="msg-u">${esc(m.text)}${m.uploads?.length ? `<div class="msg-thumbs">${thumbs(m.uploads)}</div>` : ""}</div>`
      : `<div class="msg-a">${esc(m.text || "Done.")}
          ${m.applied?.length ? `<ul>${m.applied.map((a) => `<li>✓ ${esc(a)}</li>`).join("")}</ul>` : ""}
          ${(m.proposals || []).map((p) => `<div class="proposal ${p.status}">
            <div><b>${esc(p.label)}</b>${p.args?.shot_id ? ` · shot ${esc(p.args.shot_id)}` : ""}${p.args?.scene_id ? ` · scene ${esc(p.args.scene_id)}` : ""}</div>
            ${p.reason || p.args?.feedback ? `<div class="meta">${esc(p.reason || "")}${p.args?.feedback ? ` - “${esc(p.args.feedback)}”` : ""}</div>` : ""}
            ${p.status === "pending" ? `<div class="row"><button class="small primary" data-pconfirm="${p.id}">✓ Do it</button>
              <button class="small" data-pdismiss="${p.id}">Dismiss</button></div>` : `<div class="meta">${p.status === "done" ? "✓ done" : "dismissed"}</div>`}
          </div>`).join("")}</div>`).join("")
    + (asBusy ? `<div class="msg-a typing">Thinking…</div>` : "");
  box.scrollTop = box.scrollHeight;
  renderBhimStrip();
  $$("[data-pconfirm]", box).forEach((b) => (b.onclick = () => decide(b.dataset.pconfirm, "confirm")));
  $$("[data-pdismiss]", box).forEach((b) => (b.onclick = () => decide(b.dataset.pdismiss, "dismiss")));
  renderPendingFiles();
}

function renderPendingFiles() {
  $("#asFiles").innerHTML = pendingFiles.map((f, i) => `<span class="chip">📎 ${esc(f.name)} <a href="#" data-unfile="${i}">✕</a></span>`).join("");
  $$("[data-unfile]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); pendingFiles.splice(+a.dataset.unfile, 1); renderPendingFiles(); }));
}

async function decide(pid, decision) {
  const p = (data.assistant || []).flatMap((m) => m.proposals || []).find((x) => x.id === pid);
  if (decision === "confirm" && p && ["approve_final", "back_to_script"].includes(p.action)
      && !confirm(p.action === "approve_final"
        ? "Approve the final video? All intermediate images, clips, voice and test files will be DELETED."
        : "Go back to the script? The voice-over will be deleted.")) return;
  await act(() => api("POST", `/api/projects/${current}/assistant/proposals/${pid}/${decision}`),
    decision === "confirm" ? "Done - running it now…" : "Dismissed");
  renderAssistant(true);
}

function readAsDataURL(f) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(f); });
}

async function attachFiles(files) {
  for (const f of files) {
    if (f.size > 20 * 1024 * 1024) { toast(`⚠️ ${f.name} is over 20 MB`); continue; }
    try {
      $("#asHint").textContent = `Uploading ${f.name}…`;
      const u = await api("POST", `/api/projects/${current}/assistant/upload`,
        { name: f.name, mime: f.type || "application/octet-stream", data: await readAsDataURL(f) });
      pendingFiles.push(u);
    } catch (e) { toast("⚠️ " + e.message); }
  }
  $("#asHint").textContent = "Enter to send · Shift+Enter for a new line";
  renderPendingFiles();
}

async function sendAssistant() {
  const text = $("#asText").value.trim();
  if ((!text && !pendingFiles.length) || asBusy || !current) return;
  const ids = pendingFiles.map((f) => f.id);
  // show the message right away
  data.assistant = [...(data.assistant || []), { role: "user", text, uploads: ids }];
  $("#asText").value = "";
  pendingFiles = [];
  asBusy = true;
  renderAssistant(true);
  try {
    await api("POST", `/api/projects/${current}/assistant`, { message: text, upload_ids: ids });
  } catch (e) {
    toast("⚠️ " + e.message);
  }
  asBusy = false;
  await refresh(true);
  renderAssistant(true);
}

(function bindAssistant() {
  const setOpen = (open) => { document.body.classList.toggle("as-open", open); localStorage.setItem("asOpen", open ? "1" : ""); };
  setOpen(localStorage.getItem("asOpen") !== "");
  $("#asOpen").onclick = () => setOpen(true);
  $("#asClose").onclick = () => setOpen(false);
  $("#asSend").onclick = sendAssistant;
  $("#asText").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendAssistant(); }
  });
  $("#asFile").onchange = (e) => { attachFiles([...e.target.files]); e.target.value = ""; };
  // paste or drop files straight into the panel
  $("#asText").addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) { e.preventDefault(); attachFiles(files); }
  });
  const panel = $("#assistant");
  panel.addEventListener("dragover", (e) => e.preventDefault());
  panel.addEventListener("drop", (e) => { e.preventDefault(); attachFiles([...e.dataTransfer.files]); });
})();

// ------------------------------------------------------------------ intro & ending videos

const KIND_LABEL = { intro: "Intro video", outro: "Ending video" };

async function uploadVideo(path, fileObj, extra = {}) {
  const fd = new FormData();
  fd.append("file", fileObj);
  for (const [k, v] of Object.entries(extra)) fd.append(k, v);
  toast(`Uploading ${fileObj.name}…`);
  const res = await fetch(path, { method: "POST", body: fd });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(json.detail || res.statusText);
  return json;
}

const secs = (i) => i ? `${esc(i.name)} · ${i.seconds ?? "?"}s · ${i.size_mb} MB` : "";

async function loadDefaultBumpers() {
  const box = $("#defaultBumpers");
  if (!box) return;
  const b = await api("GET", "/api/branding");
  box.innerHTML = `<div class="meta">Used for every new video, so you don't have to upload them each time. Each video can still pick its own or none.</div>
    <div class="bumpers">${["intro", "outro"].map((k) => `
      <div class="bumper"><b>${KIND_LABEL[k]}</b>
        ${b[k] ? `<video controls preload="metadata" src="${esc(b[k].url)}?v=${Date.now() % 1e6}"></video><div class="meta">${secs(b[k])}</div>` : `<div class="empty-sm">No default yet</div>`}
        <div class="row"><label class="btnlike">${b[k] ? "Replace" : "Upload"}<input type="file" accept="video/*" hidden data-defup="${k}"></label>
          ${b[k] ? `<button class="small danger" data-defdel="${k}">Remove</button>` : ""}</div>
      </div>`).join("")}</div>`;
  $$("[data-defup]", box).forEach((inp) => (inp.onchange = async () => {
    try { await uploadVideo(`/api/branding/${inp.dataset.defup}`, inp.files[0]); toast("Default saved"); }
    catch (e) { toast("⚠️ " + e.message); }
    loadDefaultBumpers();
  }));
  $$("[data-defdel]", box).forEach((b2) => (b2.onclick = async () => {
    if (!confirm("Remove this default video?")) return;
    await api("DELETE", `/api/branding/${b2.dataset.defdel}`); loadDefaultBumpers();
  }));
}

function bumperCard() {
  const b = data.branding;
  if (!b) return "";
  const summary = ["intro", "outro"].map((k) => b[k].used ? `${KIND_LABEL[k].split(" ")[0]}: ${esc(b[k].used.name)} (${b[k].used.seconds}s)` : `${KIND_LABEL[k].split(" ")[0]}: none`).join(" · ");
  const col = (k) => {
    const x = b[k];
    const opts = [["default", `Use my default${x.default ? ` (${esc(x.default.name)}, ${x.default.seconds}s)` : " - none set yet"}`],
      ["custom", `This video's own upload${x.custom ? ` (${esc(x.custom.name)})` : ""}`], ["none", "None"]];
    if (k === "outro") opts.splice(2, 0, ["same_as_intro", "Same as the intro"]);
    if (x.channel) opts.unshift(["channel", `📺 ${esc(x.channel.name)}'s ${k === "intro" ? "intro" : "ending"}${x.channel.url ? ` (${x.channel.seconds}s)` : " - none uploaded"}`]);
    const preview = x.mode === "custom" && x.custom ? x.custom.url : x.mode === "default" && x.default ? x.default.url
      : x.mode === "channel" && x.channel?.url ? x.channel.url : "";
    return `<div class="bumper"><b>${KIND_LABEL[k]}</b>
      <select data-bmode="${k}">${opts.map(([v, l]) => `<option value="${v}" ${x.mode === v ? "selected" : ""}>${l}</option>`).join("")}</select>
      ${preview ? `<video controls preload="metadata" src="${esc(preview)}"></video>` : ""}
      <div class="row"><label class="btnlike">⬆️ Upload ${k === "intro" ? "intro" : "ending"}<input type="file" accept="video/*" hidden data-bup="${k}"></label>
        <label class="inline"><input type="checkbox" data-bdef="${k}"> also make it my default</label></div>
      ${x.custom && x.mode === "custom" ? `<button class="small" data-bmakedef="${k}">Save this upload as my default</button>` : ""}
    </div>`;
  };
  return `<details class="card" id="bumperCard">
    <summary><b>🎬 Intro & ending</b> <span class="meta">- ${summary}. The generated video plays between them.</span></summary>
    <div class="bumpers">${col("intro")}${col("outro")}</div>
    <div class="meta">Changes apply the next time the video is assembled${["review"].includes(data.stage) ? " - click Re-assemble" : ""}. Any size or shape is fitted to 16:9; videos without sound get silence.</div>
  </details>`;
}

function bindBumpers() {
  const P = `/api/projects/${current}`;
  const card = $("#bumperCard");
  if (!card) return;
  if (sessionStorage.getItem("bumperOpen") === current) card.open = true;
  card.addEventListener("toggle", () => sessionStorage.setItem("bumperOpen", card.open ? current : ""));
  $$("[data-bmode]", card).forEach((sel) => (sel.onchange = () => {
    if (sel.value === "custom" && !data.branding[sel.dataset.bmode].custom) toast("Now upload the video for this project");
    act(() => api("PATCH", `${P}/settings`, { [`${sel.dataset.bmode}_mode`]: sel.value }), "Saved");
  }));
  $$("[data-bup]", card).forEach((inp) => (inp.onchange = async () => {
    const k = inp.dataset.bup;
    const mk = $(`[data-bdef="${k}"]`, card).checked;
    await act(() => uploadVideo(`${P}/branding/${k}`, inp.files[0], { make_default: mk ? "true" : "false" }),
      mk ? "Uploaded and saved as your default" : "Uploaded for this video");
  }));
  $$("[data-bmakedef]", card).forEach((b) => (b.onclick = () =>
    act(() => api("POST", `${P}/branding/${b.dataset.bmakedef}/make-default`), "Saved as your default")));
}

// ------------------------------------------------------------------ downloads

function fmtSize(n) { return n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`; }

function downloadsCard() {
  return `<details class="card" id="dlCard"><summary><b>⬇️ Downloads</b> <span class="meta">- every file of this project, one by one or as a ZIP</span></summary>
    <div id="dlBody" class="meta">Loading…</div></details>`;
}

const FOLDER_LABEL = { publish: "Final video, subtitles, thumbnails & YouTube kit", research: "Research", script: "Script",
  audio: "Voice-over", images: "Images", video: "Video clips", production: "Scene plan & quality checks",
  branding: "Intro & ending", uploads: "Your uploads", project: "Project files" };

async function loadDownloads() {
  const body = $("#dlBody");
  if (!body) return;
  const groups = await api("GET", `/api/projects/${current}/files`);
  const order = ["publish", "research", "script", "audio", "images", "video", "production", "branding", "uploads", "project"];
  const keys = Object.keys(groups).sort((a, b) => (order.indexOf(a) + 99) % 99 - (order.indexOf(b) + 99) % 99);
  const zip = (f) => `/api/projects/${encodeURIComponent(current)}/download.zip${f ? `?folder=${encodeURIComponent(f)}` : ""}`;
  body.innerHTML = `<div class="row" style="margin:6px 0 10px"><a href="${zip()}"><button class="primary small">⬇️ Download everything (.zip)</button></a></div>`
    + keys.map((k) => `<div class="dl-group"><div class="row"><b>${esc(FOLDER_LABEL[k] || k)}</b><span class="meta">${groups[k].length} file(s)</span>
        <span class="grow"></span><a href="${zip(k)}"><button class="small">⬇️ ZIP</button></a></div>
        <div class="dl-files">${groups[k].map((f) => `<a href="${file(f.path)}" download="${esc(f.name)}">${esc(f.name)}</a> <span class="meta">${fmtSize(f.size)}</span>`).join("<br>")}</div></div>`).join("");
}

function bindDownloads() {
  const card = $("#dlCard");
  if (!card) return;
  if (sessionStorage.getItem("dlOpen") === current) { card.open = true; loadDownloads(); }
  card.addEventListener("toggle", () => {
    sessionStorage.setItem("dlOpen", card.open ? current : "");
    if (card.open) loadDownloads();
  });
}

async function removeProject() {
  const done = data.stage === "done";
  const name = data.script?.title_hi || data.topic;
  const msg = done
    ? `Delete "${name}" permanently?\n\nThe final video, both thumbnails, subtitles, YouTube kit, research and script will be removed from this computer. Download anything you need first.`
    : `Delete "${name}" and all its files? This cannot be undone.`;
  if (!confirm(msg)) return;
  try {
    await api("DELETE", "/api/projects/" + encodeURIComponent(current));
    toast("Deleted");
    current = null;
    showNew();
  } catch (e) { toast("⚠️ " + e.message); }
}

// ------------------------------------------------------------------ background sounds (per scene)

let SOUNDS = [];
async function loadSounds() {
  try { SOUNDS = (await api("GET", "/api/sounds")).catalog; } catch (e) { SOUNDS = []; }
}

const soundName = (id) => id.replace(/^builtin:/, "").replace(/^lib:/, "📁 ").replaceAll("_", " ");

function soundEditor(sc) {
  const snd = sc.sound;
  if (!snd) return "";
  const chips = snd.layers.length ? snd.layers.map((l) => `<span class="chip">${esc(soundName(l.id))}</span>`).join("") : `<span class="meta">no background sound</span>`;
  const row = (l) => `<div class="snd-row"><select><option value="">- none -</option>${SOUNDS.map((c) =>
      `<option value="${esc(c.id)}" ${l && l.id === c.id ? "selected" : ""}>${esc(soundName(c.id))} - ${esc(c.tags.slice(0, 40))}</option>`).join("")}</select>
      <input type="range" min="0.1" max="1" step="0.05" value="${l ? l.volume : 0.6}" title="level"></div>`;
  return `<details class="snd-edit"><summary>🔊 <i>${esc(snd.mood || "")}</i> ${chips}</summary>
    ${row(snd.layers[0])}${row(snd.layers[1])}${row(snd.layers[2])}
    <button class="small" data-sndsave="${sc.id}">💾 Save sounds</button>
    <span class="meta">Add your own files to <code>assets/sounds/</code> to choose them here.</span></details>`;
}

// ------------------------------------------------------------------ voice picker (grouped by genre → gender)

const GENDERS = [["female", "Female ♀"], ["male", "Male ♂"]];
const PER_GROUP = 6;

function voiceName(id) {
  const v = (SYS.voices || []).find((x) => x.id === id || x.id.toLowerCase() === String(id).toLowerCase());
  return v ? v.label.split("  (")[0] : id;
}

function voiceOptions(selected, genre) {
  const all = SYS.voices || [];
  const opt = (v) => `<option value="${esc(v.id)}" ${v.id === selected ? "selected" : ""}>${esc(v.label)}</option>`;
  const top = (g, gender) => all.filter((v) => v.hindi && v.gender === gender)
    .sort((a, b) => (b.fit?.[g] || 0) - (a.fit?.[g] || 0)).slice(0, PER_GROUP);
  const gl = Object.fromEntries(SYS.genres.map((g) => [g.id, g.label]));
  let html = "";
  const known = all.some((v) => v.id === selected);
  if (selected && !known) html += `<option value="${esc(selected)}" selected>${esc(selected)}</option>`;
  const order = [genre, ...SYS.genres.map((g) => g.id).filter((g) => g !== genre)].filter(Boolean);
  let first = true;
  for (const g of order) {
    for (const [gender, gname] of GENDERS) {
      const list = top(g, gender);
      if (!list.length) continue;
      html += `<optgroup label="${first ? "⭐ " : ""}${esc(gl[g] || g)} · ${gname}">${list.map(opt).join("")}</optgroup>`;
    }
    first = false;
  }
  const hindi = all.filter((v) => v.hindi);
  for (const [gender, gname] of [...GENDERS, ["neutral", "Neutral ⚪"]]) {
    const list = hindi.filter((v) => v.gender === gender);
    if (list.length) html += `<optgroup label="All Hindi voices · ${gname} (${list.length})">${list.map(opt).join("")}</optgroup>`;
  }
  const classic = all.filter((v) => !v.hindi);
  if (classic.length) html += `<optgroup label="Classic Gemini voices (multilingual)">${classic.map(opt).join("")}</optgroup>`;
  // the selected voice must be marked only once
  return html.replace(/ selected>/g, (m, i, str) => (str.indexOf(" selected>") === i ? m : ">"));
}

// ------------------------------------------------------------------ channels on the new-video form

let CHANNELS = [];
async function loadChannels() {
  try { CHANNELS = await api("GET", "/api/channels"); } catch (e) { CHANNELS = []; }
  return CHANNELS;
}

async function loadChannelPicker(onChange) {
  await loadChannels();
  const sel = $("#nChannel");
  if (!sel) return;
  sel.innerHTML = `<option value="">No channel - write for a broad general audience</option>`
    + CHANNELS.map((c) => `<option value="${esc(c.id)}">📺 ${esc(c.name)}${c.handle ? " · " + esc(c.handle) : ""}</option>`).join("");
  const last = localStorage.getItem("lastChannel");
  if (last && CHANNELS.some((c) => c.id === last)) sel.value = last;
  const apply = () => {
    const c = CHANNELS.find((x) => x.id === sel.value);
    localStorage.setItem("lastChannel", sel.value);
    if (!c) {
      $("#channelInfo").innerHTML = "No channel: the script, title and thumbnail are written for anyone interested in the topic.";
      return;
    }
    // channel defaults fill the form (you can still change any of them)
    const pill = $(`.genre[data-genre="${c.genre}"]`);
    if (pill) pill.click();
    if (c.language_style) $("#nStyle").value = c.language_style;
    if (c.duration_min) $("#nDur").value = c.duration_min;
    if (c.audience) $("#nAud").value = c.audience;
    if (c.voice) $("#nVoice").innerHTML = voiceOptions(c.voice, c.genre);
    const tick = (x) => (x ? "✓" : "✗");
    $("#channelInfo").innerHTML = `<div class="card" style="margin:6px 0 0;padding:10px 12px">
      ${c.logo ? `<img src="${esc(c.logo.url)}" style="height:34px;border-radius:6px;vertical-align:middle;margin-right:8px">` : ""}
      <b>${esc(c.name)}</b> - ${esc((c.about || "").slice(0, 160))}<br>
      Audience: ${esc(c.audience || "-")} · Tone: ${esc((c.tone || "-").slice(0, 80))}<br>
      Intro ${tick(c.intro)} · Ending ${tick(c.outro)} · Voice: ${esc(c.voice ? voiceName(c.voice) : "genre default")}
      <div class="meta">Every AI step (research, script, images, title, thumbnail) is told who this channel's viewers are.</div></div>`;
    onChange && onChange();
  };
  sel.onchange = apply;
  apply();
}

// ------------------------------------------------------------------ Instagram / WhatsApp Status thumbnails

function socialThumbs(f) {
  const items = Object.values(f.social || {});
  if (!items.length) {
    return `<div class="row" style="margin:6px 0 12px"><button class="small" id="makeSocial" ${busy() ? "disabled" : ""}>📱 Make Instagram & WhatsApp Status versions</button>
      <span class="meta">Instagram post 1080×1350 and Status/Story 1080×1920, with and without the title.</span></div>`;
  }
  const one = (s, u, kind) => `<div><img src="${file(u)}" /><div class="row"><span class="meta">${kind}</span><span class="grow"></span>
      <a href="${file(u)}" download="${u.split("/").pop().split("?")[0]}"><button class="small">⬇️</button></a></div></div>`;
  return `<h3>📱 For Instagram & WhatsApp Status</h3>
    <div class="social-thumbs">${items.map((s) => `<div class="social-set"><b>${esc(s.label)}</b> <span class="meta">${esc(s.size)}${s.title_ok === false ? " · ⚠️ check title spelling" : ""}</span>
      <div class="social-pair">${one(s, s.title, "With title")}${one(s, s.plain, "Without title")}</div></div>`).join("")}</div>
    <div class="meta" style="margin-bottom:10px">Ready to post as-is. Text and faces are kept away from the top and bottom, where the apps show their buttons. All files are in publish/social/.</div>`;
}

// ------------------------------------------------------------------ scene editor (after the script is approved)

const SCENE_EDIT_STAGES = ["voice", "images", "clips", "review"];

function sceneButtons(s) {
  if (!SCENE_EDIT_STAGES.includes(data.stage)) return "";
  const dis = busy() ? "disabled" : "";
  return `<button class="small sc-edit" data-scene="${s.id}" ${dis}>✏️ Edit</button>
    <button class="small sc-add" data-scene="${s.id}" ${dis} title="Add a new scene after this one">＋ Scene after</button>
    <button class="small danger sc-del" data-scene="${s.id}" ${dis || (data.script.scenes.length <= 1 ? "disabled" : "")}>🗑️ Remove</button>`;
}

function sceneEditor(s) {
  if (!SCENE_EDIT_STAGES.includes(data.stage)) return "";
  const later = data.stage !== "voice";
  return `
    <div class="sc-box" data-edit="${s.id}" hidden>
      <label>Narration, dialogue & sound effects</label>${beatsEditor(s)}
      <label>Visual (English, for the image AI)</label><textarea class="sc-vis">${esc(s.visual_en || "")}</textarea>
      ${later ? `<label class="inline"><input type="checkbox" class="sc-redraw"> Also redraw this scene's images <span class="meta">(automatic when the visual changes)</span></label>` : ""}
      <div class="row" style="margin-top:8px"><button class="small primary sc-save" data-scene="${s.id}">💾 Save & update scene</button>
        <button class="small sc-cancel">Cancel</button>
        <span class="meta">Changed lines or effects → this scene's voice-over is re-recorded. ${later ? "Other scenes are untouched. Re-assemble afterwards." : ""}</span></div>
    </div>
    <div class="sc-box" data-new="${s.id}" hidden>
      <b>New scene after this one</b>
      <label>Narration, dialogue & sound effects</label>${beatsEditor({ beats: [{ kind: "line", speaker: "narrator", text_hi: "", emotion: "" }] })}
      <label>Visual (English)</label><textarea class="sc-vis" placeholder="What should be on screen"></textarea>
      <div class="row" style="margin-top:8px"><button class="small primary sc-create" data-scene="${s.id}">＋ Add scene</button>
        <button class="small sc-cancel">Cancel</button>
        <span class="meta">Its voice is recorded${later ? ", then its shots are planned and its images drawn" : ""}.</span></div>
    </div>`;
}

function bindSceneEditor() {
  const P = `/api/projects/${current}`;
  const box = (attr, id) => $(`[data-${attr}="${id}"]`);
  $$(".sc-edit").forEach((b) => (b.onclick = () => { const x = box("edit", b.dataset.scene); x.hidden = !x.hidden; }));
  $$(".sc-add").forEach((b) => (b.onclick = () => { const x = box("new", b.dataset.scene); x.hidden = !x.hidden; }));
  $$(".sc-cancel").forEach((b) => (b.onclick = () => (b.closest(".sc-box").hidden = true)));
  $$(".sc-save").forEach((b) => (b.onclick = () => {
    const x = b.closest(".sc-box");
    const beats = collectBeats($(".beats", x));
    const body = { beats, space: $(".b-space", x)?.value, visual_en: $(".sc-vis", x).value, redraw_images: !!$(".sc-redraw", x)?.checked };
    if (!beats.some((z) => z.kind === "line")) return toast("A scene needs at least one spoken line - use Remove instead");
    act(() => api("PUT", `${P}/scenes/${b.dataset.scene}`, body), "Updating the scene…");
  }));
  $$(".sc-create").forEach((b) => (b.onclick = () => {
    const x = b.closest(".sc-box");
    const beats = collectBeats($(".beats", x));
    const body = { after_id: +b.dataset.scene, beats, space: $(".b-space", x)?.value, visual_en: $(".sc-vis", x).value };
    if (!beats.some((z) => z.kind === "line")) return toast("Write at least one spoken line for the new scene");
    act(() => api("POST", `${P}/scenes`, body), "Adding the scene…");
  }));
  $$(".sc-del").forEach((b) => (b.onclick = () => {
    const n = data.script.scenes.findIndex((s) => String(s.id) === b.dataset.scene) + 1;
    if (!confirm(`Remove scene ${n}?\n\nIts voice-over, images${SYS.stills_mode ? "" : " and clips"} are deleted immediately. You'll need to re-assemble the video.`)) return;
    act(() => api("DELETE", `${P}/scenes/${b.dataset.scene}`), "Scene removed");
  }));
}

// ------------------------------------------------------------------ BHIM in the Video Assistant panel

let bhimState = "";
let bhimTimer = null;

function bhimMsg(m) {
  if (m.role === "user") {
    return `<div class="msg-a msg-bhim"><div class="meta">🧠 BHIM asked the assistant</div>${esc(m.text)}</div>`;
  }
  const url = (p) => `/bhim-files/${m.bhim_session}/files/${p.split("/").map(encodeURIComponent).join("/")}`;
  const files = (m.files || []).map((p) => /\.(png|jpe?g|webp|gif)$/i.test(p)
    ? `<a href="${url(p)}" target="_blank"><img src="${url(p)}" title="${esc(p)}"></a>`
    : `<a class="chip" href="${url(p)}" download>📎 ${esc(p.split("/").pop())}</a>`).join("");
  return `<div class="msg-a msg-bhim"><div class="meta">🧠 BHIM${m.kind === "plan" ? " - plan" : m.kind === "error" ? " - problem" : ""}</div>${esc(m.text)}
    ${files ? `<div class="msg-thumbs">${files}</div>` : ""}</div>`;
}

function renderBhimStrip() {
  const el = $("#asBhim");
  const sid = data?.bhim_session;
  if (!el) return;
  el.hidden = !sid;
  if (!sid) return;
  const working = ["planning", "running", "delivering"].includes(bhimState);
  el.innerHTML = `🧠 ${working ? "<b>BHIM is working on it…</b>" : "Linked BHIM chat"}
    <a href="#dashboard" id="openBhim">Open BHIM chat ›</a>`;
  $("#openBhim").onclick = () => { if (window.openBhimChat) window.openBhimChat(sid); };
}

async function pollBhim() {
  clearTimeout(bhimTimer);
  const sid = data?.bhim_session;
  if (sid && current) {
    try {
      const s = await api("GET", `/api/bhim/sessions/${sid}`);
      const st = s.turn?.state || "idle";
      if (st !== bhimState) { bhimState = st; await refresh(true); }
    } catch (e) { /* chat may be gone */ }
  }
  const working = ["planning", "running", "delivering"].includes(bhimState);
  bhimTimer = setTimeout(pollBhim, working ? 2500 : 10000);
}
setTimeout(pollBhim, 1500);

// ------------------------------------------------------------------ beats: narrator ⇄ characters + sound effects

const NARR = "narrator";
const chars = () => data?.script?.characters || [];
const beatsOf = (s) => (s.beats && s.beats.length ? s.beats
  : [{ kind: "line", speaker: NARR, text_hi: s.narration_hi || "", emotion: "" }]);
const speakerName = (id) => (id === NARR ? "कथावाचक" : (chars().find((c) => c.id === id) || {}).name || id);

function beatRow(b) {
  const isFx = b.kind === "sfx";
  const opts = [[NARR, "🎙️ Narrator"], ...chars().map((c) => [c.id, `🎭 ${c.name}`]), ["__sfx", "🔊 Sound effect"]];
  const sel = `<select class="b-sp">${opts.map(([v, l]) => `<option value="${esc(v)}" ${(isFx ? "__sfx" : b.speaker) === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const tools = `<span class="b-tools"><button type="button" class="small b-up" title="Move up">↑</button><button type="button" class="small b-down" title="Move down">↓</button><button type="button" class="small b-del" title="Remove">✕</button></span>`;
  if (isFx) {
    const r = b.resolved || {};
    const st = r.missing ? `<span class="badge failed" title="No clean match in your library or the free libraries - try other words, or put a file in assets/sfx/">not found</span>`
      : r.path ? `<span class="badge done" title="${esc(r.title || "")} · ${esc(r.licence || "")}">✓ ${esc(r.source || "found")}</span>` : "";
    return `<div class="beat sfx" data-res='${esc(JSON.stringify(b.resolved || null))}'>${sel}
      <input class="b-snd grow" value="${esc(b.sound_en || "")}" placeholder="English, e.g. close thunder crack with rumble" />
      <label class="meta" title="How loud">vol <input type="range" class="b-vol" min="0.1" max="1" step="0.05" value="${b.volume ?? 0.7}"></label>
      <label class="meta" title="Seconds it plays alone before the next line (0 = under the next line)">hold <input type="number" class="b-pause" min="0" max="4" step="0.25" value="${b.pause ?? 0}">s</label>
      ${st}${tools}</div>`;
  }
  const list = b.speaker === NARR ? (SYS.dialogue?.narrator_emotions || []) : (SYS.dialogue?.emotions || []);
  const em = list.map((e) => `<option ${b.emotion === e ? "selected" : ""}>${e}</option>`).join("");
  return `<div class="beat line ${b.speaker === NARR ? "narr" : "char"}">${sel}
    <select class="b-em" title="Delivery"><option value="">natural</option>${em}</select>
    <textarea class="hi b-text" rows="2" placeholder="Hindi, exactly as spoken">${esc(b.text_hi || "")}</textarea>${tools}</div>`;
}

function spaceSelect(s) {
  const names = { none: "no reverb", outdoor: "outdoors", small_room: "small room", hall: "big hall", temple: "temple", cave: "cave" };
  return `<label class="meta" title="Where the characters are: their voices get this room's echo (the narrator stays dry)">🏛️ Space
    <select class="b-space">${(SYS.dialogue?.spaces || ["none"]).map((x) => `<option value="${x}" ${(s.space || "none") === x ? "selected" : ""}>${names[x] || x}</option>`).join("")}</select></label>`;
}

function beatsEditor(s) {
  return `<div class="beats-wrap"><div class="row" style="justify-content:flex-end">${spaceSelect(s)}</div><div class="beats">${beatsOf(s).map(beatRow).join("")}</div>
    <div class="row" style="gap:6px;margin-top:4px"><button type="button" class="small b-add-line">＋ Line</button>
      <button type="button" class="small b-add-sfx">＋ Sound effect</button>
      <span class="meta">Characters speak in their own cast voice; the narrator takes over again on the next narrator line.</span></div></div>`;
}

function collectBeats(box) {
  return $$(".beat", box).map((el) => {
    const sp = $(".b-sp", el).value;
    if (sp === "__sfx") {
      const res = JSON.parse(el.dataset.res || "null");
      return { kind: "sfx", sound_en: $(".b-snd", el).value.trim(), volume: +$(".b-vol", el).value,
        pause: +$(".b-pause", el).value || 0, ...(res ? { resolved: res } : {}) };
    }
    return { kind: "line", speaker: sp, text_hi: $(".b-text", el).value.trim(), emotion: $(".b-em", el).value };
  }).filter((b) => (b.kind === "sfx" ? b.sound_en : b.text_hi));
}

document.addEventListener("click", (e) => {
  const wrap = e.target.closest(".beats-wrap");
  if (!wrap) return;
  const row = e.target.closest(".beat");
  const list = $(".beats", wrap);
  if (e.target.classList.contains("b-add-line")) list.insertAdjacentHTML("beforeend", beatRow({ kind: "line", speaker: NARR, text_hi: "", emotion: "" }));
  else if (e.target.classList.contains("b-add-sfx")) list.insertAdjacentHTML("beforeend", beatRow({ kind: "sfx", sound_en: "", volume: 0.7, pause: 0 }));
  else if (row && e.target.classList.contains("b-del")) row.remove();
  else if (row && e.target.classList.contains("b-up") && row.previousElementSibling) row.parentNode.insertBefore(row, row.previousElementSibling);
  else if (row && e.target.classList.contains("b-down") && row.nextElementSibling) row.parentNode.insertBefore(row.nextElementSibling, row);
});
document.addEventListener("change", (e) => {
  if (!e.target.classList.contains("b-sp")) return;
  const row = e.target.closest(".beat");
  const toFx = e.target.value === "__sfx";
  const text = $(".b-text", row)?.value || "";
  if (toFx === row.classList.contains("sfx")) {   // speaker changed: refresh the delivery list for them
    row.outerHTML = beatRow({ kind: "line", speaker: e.target.value, text_hi: text, emotion: $(".b-em", row).value });
    return;
  }
  row.outerHTML = beatRow(toFx ? { kind: "sfx", sound_en: "", volume: 0.7, pause: 0 }
    : { kind: "line", speaker: e.target.value, text_hi: text, emotion: "" });
});

function beatsView(s, small) {
  const tl = Object.fromEntries((s.timeline || []).map((e) => [e.i, e]));
  return `<div class="beats-view ${small ? "small-hi" : ""}">${beatsOf(s).map((b, i) => {
    const t = tl[i] ? `<span class="meta">${tl[i].start.toFixed(1)}s</span> ` : "";
    if (b.kind === "sfx") {
      const r = b.resolved || {};
      return `<div class="bv sfx">${t}🔊 <i>${esc(b.sound_en)}</i> ${r.missing ? `<span class="badge failed">not found - skipped</span>` : ""}</div>`;
    }
    return `<div class="bv ${b.speaker === NARR ? "narr" : "char"}">${t}<b>${esc(speakerName(b.speaker))}</b>${b.emotion ? ` <span class="meta">(${esc(b.emotion)})</span>` : ""}: <span class="hi">${esc(b.text_hi)}</span></div>`;
  }).join("")}</div>`;
}

// ------------------------------------------------------------------ voice casting

function castCard() {
  const sc = data.script;
  if (!sc) return "";
  const speaking = new Set(sc.scenes.flatMap((s) => beatsOf(s).filter((b) => b.kind === "line").map((b) => b.speaker)));
  const cs = chars().filter((c) => speaking.has(c.id));
  if (!cs.length) return "";
  const recorded = sc.scenes.some((s) => s.audio);
  const rows = cs.map((c) => {
    const n = sc.scenes.filter((s) => beatsOf(s).some((b) => b.speaker === c.id)).length;
    return `<div class="cast-row" data-cid="${esc(c.id)}"><b>🎭 ${esc(c.name)}</b>
      <span class="meta">${esc([c.gender, c.age, c.personality].filter(Boolean).join(" · "))}</span>
      <div class="row" style="gap:6px"><select class="cast-sel grow">${c.voice ? "" : `<option value="">(cast automatically when recording)</option>`}${voiceOptions(c.voice || "", data.settings.genre)}</select>
        <button type="button" class="small cast-hear">▶ Hear</button>
        <button type="button" class="small primary cast-use" ${busy() ? "disabled" : ""}>${recorded ? `Use & re-record ${n} scene${n > 1 ? "s" : ""}` : "Use"}</button></div>
      ${c.voice_why ? `<div class="meta">${esc(c.voice_why)}</div>` : ""}</div>`;
  }).join("");
  return `<label>🎭 Character voices <span class="meta">(the narrator uses the voice above)</span></label>
    <div class="cast">${rows}</div>
    <div class="row"><button type="button" class="small" id="recastAll" ${busy() ? "disabled" : ""}>🎲 Re-cast all with AI</button>
      <span class="meta">Re-casting picks new voices; re-record the scenes to hear them.</span></div>`;
}

function bindCast() {
  const P = `/api/projects/${current}`;
  $$(".cast-row").forEach((row) => {
    const cid = row.dataset.cid;
    $(".cast-hear", row).onclick = async (e) => {
      const btn = e.target, v = $(".cast-sel", row).value;
      if (!v) return toast("Pick a voice first");
      const line = data.script.scenes.flatMap((s) => beatsOf(s)).find((b) => b.speaker === cid && b.kind === "line");
      btn.disabled = true;
      try {
        const r = await api("POST", "/api/voice-preview", { voice: v,
          text: line ? (line.emotion ? `[${line.emotion}] ` : "") + line.text_hi.slice(0, 240) : "नमस्ते, मैं इस कहानी का एक किरदार हूँ।" });
        const a = $("#voicePrev"); a.style.display = "block"; a.src = r.url; a.play();
      } catch (err) { toast("⚠️ " + err.message); }
      btn.disabled = false;
    };
    $(".cast-use", row).onclick = () => {
      const v = $(".cast-sel", row).value;
      if (!v) return toast("Pick a voice first");
      const recorded = data.script.scenes.some((s) => s.audio);
      act(() => api("PATCH", `${P}/characters/${cid}`, { voice: v, rerecord: recorded && ["voice", "images", "clips", "review"].includes(data.stage) }),
        recorded ? "Voice changed - re-recording their scenes…" : "Voice saved");
    };
  });
  const ra = $("#recastAll");
  if (ra) ra.onclick = () => act(() => api("POST", `${P}/cast`), "Re-casting character voices…");
}

// ------------------------------------------------------------------ long video: the main project

function renderParts() {
  const s = data.series;
  const stageOf = (slug) => (PROJECTS.find((p) => p.slug === slug) || {}).stage;
  const ready = (k) => { // part k can start: part k-1 exists and its script is approved
    if (k === 1) return true;
    const prev = s.parts[k - 2];
    return !!prev.slug && (prev.status === "done" || !["research", "script", undefined].includes(stageOf(prev.slug)));
  };
  const rows = s.parts.map((p) => {
    const st = p.status === "done" ? `<span class="badge done">approved</span>`
      : p.slug ? `<span class="badge running">${esc(stageLabel(stageOf(p.slug) || "research"))}</span>`
      : `<span class="badge">waiting</span>`;
    const what = s.outline ? `<div class="meta">${esc(s.outline[p.k - 1]?.title_en || "")} - ${esc(s.outline[p.k - 1]?.covers || "")}</div>`
      : s.texts ? `<div class="meta hi">${esc((s.texts[p.k - 1] || "").slice(0, 140))}…</div>` : "";
    return `<div class="card"><div class="row"><b>भाग ${p.k}</b><span class="grow"></span>${st}
        ${p.slug ? `<button class="small" data-openpart="${esc(p.slug)}">${p.status === "done" ? "Open" : "Continue"} part ${p.k} ›</button>`
          : `<button class="small ${ready(p.k) ? "primary" : ""}" data-startpart="${p.k}" ${ready(p.k) && !busy() ? "" : "disabled"}>▶ Start part ${p.k}</button>`}</div>${what}
      ${!p.slug && !ready(p.k) ? `<div class="meta">You can start it once part ${p.k - 1}'s script is approved (it continues from there and inherits the voices, characters and look).</div>` : ""}</div>`;
  }).join("");
  const allDone = s.parts.every((p) => p.status === "done" || p.status === "joined");
  const left = s.parts.filter((p) => p.status !== "done" && p.status !== "joined").map((p) => p.k);
  return `
    <div class="card"><b>🧩 Long video - ${s.n} parts</b> (${data.settings.duration_min} min in total)
      <div class="meta">Each part goes through the usual steps and approvals, one after another, keeping the same narrator,
      character voices and look. When the last part is approved, they are joined into <b>one complete video</b>: the intro
      and title once at the start, the ending once at the end, one set of subtitles, chapters, YouTube kit and thumbnails.
      The part projects are then removed (their scripts are kept here).</div></div>
    ${rows}
    ${footer(`<span class="grow meta">${allDone ? "All parts are approved - merge them into the complete video."
        : `Merge becomes available when every part's final video is approved (waiting for part ${left.join(", ")}).`}</span>
      <button class="primary" id="mergeParts" ${allDone && !busy() ? "" : "disabled"}>🔗 Merge all parts → complete video</button>`)}`;
}
