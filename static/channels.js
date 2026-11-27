// 📺 Channels page - uses $, $$, esc, api, toast, voiceOptions, voiceName, loadChannels from app.js
const CH_FIELDS = [
  ["name", "Channel name *", "input", "e.g. Gyaan Yatra"],
  ["handle", "YouTube handle or URL", "input", "@GyaanYatra"],
  ["about", "What the channel is about", "textarea", "Mission, topics, what makes it different"],
  ["audience", "Target audience", "textarea", "Age, interests, region, how much they already know"],
  ["tone", "Tone & brand voice", "textarea", "e.g. warm, respectful, never sensational; calls viewers 'दोस्तों'"],
  ["visual_style", "Visual brand", "textarea", "Look of images & thumbnails, colours, recurring mascot…"],
  ["cta", "Call to action (how videos end)", "input", "e.g. वीडियो पसंद आया हो तो लाइक और सब्सक्राइब करें"],
  ["hashtags", "Default hashtags", "input", "#GyaanYatra #Hindi"],
  ["avoid", "Always avoid", "input", "Topics, words or claims the channel never uses"],
];
let editing = null;   // channel being edited (null = list)

async function renderChannelsPage() {
  const list = await loadChannels();
  if (editing !== null) return renderChannelForm(editing);
  $("#channelsPage").innerHTML = `<div class="row"><div class="grow"><h1>📺 Channels</h1>
      <div class="sub">Each channel remembers who it's for, its tone, defaults, logo and intro/ending videos. Pick it when you create a video and everything is filled in - the AI writes for that channel's viewers.</div></div>
      <button class="primary" id="chNew">＋ Add channel</button></div>
    ${list.length ? `<div class="cards">${list.map((c) => `<div class="acard">
        <div class="row">${c.logo ? `<img src="${esc(c.logo.url)}" style="width:44px;height:44px;border-radius:10px;object-fit:cover">` : `<div class="big">📺</div>`}
          <div class="grow"><h3 style="margin:0">${esc(c.name)}</h3><div class="meta">${esc(c.handle || "")}</div></div></div>
        <p class="meta">${esc((c.about || "No description yet").slice(0, 180))}</p>
        <div class="meta">👥 ${esc((c.audience || "-").slice(0, 90))}</div>
        <div style="margin:8px 0"><span class="tag">${esc((SYS.genres.find((g) => g.id === c.genre) || {}).label || c.genre)}</span>
          <span class="tag">🎙️ ${esc(c.voice ? voiceName(c.voice) : "genre default")}</span>
          <span class="tag">${c.intro ? "✓" : "✗"} intro</span><span class="tag">${c.outro ? "✓" : "✗"} ending</span></div>
        <div class="row"><button class="small" data-chedit="${c.id}">✎ Edit</button>
          <a href="#studio" data-chuse="${c.id}"><button class="small primary">🎬 New video for this channel</button></a></div></div>`).join("")}</div>`
      : `<div class="empty">No channels yet. Add one so every video knows who it's for.</div>`}`;
  $("#chNew").onclick = () => { editing = {}; renderChannelForm(editing); };
  $$("[data-chedit]").forEach((b) => (b.onclick = () => { editing = list.find((c) => c.id === b.dataset.chedit); renderChannelForm(editing); }));
  $$("[data-chuse]").forEach((a) => (a.onclick = () => { localStorage.setItem("lastChannel", a.dataset.chuse); setTimeout(() => window.showNew && showNew(), 50); }));
}

function renderChannelForm(c) {
  const isNew = !c.id;
  const genre = c.genre || SYS.genres[0].id;
  const field = ([k, label, kind, ph]) => `<label>${label}</label>` + (kind === "textarea"
    ? `<textarea data-f="${k}" placeholder="${esc(ph)}">${esc(c[k] || "")}</textarea>`
    : `<input data-f="${k}" value="${esc(c[k] || "")}" placeholder="${esc(ph)}">`);
  const media = (k, label, accept) => `<div class="bumper"><b>${label}</b>
      ${c[k] ? (k === "logo" ? `<img src="${esc(c[k].url)}" style="max-width:120px;border-radius:10px">` : `<video controls preload="metadata" src="${esc(c[k].url)}"></video>`)
             : `<div class="empty-sm">Not uploaded</div>`}
      <div class="row"><label class="btnlike">${c[k] ? "Replace" : "Upload"}<input type="file" accept="${accept}" hidden data-chmedia="${k}"></label>
        ${c[k] ? `<button class="small danger" data-chrm="${k}">Remove</button>` : ""}</div></div>`;
  $("#channelsPage").innerHTML = `<div class="row"><div class="grow"><h1>${isNew ? "＋ Add channel" : "✎ " + esc(c.name)}</h1></div>
      <button id="chBack">← All channels</button></div>
    <div class="card">
      <div class="row"><div class="grow">${field(CH_FIELDS[0])}</div><div class="grow">${field(CH_FIELDS[1])}</div></div>
      <div class="row" style="margin-top:8px"><button class="small" id="chDraft">✨ Draft the rest with AI</button>
        <span class="meta">Looks the channel up on Google and suggests a profile from its name/handle and your notes below. You can edit everything.</span></div>
      <label>Your notes for the AI draft (optional)</label><input id="chNotes" placeholder="e.g. Hindi mythology stories for families, calm and respectful">
      ${CH_FIELDS.slice(2).map(field).join("")}
      <div class="row">
        <div class="grow"><label>Default genre</label><select data-f="genre">${SYS.genres.map((g) => `<option value="${g.id}" ${g.id === genre ? "selected" : ""}>${esc(g.label)}</option>`).join("")}</select></div>
        <div class="grow"><label>Language style</label><select data-f="language_style">${[["conversational", "Conversational Hindi"], ["hinglish", "Hinglish"], ["shuddh", "Shuddh / formal Hindi"]]
          .map(([v, l]) => `<option value="${v}" ${v === (c.language_style || "conversational") ? "selected" : ""}>${l}</option>`).join("")}</select></div>
        <div><label>Default length (min)</label><input data-f="duration_min" type="number" min="0.5" max="30" step="0.5" value="${c.duration_min || 3}" style="width:120px"></div>
      </div>
      <label>Default narrator voice</label><div class="row"><select data-f="voice" id="chVoice" class="grow">
        <option value="">Use the genre's best voice</option>${voiceOptions(c.voice || "", genre)}</select>
        <button class="small" id="chHear">▶ Hear</button></div><audio id="chAudio" controls style="display:none;margin-top:6px"></audio>
    </div>
    ${isNew ? `<div class="meta">Save the channel first, then add its logo, intro and ending videos.</div>`
      : `<h2>Logo, intro & ending</h2><div class="bumpers" style="grid-template-columns:repeat(3,1fr)">
          ${media("logo", "Logo", "image/png,image/jpeg,image/webp")}${media("intro", "Intro video", "video/*")}${media("outro", "Ending video", "video/*")}</div>`}
    <div class="row" style="margin-top:16px"><button class="primary" id="chSave">💾 ${isNew ? "Create channel" : "Save changes"}</button>
      <span class="grow"></span>${isNew ? "" : `<button class="danger" id="chDel">🗑️ Delete channel</button>`}</div>`;
  const collect = () => Object.fromEntries($$("[data-f]").map((el) => [el.dataset.f, el.value]));
  $("#chBack").onclick = () => { editing = null; renderChannelsPage(); };
  $$("[data-f=genre]").forEach((s) => (s.onchange = () => { $("#chVoice").innerHTML = `<option value="">Use the genre's best voice</option>` + voiceOptions($("#chVoice").value, s.value); }));
  $("#chSave").onclick = async () => {
    const body = collect();
    if (!body.name.trim()) return toast("Give the channel a name");
    try {
      const saved = await api(isNew ? "POST" : "PUT", isNew ? "/api/channels" : `/api/channels/${c.id}`, body);
      toast(isNew ? "Channel created - now add its logo, intro and ending" : "Saved");
      editing = saved; renderChannelForm(saved); loadChannels();
    } catch (e) { toast("⚠️ " + e.message); }
  };
  $("#chDraft").onclick = async () => {
    const b = collect();
    if (!b.name.trim()) return toast("Type the channel name first");
    const btn = $("#chDraft"); btn.disabled = true; btn.textContent = "✨ Drafting…";
    try {
      const d = await api("POST", "/api/channels/draft", { name: b.name, handle: b.handle, notes: $("#chNotes").value });
      for (const [k, v] of Object.entries(d)) { const el = $(`[data-f="${k}"]`); if (el && v && !el.value.trim()) el.value = v; else if (el && v && k === "genre") el.value = v; }
      toast(d.found_online ? "Drafted using what Google found about the channel - check and edit" : "Drafted from the name and your notes (nothing found online) - check and edit");
    } catch (e) { toast("⚠️ " + e.message); }
    btn.disabled = false; btn.textContent = "✨ Draft the rest with AI";
  };
  $("#chHear").onclick = async () => {
    const v = $("#chVoice").value || (SYS.genres.find((g) => g.id === $("[data-f=genre]").value) || {}).voice;
    try { const r = await api("POST", "/api/voice-preview", { voice: v }); const a = $("#chAudio"); a.style.display = "block"; a.src = r.url; a.play(); }
    catch (e) { toast("⚠️ " + e.message); }
  };
  const del = $("#chDel");
  if (del) del.onclick = async () => {
    if (!confirm(`Delete the channel "${c.name}" with its logo, intro and ending? Videos already made are not affected.`)) return;
    await api("DELETE", `/api/channels/${c.id}`); editing = null; renderChannelsPage();
  };
  $$("[data-chmedia]").forEach((inp) => (inp.onchange = async () => {
    const fd = new FormData(); fd.append("file", inp.files[0]);
    toast("Uploading…");
    const res = await fetch(`/api/channels/${c.id}/media/${inp.dataset.chmedia}`, { method: "POST", body: fd });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) return toast("⚠️ " + (j.detail || res.statusText));
    toast("Uploaded"); editing = j; renderChannelForm(j);
  }));
  $$("[data-chrm]").forEach((b) => (b.onclick = async () => { editing = await api("DELETE", `/api/channels/${c.id}/media/${b.dataset.chrm}`); renderChannelForm(editing); }));
}
window.renderChannelsPage = renderChannelsPage;

// opened directly on #channels: wait until the app has loaded its settings, then draw the page
(async function () {
  while (typeof SYS === "undefined" || !SYS) await new Promise((r) => setTimeout(r, 100));
  if (document.body.dataset.view === "channels") renderChannelsPage();
})();
