// The New video form, the voice picker and the channel picker.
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

