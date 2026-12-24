// Buttons and inputs of the step screens.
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
  on("#sTitleNew", () => newTitles("script", $("#sTitleNew"), $("#sTitleIdeas"), $("#sTitle")));
  if ($("#sTitleAsk")) bindTitleAsk("sTitle", "script", $("#sTitleIdeas"), $("#sTitle"));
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
    const changed = data.words_changed || [];
    if (changed.length && !confirm(`Re-adapting starts again from your original script, so the new words in scene(s) ${changed.join(", ")} are lost. Continue?`)) return;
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
  on("#backScript", () => confirm("Go back to the script? After you approve it again, only changed lines are recorded again" + (data.stage === "test_image" ? ", and the shots are planned and the test picture drawn again" : "") + ".")
    && act(() => api("POST", `${P}/back-to-script`)));
  on("#backImages", () => confirm("Go back to the pictures? You can edit scenes there. A new test video (paid) is made when you approve the pictures again.")
    && act(() => api("POST", `${P}/back-to-images`)));
  on("#approveVoice", async () => {
    const s = data.settings, drawn = (data.script?.scenes || []).some((sc) => (sc.shots || []).some((sh) => sh.image));
    let art = null;     // asked once, before the first picture of a video is drawn
    if ((SYS.art_styles || []).length && !s.art_asked && !drawn) {
      art = await askPictureStyle(s.genre, s.art_style, "Draw the test picture");
      if (art === null) return;
    }
    await act(async () => {
      if (art !== null) await api("POST", `${P}/art-style`, { art_style: art });
      await saveSettings();
      return api("POST", `${P}/voice/approve`);
    }, "Planning shots & drawing the test image…");
  });
  on("#detailArt", async () => {
    const art = await askPictureStyle(data.settings.genre, data.settings.art_style, "Use this style");
    if (art === null) return;
    await act(async () => {
      const r = await api("POST", `${P}/art-style`, { art_style: art });
      if (r.drawn) toast(`${r.drawn} picture(s) already drawn keep the old look until you redraw them (redrawing is paid).`);
      return r;
    });
  });
  const pr = $("#pronRows");
  if (pr) pr.addEventListener("input", () => {
    const rows = $$(".pron-row", pr);
    if ($(".p-a", rows[rows.length - 1]).value) pr.insertAdjacentHTML("beforeend", pronRow("", ""));
  });

  // test image / test video
  on("#rejectTest", () => {
    const body = { feedback: $("#tFeedback").value.trim(), prompt: $("#tPrompt").value.trim() };
    const kind = data.stage === "test_image" ? "test-image" : "test-video";
    if (kind === "test-video" && !confirm(`Reject this test video (it is kept) and make a new one (~${money(data.cost?.test_usd || 0)})?`)) return;
    act(() => api("POST", `${P}/${kind}/reject`, body), "Rejected (kept). Regenerating…");
  });
  on("#approveTestImage", () => act(() => api("POST", `${P}/test-image/approve`, { economy: false }), "Drawing the remaining images…"));
  on("#approveTestEco", () => act(() => api("POST", `${P}/test-image/approve`, { economy: true }), "Sending the pictures to Google's batch (half price)…"));
  on("#approveTestVideo", () => {
    const c = data.cost || {};
    if (!confirm(`Generate the remaining Veo clips (≈ ${money(Math.max(0, c.usd - c.test_usd))})?`)) return;
    act(() => api("POST", `${P}/test-video/approve`), "Veo is animating all clips…");
  });

  on("#useStills", () => remake(`${P}/use-stills`, "Building the video free from your images…"));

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

  if ($("#thumbChoices")) showThumbChoices();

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
  on("#assembleBtn", () => remake(`${P}/assemble`, "Assembling…", () => saveSettings()));   // Cancel changes nothing
  on("#approveFinal", () => confirm("Approve the final video?\n\nThe YouTube kit is written. Every file is kept - you can re-open and edit this video later. Files are deleted only when you delete the project.")
    && act(() => api("POST", `${P}/final/approve`), "Approved! Writing the YouTube kit…"));

  const narBuy = (b, what) => b && (b.onclick = () => confirm(`${what}, about ${money(+b.dataset.usd)}?\n\nEach piece is one paid AI clip made from the channel's narrator face, lip-synced to the studio voice. Clips already made are kept and not bought again.`)
    && act(() => api("POST", `${P}/narrator/make`, { usd: +b.dataset.usd, which: b.id === "narTest" ? "test" : "all" }), "Making the narrator clips…"));
  narBuy($("#narTest"), "Make the narrator clips for the first ~20 seconds as a test");
  narBuy($("#narMake"), `Make ${$("#narMake")?.dataset.n} narrator clips`);
  on("#narUse", () => act(() => api("POST", `${P}/narrator/use`, { use: $("#narUse").dataset.use === "1" }), "Saved - re-assemble to see it in the video"));

  $$(".shot").forEach((el) => {
    const id = el.dataset.shot;
    const prompts = () => ({ image_prompt_en: $(".sh-img", el).value, motion_prompt_en: $(".sh-mot", el).value });
    $(".sh-img", el).onchange = () => api("PATCH", `${P}/shots/${id}`, prompts()).then(() => toast("Prompt saved"));
    $(".sh-mot", el).onchange = () => api("PATCH", `${P}/shots/${id}`, prompts()).then(() => toast("Prompt saved"));
    const fb = () => $(".sh-fb", el).value.trim();
    const rd = $(".sh-redraw", el);
    if (rd) rd.onclick = () => confirm(`Reject the image of shot ${id} (it is kept), then redraw?${data.stage !== "images" ? " A video clip it has is kept in video/kept." : ""}`)
      && act(() => api("POST", `${P}/shots/${id}/image/reject`, { feedback: fb(), prompt: $(".sh-img", el).value }), `Rejected (kept). Redrawing ${id}…`);
    const tk = $(".sh-talk", el);
    if (tk) tk.onclick = () => confirm(`Buy a talking clip for shot ${id}, about ${money(+tk.dataset.usd)}? The character's studio voice is used; earlier clips are kept.\n\nCheck first that their face is clearly seen in this shot's picture - lips can't be matched on a face turned away.`)
      && act(() => api("POST", `${P}/shots/${id}/talk`, { usd: +tk.dataset.usd }), `Making the talking clip of ${id}…`);
    const tu = $(".sh-talk-use", el);
    if (tu) tu.onclick = () => act(() => api("POST", `${P}/shots/${id}/talk/use`, { use: tu.dataset.use === "1" }),
      "Saved - re-assemble to see it in the video");
    const rc = $(".sh-reclip", el);
    if (rc) rc.onclick = () => confirm(`Reject the clip of shot ${id} and make a new one? The old clip is kept in video/kept.`)
      && act(() => api("POST", `${P}/shots/${id}/clip/reject`, { feedback: fb(), prompt: $(".sh-mot", el).value }), `Rejected (kept). Animating ${id}…`);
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

