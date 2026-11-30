// 📺 Channels page: the channel list on the left, the selected channel's profile on the right.
const CH_FIELDS = [
  ["name", "Channel name *", "input", "e.g. Gyaan Yatra"],
  ["handle", "YouTube handle", "input", "@GyaanYatra"],
  ["about", "About", "textarea", "Mission, topics, what makes it different"],
  ["audience", "Audience", "textarea", "Age, interests, region, how much they already know"],
  ["tone", "Tone & voice", "textarea", "e.g. warm, never sensational; calls viewers 'दोस्तों'"],
  ["visual_style", "Visual brand", "textarea", "Look of images & thumbnails, colours, recurring mascot…"],
  ["cta", "Ending call to action", "input", "e.g. वीडियो पसंद आया हो तो लाइक और सब्सक्राइब करें"],
  ["hashtags", "Default hashtags", "input", "#GyaanYatra #Hindi"],
  ["avoid", "Always avoid", "input", "Topics, words or claims this channel never uses"],
];
let editing = null;   // channel shown on the right ({} = a new one)
let chQuery = "";

async function renderChannelsPage() {
  const list = await loadChannels();
  if (editing && editing.id) editing = list.find((c) => c.id === editing.id) || null;
  if (!editing) editing = list[0] || {};
  const shown = list.filter((c) => !chQuery || c.name.toLowerCase().includes(chQuery.toLowerCase()));
  $("#channelsPage").innerHTML = `<div class="ch-layout">
    <div class="ch-list"><input id="chSearch" placeholder="Search" value="${esc(chQuery)}">
      ${shown.map((c) => `<button class="ch-item ${c.id === editing.id ? "on" : ""}" data-chedit="${c.id}">
        ${c.logo ? `<img src="${esc(c.logo.url)}">` : `<span class="av2">${esc((c.name || "?").slice(0, 2).toUpperCase())}</span>`}
        <span class="grow"><b>${esc(c.name)}</b><span class="meta">${esc(((SYS.genres.find((g) => g.id === c.genre) || {}).label || "").replace(/^\S+\s/, ""))}</span></span></button>`).join("")}
      ${!list.length ? `<div class="meta" style="padding:10px">No channels yet.</div>` : ""}</div>
    <div id="chForm"></div></div>`;
  $("#chSearch").oninput = (e) => { chQuery = e.target.value; const p = e.target.selectionStart; renderChannelsPage().then(() => { const s = $("#chSearch"); s.focus(); s.setSelectionRange(p, p); }); };
  $$("[data-chedit]").forEach((b) => (b.onclick = () => { editing = list.find((c) => c.id === b.dataset.chedit); renderChannelsPage(); }));
  const add = $("#addChannel");
  if (add) add.onclick = () => { editing = {}; renderChannelsPage(); };
  renderChannelForm(editing);
}

function renderChannelForm(c) {
  const isNew = !c.id;
  const genre = c.genre || SYS.genres[0].id;
  const field = ([k, label, kind, ph]) => `<label>${label}</label>` + (kind === "textarea"
    ? `<textarea data-f="${k}" rows="3" placeholder="${esc(ph)}">${esc(c[k] || "")}</textarea>`
    : `<input data-f="${k}" value="${esc(c[k] || "")}" placeholder="${esc(ph)}">`);
  const media = (k, label, accept) => `<div class="srow" style="padding:12px 16px">
      ${c[k] ? (k === "logo" ? `<img src="${esc(c[k].url)}" style="width:44px;height:30px;object-fit:cover;border-radius:6px">` : `<span class="fi" style="width:44px;height:30px;border-radius:6px;background:var(--panel2);display:grid;place-items:center">🎞</span>`)
        : `<span style="width:44px;height:30px;border-radius:6px;border:1px dashed var(--line)"></span>`}
      <div class="grow"><b>${label}</b>${c[k]?.seconds ? `<span class="meta">${c[k].seconds}s</span>` : ""}</div>
      ${c[k] ? `<span style="color:var(--ok)">✓</span><button class="small ghost" data-chrm="${k}" title="Remove">✕</button>` : ""}
      <label class="btnlike" style="margin:0"><span class="tag" style="cursor:pointer;padding:5px 10px">${c[k] ? "Replace" : "Upload"}</span><input type="file" accept="${accept}" hidden data-chmedia="${k}"></label></div>`;
  $("#chForm").innerHTML = `
    <div class="row" style="margin-bottom:18px">${c.logo ? `<img src="${esc(c.logo.url)}" style="width:52px;height:52px;border-radius:12px;object-fit:cover">`
      : `<span class="av2" style="width:52px;height:52px;border-radius:12px;font-size:16px">${esc((c.name || "+").slice(0, 3).toUpperCase())}</span>`}
      <div class="grow"><h1 style="margin:0;font-size:24px">${isNew ? "New channel" : esc(c.name)}</h1>${c.handle ? `<div class="meta">${esc(c.handle)}</div>` : ""}</div>
      ${isNew ? "" : `<button id="chUse">New video for this channel</button>`}</div>
    <div class="ch-grid"><div>
      <div class="banner" style="background:var(--violet-soft);border-color:transparent">✦ <span class="grow">Draft this profile from the channel's name/handle and your notes. You review before anything is saved.</span>
        <button class="small" id="chDraft">✦ Draft with AI</button></div>
      <div class="card">
        <div class="row"><div class="grow">${field(CH_FIELDS[0])}</div><div class="grow">${field(CH_FIELDS[1])}</div></div>
        <label>Notes for the AI draft (optional)</label><input id="chNotes" placeholder="e.g. Hindi mythology stories for families, calm and respectful">
        ${field(CH_FIELDS[2])}
        <div class="row" style="align-items:flex-start"><div class="grow">${field(CH_FIELDS[3])}</div><div class="grow">${field(CH_FIELDS[4])}</div></div>
        ${field(CH_FIELDS[5])}</div>
      <div class="card"><h3>Every video</h3>${CH_FIELDS.slice(6).map(field).join("")}</div>
      <div class="row"><span class="grow"></span>${isNew ? "" : `<button class="danger ghost" id="chDel">Delete channel</button>`}
        <button class="primary" id="chSave">${isNew ? "Create channel" : "Save"}</button></div></div>
    <div class="side-col" style="top:calc(var(--top) + 20px)">
      <div class="card flush"><div class="card-head">Brand assets</div>
        ${isNew ? `<div class="meta" style="padding:14px 16px">Save the channel first, then add its logo, intro and ending.</div>`
          : media("logo", "Logo", "image/png,image/jpeg,image/webp") + media("intro", "Intro", "video/*") + media("outro", "Ending", "video/*")}</div>
      ${isNew ? "" : `<div class="card"><h3>YouTube channel</h3><div id="chYt" class="meta">Loading…</div></div>`}
      <div class="card"><h3>Voice</h3><div class="row" style="flex-wrap:nowrap"><select data-f="voice" id="chVoice" class="grow">
        <option value="">Use the genre's best voice</option>${voiceOptions(c.voice || "", genre)}</select><button class="small" id="chHear">▶</button></div>
        <audio id="chAudio" hidden></audio>
        <div class="meta" style="margin-top:8px">Pronunciation fixes are set per video (Voice &amp; audio tab) and learned by the Video Assistant.</div></div>
      <div class="card"><h3>Defaults</h3>
        <label>Genre</label><select data-f="genre">${SYS.genres.map((g) => `<option value="${g.id}" ${g.id === genre ? "selected" : ""}>${esc(g.label)}</option>`).join("")}</select>
        <label>Language</label><select data-f="language_style">${[["conversational", "Conversational Hindi"], ["hinglish", "Hinglish"], ["shuddh", "Shuddh / formal Hindi"]]
          .map(([v, l]) => `<option value="${v}" ${v === (c.language_style || "conversational") ? "selected" : ""}>${l}</option>`).join("")}</select>
        <label>Length (min)</label><input data-f="duration_min" type="number" min="0.5" max="30" step="0.5" value="${c.duration_min || 3}"></div>
    </div></div>`;
  const collect = () => Object.fromEntries($$("#chForm [data-f]").map((el) => [el.dataset.f, el.value]));
  if (!isNew) api("GET", "/api/grow").then((g) => {
    const box = $("#chYt");
    if (!box) return;
    const accs = g.youtube.accounts || [];
    box.innerHTML = accs.length ? `<select id="chYtSel"><option value="">${accs.length === 1 ? `Automatic (${esc(accs[0].title)})` : "- choose -"}</option>
        ${accs.map((a) => `<option value="${esc(a.id)}" ${a.id === c.youtube_channel_id ? "selected" : ""}>${esc(a.title)}${a.can_upload ? "" : " (reconnect to upload)"}</option>`).join("")}</select>
      <div class="meta" style="margin-top:6px">Videos of this channel upload here.</div>`
      : `Connect YouTube on the <a href="#grow">Grow page</a> to upload directly.`;
    const s = $("#chYtSel");
    if (s) s.onchange = async () => {
      try { await api("POST", `/api/channels/${c.id}/youtube`, { youtube_channel_id: s.value || null }); toast("YouTube channel linked"); await loadChannels(); }
      catch (e) { toast("⚠️ " + e.message); }
    };
  }).catch(() => {});
  $$("#chForm [data-f=genre]").forEach((s) => (s.onchange = () => { $("#chVoice").innerHTML = `<option value="">Use the genre's best voice</option>` + voiceOptions($("#chVoice").value, s.value); }));
  const use = $("#chUse");
  if (use) use.onclick = () => { localStorage.setItem("lastChannel", c.id); location.hash = "#new"; };
  $("#chSave").onclick = async () => {
    const body = collect();
    if (!body.name.trim()) return toast("Give the channel a name");
    try {
      const saved = await api(isNew ? "POST" : "PUT", isNew ? "/api/channels" : `/api/channels/${c.id}`, body);
      toast(isNew ? "Channel created - now add its logo, intro and ending" : "Saved");
      editing = saved; renderChannelsPage();
    } catch (e) { toast("⚠️ " + e.message); }
  };
  $("#chDraft").onclick = async () => {
    const b = collect();
    if (!b.name.trim()) return toast("Type the channel name first");
    const btn = $("#chDraft"); btn.disabled = true; btn.textContent = "✦ Drafting…";
    try {
      const d = await api("POST", "/api/channels/draft", { name: b.name, handle: b.handle, notes: $("#chNotes").value });
      for (const [k, v] of Object.entries(d)) { const el = $(`#chForm [data-f="${k}"]`); if (el && v && (!el.value.trim() || k === "genre")) el.value = v; }
      toast(d.found_online ? "Drafted using what Google found - check and edit, then Save" : "Drafted from the name and your notes - check and edit, then Save");
    } catch (e) { toast("⚠️ " + e.message); }
    btn.disabled = false; btn.textContent = "✦ Draft with AI";
  };
  $("#chHear").onclick = async () => {
    const v = $("#chVoice").value || (SYS.genres.find((g) => g.id === $("#chForm [data-f=genre]").value) || {}).voice;
    try { const r = await api("POST", "/api/voice-preview", { voice: v }); const a = $("#chAudio"); a.src = r.url; a.play(); }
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
    toast("Uploaded"); editing = j; renderChannelsPage();
  }));
  $$("[data-chrm]").forEach((b) => (b.onclick = async () => { editing = await api("DELETE", `/api/channels/${c.id}/media/${b.dataset.chrm}`); renderChannelsPage(); }));
}
window.renderChannelsPage = renderChannelsPage;
