// The New video page, the voice picker and the channel helpers.
// ------------------------------------------------------------------ new video

function showNew() { location.hash = "#new"; }

const TEMPLATES = [
  { id: "episode", title: "Next episode", sub: "Continue a story · same characters & look" },
  { id: "long", title: "Long story", sub: "30–120 min · one video, made in parts", minutes: 45 },
  { id: "short", title: "Short story", sub: "1–3 min", minutes: 3 },
  { id: "explainer", title: "Explainer", sub: "5–10 min · facts checked", minutes: 8, genre: "educational", research: true },
  { id: "script", title: "From my script", sub: "Your words, used as written", own: true },
];
const LENGTHS = [1, 3, 8, 15];
const STORY_MODES = [["scripture", "📜 Scripture - fact-checked against the texts"], ["inspired", "🔎 Inspired by true events - ≈60% real, names changed"],
  ["fiction", "✨ Fiction - 100% original"], ["factual", "📚 Factual explainer - researched"]];
const defaultStoryMode = (g) => { const m = genreIds(g)[0]; return m === "devotional" ? "scripture" : ["educational", "history", "motivational"].includes(m) ? "factual" : "fiction"; };


function renderNewVideo(tplId, fromSlug) {
  current = null;
  data = null;
  const making = (OVERVIEW.projects || []).filter((p) => p.job?.state === "running" || (p.queue || []).length).length;
  const waiting = OVERVIEW.runs?.waiting || 0;
  setTop([["Projects", "#projects"], ["New video"]], `<span class="meta">Nothing is generated past each step until you approve it</span>
    <a href="#videostudio"><button class="small" id="goStudio">🎞 Video Studio${making ? ` · ${making} being made` : waiting ? ` · ${waiting} waiting on you` : ""}</button></a>`);
  if (tplId === "next") tplId = "episode";
  const st = { tpl: TEMPLATES.find((t) => t.id === tplId) ? tplId : "short", minutes: 3, own: "", ideas: [], prev: null, mix: [] };
  const candidates = (OVERVIEW.projects || []).filter((p) => !p.part_of && p.stage !== "research" && (p.title_hi || p.stage !== "script"));
  const genreOpts = SYS.genres.map((g) => `<option value="${g.id}">${esc(g.label)}</option>`).join("");
  const styles = SYS.art_styles || [];      // none until the studio has been restarted with this version
  $("#main").innerHTML = `
    <div class="nv-grid"><div>
      <div class="ph"><div><h1>New video</h1><div class="sub">Describe it once. Everything below is pre-filled from the channel and can be changed later.</div></div></div>
      <div class="meta">Start from a template</div>
      <div class="templates">${TEMPLATES.map((t) => `<button class="tpl" data-tpl="${t.id}"><b>${t.title}</b><span>${t.sub}</span></button>`).join("")}</div>

      <div class="card ep-box" id="epBox" hidden>
        <div class="row"><div class="grow"><label style="margin-top:0" for="epFrom">Continue from</label>
          <select id="epFrom"><option value="">Choose the previous episode…</option>${candidates.map((p) => `<option value="${esc(p.slug)}">${esc(projectTitle(p))}${
            p.episode ? ` · episode ${p.episode.n}` : ""}${p.stage === "done" ? "" : " · in progress"}</option>`).join("")}</select></div></div>
        <div id="epInfo" class="meta" style="margin-top:10px">${candidates.length ? "Pick the video this one continues. Its story, characters, voices and look carry over."
          : "No earlier videos yet - make episode 1 first, then come back for episode 2."}</div></div>

      <div class="card">
        <label for="nTopic" style="margin-top:0" id="topicLabel">Topic or idea</label>
        <textarea id="nTopic" class="hi" rows="3" placeholder="e.g. ब्लैक होल कैसे बनते हैं / A haunted railway station in 1956"></textarea>
        <div class="row" style="margin-top:10px">
          <label class="attach-btn"><input type="file" id="nFile" accept=".txt,.md,.docx,.pdf" hidden><span class="tag" style="cursor:pointer;padding:6px 12px">📎 Attach script</span></label>
          <button class="small ghost" id="nPaste">or paste a script</button>
          <button class="small" id="nIdeas">✦ Suggest 5 ideas</button>
          <button class="small primary" id="nPlan" title="BHIM studies the idea: viewer, genre, length, hook, structure, titles">🧠 Let BHIM plan it</button>
          <span class="meta">.txt .md .docx .pdf</span></div>
        <div class="ideas" id="ideaList"></div>
        <div id="planBox"></div>
        <div id="ownBox" hidden style="margin-top:12px">
          <div class="row"><b>📝 Your script</b><span class="meta grow" id="nScriptInfo"></span><button class="small ghost" id="nOwnClear">Remove</button></div>
          <textarea id="nScript" class="hi" rows="9" placeholder="Paste your full script, in the video's language (Hindi or English). Dialogue in quotes (or after 'X ने कहा' / 'X said') goes to that character's voice."></textarea>
          <div class="meta">Your words are used as written; the AI adds scenes, character voices, sound effects and visuals.</div></div>
        <div class="row" style="margin-top:14px"><div class="grow"><label>Channel</label><select id="nChannel"></select></div></div>
        <div id="partsMode" class="parts-mode" hidden>
          <label>Longer than 15 minutes - how to publish the parts?</label>
          <label class="check"><input type="radio" name="partsMode" value="episodes" ${SYS.prefs?.LONG_VIDEO_MODE === "one" ? "" : "checked"}> <span><b>Separate episodes</b> <span class="meta">(recommended) - each part is its own video of ≤ 15 min with the channel's intro and ending, a recap and a cliffhanger</span></span></label>
          <label class="check"><input type="radio" name="partsMode" value="one" ${SYS.prefs?.LONG_VIDEO_MODE === "one" ? "checked" : ""}> <span><b>One long video</b> <span class="meta">- the parts are joined at the end</span></span></label></div>
        <div id="channelInfo" class="meta" style="margin-top:6px"></div>
        <div id="castPick" hidden></div>
      </div>

      <div class="card flush"><div class="card-head">Style &amp; format<span class="grow"></span><span class="meta" id="fromCh"></span></div>
        <div class="form-rows">
          <div class="frow"><label for="nGenre">Genre</label><div><select id="nGenre">${genreOpts}</select>
            <details class="mix" id="mixBox"><summary>＋ Mix in other genres <span class="meta">(up to 2 - tone, look &amp; sounds)</span></summary>
              <div class="chipset" id="mixChips"></div></details>
            <div class="meta" id="mixInfo"></div></div></div>
          ${styles.length ? `<div class="frow top"><label>Picture style</label><div><div class="styles" id="styleCards" role="radiogroup" aria-label="Picture style"></div>
            <div class="meta">Recommendations follow the genre. Auto keeps the genre's own look. A saved library character keeps the look it was drawn in.</div></div></div>` : ""}
          <div class="frow"><label for="nStyle">Language</label><select id="nStyle">${raw(html`${styleOptions("conversational")}`)}</select></div>
          <div class="frow"><label for="nVoice">Narrator</label><div class="row" style="flex-wrap:nowrap"><select id="nVoice" class="grow"></select>
            <button class="small" id="previewVoice">▶ Hear</button></div></div>
          <div class="frow"><label for="nFormat">Format</label><div><select id="nFormat">
              <option value="">A normal video</option>
              <option value="micro_drama">Micro-drama - a vertical one-minute episode, characters only, ends on a cliffhanger</option></select></div></div>
          <div class="frow"><label for="nVoices">Who tells the story</label><div><select id="nVoices">
              <option value="narrator">A narrator, with characters speaking</option>
              <option value="characters">No narrator - only the characters speak</option></select>
            <div class="meta">With no narrator the story is written as dialogue. With your own script, its narration is still read.</div></div></div>
          <div class="frow"><label for="nLook">How it is shot</label><div><select id="nLook">
              <option value="cinematic">Like a film</option><option value="classic">As before</option></select></div></div>
          <div class="frow"><label for="nShape">Shape</label><div><select id="nShape">
            <option value="vertical">Vertical 9:16 - Shorts, Reels</option><option value="horizontal">Horizontal 16:9 - normal YouTube</option></select>
            <div class="meta" id="nShapeHint"></div></div></div>
          <div class="frow"><label>Length</label><div class="row"><div class="chipset" id="lenChips">${LENGTHS.map((m) => `<button data-len="${m}">${m} min</button>`).join("")}
            <input id="nDur" type="number" min="0.5" max="120" step="0.5" placeholder="custom" title="minutes"></div><span class="meta" id="nWords"></span><div id="attHint" class="att-hint"></div></div></div>
          <div class="frow"><label for="nMode">Story type</label><div>
            <select id="nMode">${STORY_MODES.map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select>
            <label class="check" style="margin:6px 0 0"><input type="checkbox" id="nDisc" ${SYS.prefs?.DISCLAIMER_DEFAULT === false ? "" : "checked"}> Disclaimer clip after the intro (fits the story type)</label></div></div>
          <div class="frow"><label>Research</label><label class="check" style="margin:0"><input type="checkbox" id="nResearch"> Check facts on the web first
            <span class="meta">- on for factual genres, off for stories and your own script</span></label></div>
          <div class="frow"><label>Visuals</label><div>${SYS.stills_mode ? "Stills with smooth zoom/pan - <b>free</b>" : "AI video clips - <b>paid</b> (stills are offered at review)"}
            <span class="meta">· change in Settings → Video engine</span></div></div>
          ${SYS.stills_mode ? `<div class="frow"><label for="nStill">Pictures</label><div class="row"><select id="nStill">
            ${[[10, "One every ~10 s - more variety"], [SYS.still_seconds || 14, `One every ~${SYS.still_seconds || 14} s - recommended`], [20, "One every ~20 s - cheapest"]]
              .map(([v, l]) => `<option value="${v}" ${v === (SYS.still_seconds || 14) ? "selected" : ""}>${l}</option>`).join("")}</select>
            <span class="meta" id="nStillInfo"></span></div></div>` : ""}
        </div></div>

      <details class="card"><summary><b>More options</b> <span class="meta">- audience and extra instructions</span></summary>
        <label>Audience</label><input id="nAud" placeholder="e.g. school students, 10-16 years" />
        <label>Extra instructions</label><textarea id="nNotes" placeholder="e.g. Use a curious owl as the narrator character. Realistic cinematic look."></textarea></details>
      <audio id="voiceAudio" hidden></audio>
    </div>

    <aside class="card what-next"><h3>What happens next</h3><ol id="nextSteps"></ol>
      <div class="est"><span>Estimated AI cost</span><b id="estCost">-</b><span>Your approvals</span><b id="estApprovals">-</b><span>Queue</span><b id="estQueue">-</b></div>
      <label class="check" style="margin:10px 0"><input type="checkbox" id="nAuto"> <span><b>🤖 Autopilot</b> <span class="meta">- makes the whole video; you only approve and upload the final one</span></span></label>
      ${newVideoApprovalBlock()}
      <button class="primary wide" id="createBtn">Create video</button>
      <div class="meta" style="margin-top:8px">Costs are estimates; you see the real spend per project as it happens.</div></aside></div>`;

  const genre = () => genreInfo([$("#nGenre").value, ...st.mix].join("+"));
  // extra genres mixed into the main one (tone, visuals, sounds); click to add or remove, up to 2
  const renderMix = () => {
    st.mix = st.mix.filter((x) => x !== $("#nGenre").value);
    $("#mixChips").innerHTML = SYS.genres.filter((g) => g.id !== $("#nGenre").value).map((g) =>
      `<button data-mix="${g.id}" class="${st.mix.includes(g.id) ? "on" : ""}" title="${esc(g.about || "")}">${st.mix.includes(g.id) ? "✓ " : "＋ "}${esc(g.label)}</button>`).join("");
    if (st.mix.length) $("#mixBox").open = true;
    const mainName = SYS.genres.find((g) => g.id === $("#nGenre").value).label.replace(/^\S+\s/, "");
    $("#mixInfo").textContent = st.mix.length ? `Mix: ${genre().label} · ${mainName} sets the pace and narrator` : "";
    $$("#mixChips [data-mix]").forEach((b) => (b.onclick = () => {
      const id = b.dataset.mix;
      if (st.mix.includes(id)) st.mix = st.mix.filter((x) => x !== id);
      else if (st.mix.length >= 2) return toast("Up to 3 genres in one video - remove one first");
      else st.mix.push(id);
      renderMix(); update();
    }));
  };
  const renderStyles = () => {
    if (styles.length) styleCards($("#styleCards"), $("#nGenre").value, st.art || "", (id) => { st.art = id; renderStyles(); });
  };
  const setGenre = (id) => {
    const ids = genreIds(id);
    if (!ids.length) return false;
    $("#nGenre").value = ids[0]; st.mix = ids.slice(1); renderMix(); renderStyles(); genreChanged();
    return true;
  };
  // whole-line [notes] and [name] tags are never spoken (the studio measures the same way)
  const spokenWords = (t) => t.replace(/^\s*[\[{<].*[\]}>]\s*$/gm, " ").replace(/\[[^\]\n]*\]/g, " ").split(/\s+/).filter(Boolean).length;
  const minutes = () => (st.own ? spokenWords(st.own) / genre().wpm : parseFloat($("#nDur").value) || st.minutes);
  const update = () => {
    const g = genre(), m = minutes();
    const cap = SYS.video_target_min || 15;
    const parts = m > cap ? Math.max(2, Math.ceil(m / cap)) : 1;
    const pm = $("#partsMode");
    if (pm) pm.hidden = parts < 2;
    const research = $("#nResearch").checked;
    $("#nShapeHint").textContent = $("#nShape").value === "vertical" && m > 3
      ? "Over 3 minutes YouTube shows a vertical video as a normal video, not a Short." : "";
    newVideoEstimate(m, $("#nGenre").value, research);       // also fills "Estimated AI cost"
    if ($("#nStill")) $("#nStill").onchange = update;
  $$("[name=partsMode]").forEach((r) => (r.onchange = update));
  $("#nMode").onchange = () => { st.modeTouched = true; $("#nResearch").checked = ["scripture", "inspired", "factual"].includes($("#nMode").value) && !st.own; update(); };
  $$("#lenChips [data-len]").forEach((b) => b.classList.toggle("on", !st.own && +b.dataset.len === st.minutes && !$("#nDur").value));
    $("#nWords").textContent = st.own ? `measured from your script: ≈ ${m.toFixed(1)} min` : `≈ ${Math.round(m * g.wpm)} ${curLang() === "en" ? "English" : "Hindi"} words`;
    const per = SYS.stills_mode ? +($("#nStill")?.value || SYS.still_seconds || 14) : 8;
    const shots = Math.ceil((m * 60) / per);
    if ($("#nStillInfo")) $("#nStillInfo").textContent = `≈ ${shots} pictures ≈ ${money(shots * IMAGE_USD)}`;
    $("#nextSteps").innerHTML = [
      st.tpl === "episode" && st.prev ? `Continues episode ${st.prev.next_n - 1}: story so far, characters, voices &amp; look` : null,
      research ? "Research &amp; fact-check → <span class=approve>your approval</span>" : null,
      `${esc(curLang() === "en" ? "English" : "Hindi")} script → <span class="approve">your approval</span>`,
      `Narration in ${esc(voiceName($("#nVoice").value))}'s voice → <span class="approve">your approval</span>`,
      `One test image (the look) → <span class="approve">your approval</span>`,
      `~${shots} scene images → <span class="approve">your approval</span>`,
      `Assemble with intro &amp; ending → <span class="approve">final approval</span>`,
      "Upload kit: title, tags, thumbnails, .srt",
    ].filter(Boolean).map((x) => `<li>${x}</li>`).join("")
      + (parts > 1 ? `<div class="meta">Over ${cap} min: split at natural breaks into <b>${parts} parts</b> of ≤ ${cap} min, ${
        ($("[name=partsMode]:checked")?.value || "episodes") === "episodes" ? "each published as its own episode" : "then joined into one video"}.</div>` : "");
    $("#estApprovals").textContent = `${(research ? 6 : 5) * parts}${parts > 1 ? ` (${parts} parts)` : ""}`;
    const running = OVERVIEW.runs?.running || 0;
    $("#estQueue").textContent = running ? `${running} running - starts alongside` : "starts now";
    $("#createBtn").textContent = st.tpl === "episode" ? (st.prev ? `Create episode ${st.prev.next_n}` : "Choose the previous episode")
      : st.own ? "Create from my script" : research ? "Research & write script" : "Write script";
  };
  const setOwn = (text, name) => {
    st.own = (text || "").trim();
    $("#ownBox").hidden = !st.own && !$("#ownBox").dataset.paste;
    if (text !== undefined && $("#nScript").value !== text) $("#nScript").value = st.own;
    const w = st.own ? spokenWords(st.own) : 0;
    $("#nScriptInfo").textContent = w ? `${name ? name + " · " : ""}${w} words · ≈ ${(w / genre().wpm).toFixed(1)} min` : "";
    if (st.own) $("#nResearch").checked = false;
    if (st.own && !$("#nTopic").value.trim()) $("#nTopic").value = st.own.split("\n")[0].slice(0, 80);
    update();
  };
  const pickTpl = (id) => {
    st.tpl = id;
    const t = TEMPLATES.find((x) => x.id === id);
    $$(".tpl").forEach((b) => b.classList.toggle("on", b.dataset.tpl === id));
    if (t.minutes) { st.minutes = t.minutes; $("#nDur").value = ""; }
    if (t.genre) setGenre(t.genre);
    if (t.research != null) $("#nResearch").checked = t.research;
    if (t.own) { $("#ownBox").dataset.paste = "1"; $("#ownBox").hidden = false; $("#nScript").focus(); }
    const ep = id === "episode";
    $("#epBox").hidden = !ep;
    $("#topicLabel").textContent = ep ? (st.prev ? `What happens in episode ${st.prev.next_n}` : "What happens in this episode") : "Topic or idea";
    if (ep) { $("#nResearch").checked = false; if (!st.prev) $("#epFrom").focus(); }
    update();
  };
  const pickPrev = async (slug) => {
    st.prev = null;
    if (!slug) { $("#epInfo").textContent = "Pick the video this one continues."; return update(); }
    $("#epInfo").textContent = "Loading…";
    try { st.prev = await api("GET", `/api/projects/${encodeURIComponent(slug)}/continuity`); }
    catch (e) { $("#epInfo").textContent = e.message; return update(); }
    const p = st.prev;
    // the new episode starts with the same settings as the previous one (all still changeable below)
    if (p.genre) setGenre(p.genre);
    if (p.channel_id && CHANNELS.some((c) => c.id === p.channel_id)) chSel.value = p.channel_id;
    if (p.language_style) $("#nStyle").innerHTML = styleOptions(p.language_style, p.language);
    if (p.voice) $("#nVoice").innerHTML = voiceOptions(p.voice, p.genre, curLang());
    if (p.audience) $("#nAud").value = p.audience;
    if (p.duration_min) { st.minutes = p.duration_min; $("#nDur").value = LENGTHS.includes(p.duration_min) ? "" : p.duration_min; }
    $("#nResearch").checked = false;
    $("#topicLabel").textContent = `What happens in episode ${p.next_n}`;
    $("#nTopic").placeholder = `e.g. what happens next in «${p.series_title}»`;
    const chip = (t) => `<span class="tag">${t}</span>`;
    $("#epInfo").innerHTML = `<div class="ep-head">${p.thumb ? `<img src="${esc(p.thumb)}" alt="">` : ""}
        <div class="grow"><b class="hi" style="font-size:16px;color:var(--ink)">Episode ${p.next_n} of «${esc(p.series_title)}»</b>
          <div>continues <span class="hi">${esc(p.title)}</span>${p.stage !== "done" ? " (still in progress)" : ""}</div>
          <div style="margin-top:6px">${chip("✓ Story so far")}${p.characters.length ? chip("✓ Characters: " + esc(p.characters.map((c) => c.name).join(", "))) : ""}
            ${chip("✓ Narrator " + esc(voiceName(p.voice)))}${chip(p.has_look ? "✓ Same look" : "Look from the description")}${chip(esc(genreInfo(p.genre).label))}</div></div></div>
      <details style="margin-top:8px"><summary>Story so far &amp; how it ended</summary>
        <div class="hi" style="white-space:pre-wrap;margin-top:6px;color:var(--ink)">${esc(p.story)}</div>
        <div style="margin-top:6px"><b>Ended with:</b> <span class="hi">${esc(p.ending)}</span></div></details>`;
    update();
  };
  $("#epFrom").onchange = (e) => pickPrev(e.target.value);
  // the attention model's recommended length for this genre and channel (with its reasons)
  const showAttention = async () => {
    const box = $("#attHint");
    if (!box || st.own) { if (box) box.innerHTML = ""; return; }
    try {
      const m = await api("GET", `/api/attention?genre=${encodeURIComponent(genre().id)}&channel_id=${encodeURIComponent(chSel?.value || "")}&shape=${$("#nShape").value}`);
      box.innerHTML = `⏱ Recommended for ${esc(genreInfo(m.genre).label.replace(/^\S+\s/, ""))}: <b>${m.total_min} min</b>
        <span class="meta">(${esc(m.evidence.confidence)} confidence · scenes ~${m.scene_s}s · pictures ~${m.picture_s}s)</span>
        <button class="small ghost" id="attUse">Use</button><button class="small ghost" id="attWhy">why?</button>`;
      $("#attUse").onclick = () => { st.minutes = m.total_min; $("#nDur").value = LENGTHS.includes(m.total_min) ? "" : m.total_min; update(); };
      $("#attWhy").onclick = () => openDetail(`⏱ ${esc(genreInfo(m.genre).label)}`, evHtml(m.evidence));
      if ($("#nStill")) { const opt = [...$("#nStill").options].find((o) => +o.value === Math.round(m.picture_s)); if (!opt) $("#nStill").insertAdjacentHTML("afterbegin", `<option value="${Math.round(m.picture_s)}">One every ~${Math.round(m.picture_s)} s - learned</option>`); $("#nStill").value = Math.round(m.picture_s); update(); }
    } catch { box.innerHTML = ""; }
  };
  const genreChanged = () => {
    setTimeout(showAttention, 0);
    const g = genre();
    $("#nVoice").innerHTML = voiceOptions(g.voice, g.main, curLang());
    $("#nResearch").checked = !g.fiction && !st.own;
    if (!st.modeTouched) { $("#nMode").value = defaultStoryMode(g.id); $("#nResearch").checked = ["scripture", "inspired", "factual"].includes($("#nMode").value) && !st.own; }
    update();
  };
  // channel → fills the form (everything can still be changed)
  const chSel = $("#nChannel");
  chSel.innerHTML = (ACTIVE_CH ? "" : `<option value="">No channel - broad general audience</option>`)      // a selected profile = that channel
    + channelChoices().map((c) => `<option value="${esc(c.id)}">📺 ${esc(c.name)}${c.handle ? " · " + esc(c.handle) : ""}</option>`).join("");
  const last = ACTIVE_CH || localStorage.getItem("lastChannel");   // the switcher's channel first
  if (last && CHANNELS.some((c) => c.id === last)) chSel.value = last;
  // characters from this channel's library (none ticked = the script writer invents them, as before)
  const pickCast = async (cid) => {
    const box = $("#castPick");
    st.cast = []; box.hidden = true; box.innerHTML = "";
    if (!cid) return;
    let got;
    try { got = await api("GET", `/api/channels/${cid}/characters`); } catch { return; }
    if (chSel.value !== cid || !got.characters.length) return;      // the channel changed while this loaded
    box.hidden = false;
    box.innerHTML = `<label>🎭 Characters from your library <span class="meta">(same look and voice, nothing redrawn)</span></label>
      <div class="cast-pick">${got.characters.map((c) => `<label class="check"><input type="checkbox" data-cast="${esc(c.id)}">
        ${c.sheet_url ? `<img src="${esc(c.sheet_url)}" alt="">` : ""}<span>${esc(c.name)}</span></label>`).join("")}</div>`;
    $$("[data-cast]", box).forEach((x) => (x.onchange = () => {
      const ticked = $$("[data-cast]:checked", box).map((y) => y.dataset.cast);
      if (ticked.length > 6) { x.checked = false; return toast("A video can use up to 6 library characters"); }
      st.cast = ticked;
    }));
  };
  const applyChannel = () => {
    const c = CHANNELS.find((x) => x.id === chSel.value);
    localStorage.setItem("lastChannel", chSel.value);
    pickCast(chSel.value);
    $("#nShape").value = c?.orientation || SYS.prefs?.VIDEO_ORIENTATION || "vertical";     // the channel's, else Settings
    $("#fromCh").textContent = c ? `From ${c.name}` : "";
    if (!c) { $("#channelInfo").textContent = "No channel: the script, title and thumbnail are written for anyone interested in the topic."; return update(); }
    if (c.genre) setGenre(c.genre);
    if (c.language_style || c.language) $("#nStyle").innerHTML = styleOptions(c.language_style, c.language);   // EN
    if (c.duration_min && st.tpl !== "long") { st.minutes = c.duration_min; }
    if (c.audience) $("#nAud").value = c.audience;
    if (c.voice) $("#nVoice").innerHTML = voiceOptions(c.voice, c.genre, curLang());
    $("#channelInfo").innerHTML = `${esc((c.about || "").slice(0, 160))} · intro ${c.intro ? "✓" : "-"} · ending ${c.outro ? "✓" : "-"}`;
    update();
  };

  $$(".tpl").forEach((b) => (b.onclick = () => pickTpl(b.dataset.tpl)));
  $$("#lenChips [data-len]").forEach((b) => (b.onclick = () => { st.minutes = +b.dataset.len; $("#nDur").value = ""; update(); }));
  $("#nDur").oninput = update;
  $("#nGenre").onchange = () => { renderMix(); renderStyles(); genreChanged(); };
  $("#nVoice").onchange = update;
  $("#nShape").onchange = () => { update(); showAttention(); };
  $("#nLook").value = SYS.prefs?.VIDEO_LOOK || "cinematic";
  let before = null;                            // the creator's own choices, put back when they leave micro-drama
  $("#nFormat").onchange = () => {              // a micro-drama: one minute, vertical, characters only, shot like a film
    const was = $("#nShape").value;
    if ($("#nFormat").value === "micro_drama") {
      before = { voices: $("#nVoices").value, look: $("#nLook").value, shape: $("#nShape").value, minutes: st.minutes, dur: $("#nDur").value };
      $("#nVoices").value = "characters"; $("#nLook").value = "cinematic"; $("#nShape").value = "vertical";
      st.minutes = 1; $("#nDur").value = 1;
    } else if (before) {                        // only what the creator left as micro-drama set it goes back
      if ($("#nVoices").value === "characters") $("#nVoices").value = before.voices;
      if ($("#nLook").value === "cinematic") $("#nLook").value = before.look;
      if ($("#nShape").value === "vertical") $("#nShape").value = before.shape;
      if (st.minutes === 1) { st.minutes = before.minutes; $("#nDur").value = before.dur; }
      before = null;
    }
    const shape = $("#nShape").value;
    update();
    if (shape !== was) showAttention();         // the picture spacing is re-suggested only when the shape changed
  };
  $("#nResearch").onchange = update;
  chSel.onchange = applyChannel;
  $("#nScript").oninput = () => setOwn($("#nScript").value);
  const cooked = sessionStorage.getItem("storyForVideo");      // a story sent over from the Story Library
  if (cooked) {
    sessionStorage.removeItem("storyForVideo");
    $("#ownBox").dataset.paste = "1";
    setTimeout(() => setOwn(cooked, "Story Library"), 0);
  }
  $("#nPaste").onclick = () => { $("#ownBox").dataset.paste = "1"; $("#ownBox").hidden = false; $("#nScript").focus(); };
  $("#nOwnClear").onclick = () => { delete $("#ownBox").dataset.paste; setOwn(""); $("#nScript").value = ""; $("#ownBox").hidden = true; };
  $("#nFile").onchange = async (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    toast(`Reading ${f.name}…`);
    const res = await fetch("/api/extract-text", { method: "POST", body: fd });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) return toast("⚠️ " + (j.detail || res.statusText));
    $("#ownBox").dataset.paste = "1";
    setOwn(j.text, f.name);
    $$(".tpl").forEach((b) => b.classList.toggle("on", b.dataset.tpl === "script"));
  };
  // the Strategist: studies the idea and fills the form with its choices (all can still be changed)
  $("#nPlan").onclick = async () => {
    const topic = $("#nTopic").value.trim();
    if (topic.length < 3 && !st.own) return toast("Describe the topic or idea first");
    const b = $("#nPlan");
    b.disabled = true; b.textContent = "🧠 Studying the idea…";
    try {
      const p = await api("POST", "/api/plan", { topic: topic || (st.own || "").slice(0, 200), genre: "", notes: $("#nNotes").value,
        channel_id: chSel.value || null, duration_min: null, script_text: st.own || "", language: curLang() });
      st.brief = p;
      setGenre(p.genre_id);
      if (p.voice) $("#nVoice").innerHTML = voiceOptions(p.voice, genreIds(p.genre_id)[0], curLang());
      if (!st.own) { st.minutes = p.minutes; $("#nDur").value = LENGTHS.includes(p.minutes) ? "" : p.minutes; }
      $("#nResearch").checked = !!p.research && !st.own;
      if (p.story_mode) { $("#nMode").value = p.story_mode; st.modeTouched = true; }
      const hook = (p.hooks || [])[p.best_hook || 0] || {};
      const sf = p.safety || {};
      $("#planBox").innerHTML = `<div class="plan-box"><div class="row"><b>🧠 BHIM's plan</b><span class="meta grow">applied below - change anything</span>
          <button class="small ghost" id="planClear">✕</button></div>
        ${sf.verdict === "refuse" ? `<div class="err"><b>⛔ Can't be made:</b> ${esc((sf.issues || []).join("; "))} - the studio never makes content against the law or YouTube's guidelines. ${esc(sf.how_to_make_safe || "")}</div>`
          : sf.verdict === "adjust" ? `<div class="meta">⚠️ <b>Made safely:</b> ${esc(sf.how_to_make_safe || "")}</div>` : ""}
        <div><b>Promise:</b> ${esc(p.promise)}</div>
        <div class="meta">${esc(genreInfo(p.genre_id).label)} - ${esc(p.genre_why)} · ${p.minutes} min - ${esc(p.minutes_why)}</div>
        <div style="margin-top:6px"><b>Hook:</b> <span>${esc(hook.first_line_hinglish || hook.first_line_hi || hook.idea || "")}</span></div>
        <div style="margin-top:6px"><b>Title ideas:</b> ${(p.titles || []).slice(0, 3).map((t) => `<span class="tag">${esc(t.title_hinglish || t.title_hi)}</span>`).join(" ")}</div></div>`;
      $("#planClear").onclick = () => { st.brief = null; $("#planBox").innerHTML = ""; };
      update();
    } catch (e) { toast("⚠️ " + e.message); }
    b.disabled = false; b.textContent = "🧠 Let BHIM plan it";
  };
  $("#nIdeas").onclick = async () => {
    const b = $("#nIdeas");
    b.disabled = true; b.textContent = "✦ Thinking…";
    try {
      const r = await api("POST", "/api/ideas", { genre: genre().id, channel_id: chSel.value || null, hint: $("#nTopic").value.slice(0, 400) });
      $("#ideaList").innerHTML = r.ideas.map((x, i) => `<button data-idea="${i}">${esc(x.topic_hi)}<small>${esc(x.why)}</small></button>`).join("");
      $$("[data-idea]").forEach((x) => (x.onclick = () => { $("#nTopic").value = r.ideas[+x.dataset.idea].topic_hi; $("#ideaList").innerHTML = ""; }));
    } catch (e) { toast("⚠️ " + e.message); }
    b.disabled = false; b.textContent = "✦ Suggest 5 ideas";
  };
  $("#previewVoice").onclick = async () => {
    const b = $("#previewVoice");
    b.disabled = true; b.textContent = "…";
    try {
      const r = await api("POST", "/api/voice-preview", { voice: $("#nVoice").value, ...previewText(curLang()) });
      const a = $("#voiceAudio"); a.src = r.url; a.play();
    } catch (e) { toast("⚠️ " + e.message); }
    b.disabled = false; b.textContent = "▶ Hear";
  };
  $("#createBtn").onclick = async () => {
    const script = st.own;
    let topic = $("#nTopic").value.trim();
    if (script && topic.length < 3) topic = script.split("\n")[0].slice(0, 80);
    if (st.tpl === "episode" && !st.prev) return toast("Choose the episode this one continues");
    if (topic.length < 3) return toast(st.tpl === "episode" ? "Describe what happens in this episode" : "Describe the topic or idea first");
    const dur = minutes();
    if (!script && !(dur >= 0.5)) return toast("Choose a length");
    const approval = newVideoApproval();
    if (!approval.ok) return;
    const b = $("#createBtn");
    b.disabled = true;
    try {
      const r = await api("POST", "/api/projects", {
        topic, duration_min: script ? null : dur, script_text: script || null, language_style: $("#nStyle").value, language: curLang(),
        genre: genre().id, orientation: $("#nShape").value, voices: $("#nVoices").value, look: $("#nLook").value, format: $("#nFormat").value || null, art_style: st.art || "", research: $("#nResearch").checked, channel_id: chSel.value || null,
        audience: $("#nAud").value, notes: $("#nNotes").value, voice: $("#nVoice").value,
        continue_from: st.tpl === "episode" && st.prev ? st.prev.slug : null,
        still_seconds: $("#nStill") ? +$("#nStill").value : null,
        story_mode: $("#nMode").value, disclaimer: $("#nDisc").checked,
        parts_mode: $("[name=partsMode]:checked")?.value || "episodes", character_ids: st.cast || [],
        brief: st.brief || null, autopilot: $("#nAuto").checked, approve_usd: approval.value,
      });
      await loadOverview();
      openProject(r.slug);
    } catch (e) { toast("⚠️ " + e.message); b.disabled = false; }
  };

  $("#nVoice").innerHTML = voiceOptions(SYS.genres[0].voice, SYS.genres[0].id);
  $("#nStyle").onchange = () => { $("#nVoice").innerHTML = voiceOptions($("#nVoice").value, genre().main, curLang()); update(); };   // EN
  renderMix();
  renderStyles();
  genreChanged();
  applyChannel();
  renderStyles();
  pickTpl(st.tpl);
  if (fromSlug) { $("#epFrom").value = fromSlug; pickPrev(fromSlug); }
  // an idea picked on the Grow page ("Make this video")
  let pre = null;
  try { pre = JSON.parse(sessionStorage.getItem("prefill") || "null"); } catch { pre = null; }
  if (pre) {
    sessionStorage.removeItem("prefill");
    $("#nTopic").value = pre.topic || "";
    if (pre.genre) setGenre(pre.genre);
    if (pre.minutes) { st.minutes = pre.minutes; $("#nDur").value = LENGTHS.includes(pre.minutes) ? "" : pre.minutes; }
    if (pre.notes) $("#nNotes").value = pre.notes;
    update();
    toast("Idea from Grow filled in - click 🧠 Let BHIM plan it, or create it as it is");
  }
}

// ------------------------------------------------------------------ voice picker (grouped by genre → gender)

const GENDERS = [["female", "Female ♀"], ["male", "Male ♂"]];
const PER_GROUP = 6;

function voiceName(id) {
  const v = (SYS.voices || []).find((x) => x.id === id || x.id.toLowerCase() === String(id).toLowerCase());
  return v ? v.label.split("  (")[0] : id;
}

// EN: the script styles of both languages in one dropdown - choosing a style chooses the video's language
function videoLang(s) { return (s && s.language) || styleLang((s || {}).language_style); }   // a saved video's language
function curLang() { const s = document.getElementById("nStyle"); return s ? styleLang(s.value) : "hi"; }
function previewText(lang) {   // the voice sample in the video's language (the server's Hindi sample otherwise)
  return lang === "en" ? { text: "Close your eyes. Open the third one. Tonight's story begins in a village, long ago." } : {};
}
function styleLang(id) { return ((SYS.language_styles || []).find((s) => s.id === id) || {}).language || "hi"; }
function styleOptions(selected, lang) {   // html`` escapes every value; the result is safe HTML (RawHTML)
  const all = SYS.language_styles || [];
  const pick = all.some((s) => s.id === selected) ? selected : ((all.find((s) => s.language === (lang || "hi")) || {}).id || "conversational");
  const group = (list) => html`<optgroup label="${list[0].language_label}">${list.map((s) =>
    html`<option value="${s.id}" ${s.id === pick ? raw("selected") : ""}>${s.label}</option>`)}</optgroup>`;
  return html`${["hi", "en"].map((code) => all.filter((s) => s.language === code)).filter((l) => l.length).map(group)}`;
}

function voiceOptions(selected, genre, lang = "hi") {
  genre = String(genre || "").split("+")[0];   // mixed genre → its main one
  const en = lang === "en";                     // EN: an English video is voiced by the voices that speak English
  const all = SYS.voices || [];
  const opt = (v) => `<option value="${esc(v.id)}" ${v.id === selected ? "selected" : ""}>${esc(v.label)}</option>`;
  const top = (g, gender) => all.filter((v) => (en ? !v.hindi : v.hindi) && v.gender === gender)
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
  const hindi = en ? [] : all.filter((v) => v.hindi);
  for (const [gender, gname] of [...GENDERS, ["neutral", "Neutral ⚪"]]) {
    const list = hindi.filter((v) => v.gender === gender);
    if (list.length) html += `<optgroup label="All Hindi voices · ${gname} (${list.length})">${list.map(opt).join("")}</optgroup>`;
  }
  const classic = all.filter((v) => !v.hindi);
  if (classic.length) html += `<optgroup label="${esc(en ? "All voices that speak English" : "Classic Gemini voices (multilingual)")}">${classic.map(opt).join("")}</optgroup>`;
  // the selected voice must be marked only once
  return html.replace(/ selected>/g, (m, i, str) => (str.indexOf(" selected>") === i ? m : ">"));
}

// ------------------------------------------------------------------ channels on the new-video form

const IMAGE_USD = 0.085;   // measured average per picture (Gemini image model)
let CHANNELS = [];
async function loadChannels() {
  try { CHANNELS = await api("GET", "/api/channels"); } catch (e) { CHANNELS = []; }
  if (typeof renderChannelSwitch === "function" && $("#chSwitchSel")) renderChannelSwitch();   // names/logos changed
  return CHANNELS;
}


// ------------------------------------------------------------------ picture styles
function styleCards(box, genre, chosen, pick) {
  const g = genreIds(genre)[0] || "", rank = (x) => (x.best.includes(g) ? 0 : x.also.includes(g) ? 1 : 2);
  const card = (id, label, about, tag, sample) => `<button type="button" class="style-card ${chosen === id ? "on" : ""}" data-art="${id}" role="radio" aria-checked="${chosen === id}">
    ${sample ? `<img src="${sample}" alt="Example of the ${esc(label)} style" loading="lazy">` : `<span class="no-sample">${id ? "No example yet" : "Genre's own"}</span>`}
    <b>${esc(label)}</b><span class="meta">${esc(about)}</span>${tag ? `<span class="tag">${tag}</span>` : ""}</button>`;
  box.innerHTML = card("", "Auto", "The look made for this genre", "", null) + [...SYS.art_styles].sort((a, b) => rank(a) - rank(b))
    .map((x) => card(x.id, x.label, x.about, ["★ Recommended", "Also suits", ""][rank(x)], x.sample)).join("");
  $$("[data-art]", box).forEach((b) => (b.onclick = () => pick(b.dataset.art)));
}

// Asks which style to draw in. Gives back the id ("" = Auto), or null when closed without choosing.
function askPictureStyle(genre, current, action) {
  return new Promise((done) => {
    const box = document.createElement("dialog");
    box.className = "style-ask";
    box.innerHTML = `<h3>Choose the picture style</h3>
      <div class="meta">Characters, scene pictures and the thumbnail are drawn this way. You can see and change it later under Details.</div>
      <div class="styles" role="radiogroup" aria-label="Picture style"></div>
      <div class="row style-ask-foot"><span class="grow"></span><button type="button" class="ghost" data-no>Cancel</button><button type="button" class="primary" data-yes>${esc(action)}</button></div>`;
    document.body.appendChild(box);
    let chosen = current || "", result = null;
    const draw = () => styleCards($(".styles", box), genre, chosen, (id) => { chosen = id; draw(); });
    box.addEventListener("close", () => { box.remove(); done(result); });
    $("[data-no]", box).onclick = () => box.close();
    $("[data-yes]", box).onclick = () => { result = chosen; box.close(); };
    draw();
    box.showModal();
  });
}
