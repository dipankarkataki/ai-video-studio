// Narrator ⇄ characters: beats editor and voice casting.
// ------------------------------------------------------------------ beats: narrator ⇄ characters + sound effects

const NARR = "narrator";
const chars = () => data?.script?.characters || [];
const beatsOf = (s) => (s.beats && s.beats.length ? s.beats
  : [{ kind: "line", speaker: NARR, text_hi: s.narration_hi || "", emotion: "" }]);
const speakerName = (id) => (id === NARR ? "Narrator" : (chars().find((c) => c.id === id) || {}).name || id);

function beatRow(b) {
  const isFx = b.kind === "sfx";
  const opts = [[NARR, "🎙️ Narrator"], ...chars().map((c) => [c.id, `🎭 ${c.name}`]), ["__sfx", "🔊 Sound effect"]];
  const sel = `<select class="b-sp">${opts.map(([v, l]) => `<option value="${esc(v)}" ${(isFx ? "__sfx" : b.speaker) === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const tools = `<span class="b-tools"><button type="button" class="small b-up" title="Move up">↑</button><button type="button" class="small b-down" title="Move down">↓</button><button type="button" class="small b-del" title="Remove">✕</button></span>`;
  if (isFx) {
    const r = b.resolved || {};
    const st = r.missing ? `<a class="badge failed" href="#library/sounds" target="_blank" rel="noopener" title="No clean match yet - Library → Sounds → Sounds not found: find a similar one or upload your recording">not found ›</a>`
      : r.path && r.similar ? `<span class="badge running" title="The exact sound wasn't available - a similar one is used: ${esc(r.heard || r.title || "")}">≈ similar</span>`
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
      return `<div class="bv sfx">${t}🔊 <i>${esc(b.sound_en)}</i> ${r.missing ? `<span class="badge failed">not found - skipped</span>`
        : r.similar ? `<span class="badge running" title="The exact sound wasn't available - a similar one is used: ${esc(r.heard || r.title || "")}">≈ similar</span>` : ""}</div>`;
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
      <div class="row" style="gap:6px"><select class="cast-sel grow">${c.voice ? "" : `<option value="">(cast automatically when recording)</option>`}${voiceOptions(c.voice || "", data.settings.genre, videoLang(data.settings))}</select>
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

