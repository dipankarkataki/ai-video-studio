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
  if (editing.id) { renderCharacters(editing); renderWorld(editing); }
}

function renderChannelForm(c) {
  const isNew = !c.id;
  const genre = c.genre || SYS.genres[0].id;
  const field = ([k, label, kind, ph]) => `<label>${label}</label>` + (kind === "textarea"
    ? `<textarea data-f="${k}" rows="3" placeholder="${esc(ph)}">${esc(c[k] || "")}</textarea>`
    : `<input data-f="${k}" value="${esc(c[k] || "")}" placeholder="${esc(ph)}">`);
  const media = (k, label, accept, shape = "width:44px;height:30px;object-fit:cover;border-radius:6px", note = "") => `<div class="srow" style="padding:12px 16px">
      ${c[k] ? (k === "logo" || k === "narrator" ? `<img src="${esc(c[k].url)}" style="${esc(shape)}">` : `<span class="fi" style="width:44px;height:30px;border-radius:6px;background:var(--panel2);display:grid;place-items:center">🎞</span>`)
        : `<span style="width:44px;height:30px;border-radius:6px;border:1px dashed var(--line)"></span>`}
      <div class="grow"><b>${label}</b>${c[k]?.seconds ? `<span class="meta">${c[k].seconds}s</span>` : ""}<span class="meta">${esc(note)}</span></div>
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
      ${isNew ? "" : `<div class="card" id="chCast"><h3>🎭 Characters</h3><div class="meta">Loading…</div></div>`}
      ${isNew ? "" : `<div class="card" id="chWorld"><h3>📍 Places and props</h3><div class="meta">Loading…</div></div>`}
      <div class="card"><h3>Every video</h3>${CH_FIELDS.slice(6).map(field).join("")}</div>
      <div class="row"><span class="grow"></span>${isNew ? "" : `<button class="danger ghost" id="chDel">Delete channel</button>`}
        <button class="primary" id="chSave">${isNew ? "Create channel" : "Save"}</button></div></div>
    <div class="side-col" style="top:calc(var(--top) + 20px)">
      <div class="card flush"><div class="card-head">Brand assets</div>
        ${isNew ? `<div class="meta" style="padding:14px 16px">Save the channel first, then add its logo, intro, ending and narrator face.</div>`
          : media("logo", "Logo", "image/png,image/jpeg,image/webp") + media("intro", "Intro", "video/*") + media("outro", "Ending", "video/*") + media("narrator", "Narrator face", "image/png,image/jpeg,image/webp", "width:30px;height:30px;object-fit:cover;border-radius:50%",
              c.narrator ? "Lip-synced in a circle in the corner of every video" : "A face that narrates every video in a corner circle (optional)")}</div>
      ${isNew ? "" : `<div class="card"><h3>YouTube channel</h3><div id="chYt" class="meta">Loading…</div></div>`}
      <div class="card"><h3>Voice</h3><div class="row" style="flex-wrap:nowrap"><select data-f="voice" id="chVoice" class="grow">
        <option value="">Use the genre's best voice</option>${voiceOptions(c.voice || "", genre, c.language || styleLang(c.language_style))}</select><button class="small" id="chHear">▶</button></div>
        <audio id="chAudio" hidden></audio>
        <div class="meta" style="margin-top:8px">Pronunciation fixes are set per video (Voice &amp; audio tab) and learned by the Video Assistant.</div></div>
      <div class="card"><h3>Defaults</h3>
        <label>Genre</label><select data-f="genre">${SYS.genres.map((g) => `<option value="${g.id}" ${g.id === genre ? "selected" : ""}>${esc(g.label)}</option>`).join("")}</select>
        <label>Language</label><select data-f="language_style" id="chStyle">${styleOptions(c.language_style || "conversational", c.language)}</select>
        <div class="meta" style="margin:-4px 0 8px">The style sets the videos' language: Hindi or English.</div>
        <label>Video orientation</label><select data-f="orientation">${[["", "As in Settings"], ["vertical", "Vertical 9:16 (Shorts, Reels)"], ["horizontal", "Horizontal 16:9"]]
          .map(([v, l]) => `<option value="${v}" ${v === (c.orientation || "") ? "selected" : ""}>${l}</option>`).join("")}</select>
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
  const chLang = () => styleLang($("#chStyle").value);
  $$("#chForm [data-f=genre]").forEach((s) => (s.onchange = () => { $("#chVoice").innerHTML = `<option value="">Use the genre's best voice</option>` + voiceOptions($("#chVoice").value, s.value, chLang()); }));
  $("#chStyle").onchange = () => { $("#chVoice").innerHTML = `<option value="">Use the genre's best voice</option>` + voiceOptions($("#chVoice").value, $("#chForm [data-f=genre]").value, chLang()); };
  const use = $("#chUse");
  if (use) use.onclick = () => { localStorage.setItem("lastChannel", c.id); location.hash = "#new"; };
  $("#chSave").onclick = async () => {
    const body = collect();
    body.language = styleLang(body.language_style);     // EN: the style chooses the videos' language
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
      const d = await api("POST", "/api/channels/draft", { name: b.name, handle: b.handle, notes: $("#chNotes").value, language: chLang() });
      for (const [k, v] of Object.entries(d)) { const el = $(`#chForm [data-f="${k}"]`); if (el && v && (!el.value.trim() || k === "genre")) el.value = v; }
      toast(d.found_online ? "Drafted using what Google found - check and edit, then Save" : "Drafted from the name and your notes - check and edit, then Save");
    } catch (e) { toast("⚠️ " + e.message); }
    btn.disabled = false; btn.textContent = "✦ Draft with AI";
  };
  $("#chHear").onclick = async () => {
    const v = $("#chVoice").value || (SYS.genres.find((g) => g.id === $("#chForm [data-f=genre]").value) || {}).voice;
    try { const r = await api("POST", "/api/voice-preview", { voice: v, ...previewText(chLang()) }); const a = $("#chAudio"); a.src = r.url; a.play(); }
    catch (e) { toast("⚠️ " + e.message); }
  };
  const del = $("#chDel");
  if (del) del.onclick = async () => {
    if (!confirm(`Delete the channel "${c.name}" with its logo, intro, ending, characters, places and props? Videos already made are not affected.`)) return;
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
// ---------------- the channel's character library: save a video's character once, use it in any new video
let chEditingChar = null;

async function renderCharacters(channel) {
  const base = `/api/channels/${channel.id}`;
  let lib, src;
  try { [lib, src] = await Promise.all([api("GET", `${base}/characters`), api("GET", `${base}/character-sources`)]); }
  catch (e) { toast("⚠️ " + e.message); return; }
  const box = $("#chCast");
  if (!box || editing?.id !== channel.id) return;
  const videos = src.videos;
  const picked = $("#ccVideo")?.value;
  const options = (list, now, blank) => list.map((v) => `<option value="${v}" ${v === now ? "selected" : ""}>${v || blank}</option>`).join("");
  const form = (c) => `<div class="cast-form">
      <label>Name</label><input data-c="name" value="${esc(c.name)}">
      <label>Description (English, used to draw)</label><textarea data-c="description_en" rows="3">${esc(c.description_en || "")}</textarea>
      ${Object.entries(lib.fields).map(([k, label]) => `<label>${esc(label)}</label><input data-look="${esc(k)}" value="${esc(c.appearance?.[k] || "")}">`).join("")}
      <label>Other outfits, one per line as “name: what they wear”</label><textarea data-outfits rows="3" placeholder="wedding: a red silk sari with gold jewellery">${esc(variantText(c.outfits))}</textarea>
      <label>Never draw with</label><input data-c="avoid" value="${esc(c.avoid || "")}" placeholder="e.g. glasses, a beard, modern clothes">
      <label>Personality (how they sound)</label><input data-c="personality" value="${esc(c.personality || "")}">
      <div class="row"><div class="grow"><label>Gender</label><select data-c="gender">${options(["", "male", "female"], c.gender, "-")}</select></div>
        <div class="grow"><label>Age</label><select data-c="age">${options(["", "child", "young", "adult", "old"], c.age, "-")}</select></div></div>
      <label>Voice</label><select data-c="voice"><option value="">Cast when recording</option>${voiceOptions(c.voice || "", channel.genre || SYS.genres[0].id, channel.language || styleLang(channel.language_style))}</select>
      <div class="meta" style="margin-top:6px">Changes apply to new videos only. The sheet is not redrawn.</div>
      <div class="row" style="margin-top:8px"><button class="small primary cc-save">Save character</button><button class="small ghost cc-cancel">Cancel</button></div></div>`;
  const card = (c) => `<div class="cast-card" data-eid="${esc(c.id)}">
      <div class="cast-sheet">${c.sheet_url ? `<a href="${esc(c.sheet_url)}" target="_blank" rel="noopener"><img src="${esc(c.sheet_url)}" alt="Turnaround sheet of ${esc(c.name)}" loading="lazy"></a>` : `<span class="meta">No sheet yet</span>`}</div>
      <div class="cast-body"><b>${esc(c.name)}</b>
        <div class="meta">${esc([c.gender, c.age, c.voice ? "voice " + c.voice : "voice chosen when recording", c.face_url ? "expression sheet" : "no expression sheet"].filter(Boolean).join(" · "))}</div>
        <div class="row" style="margin-top:6px"><button class="small cc-edit">Edit</button><button class="small danger ghost cc-del">Remove</button></div></div>
      ${chEditingChar === c.id ? form(c) : ""}</div>`;
  box.innerHTML = `<h3>🎭 Characters</h3>
    <div class="meta">Save characters from your videos, then pick them on New video: same look, same voice, nothing redrawn or re-cast.</div>
    <div class="cast-grid">${lib.characters.map(card).join("") || `<div class="meta">No characters saved yet.</div>`}</div>
    ${videos.length ? `<label>Add from a video</label>
      <select id="ccVideo">${videos.map((v) => `<option value="${esc(v.slug)}" ${v.slug === picked ? "selected" : ""}>${v.this_channel ? "" : "(another channel) "}${esc(v.title || v.slug)}</option>`).join("")}</select>
      <div id="ccList"></div>` : `<div class="meta">No video has characters yet.</div>`}`;
  const again = () => renderCharacters(channel);
  const listFrom = () => {
    const v = videos.find((x) => x.slug === $("#ccVideo").value);
    $("#ccList").innerHTML = v.characters.map((c) => `<div class="row cc-row" data-cid="${esc(c.id)}"><span class="grow">${esc(c.name)} <span class="meta">${c.has_sheet ? "" : "no sheet in this video"}</span></span>
      <button class="small cc-add">${c.saved ? "Update from this video" : "Save to library"}</button></div>`).join("");
    $$("#ccList .cc-row").forEach((row) => (row.querySelector(".cc-add").onclick = async () => {
      const c = v.characters.find((x) => x.id === row.dataset.cid);
      if (c.saved && !confirm(`Replace the library's ${c.name} with this video's version?`)) return;
      try { await api("POST", `${base}/characters/import`, { project: v.slug, character: c.id, replace: c.saved }); toast(`${c.name} saved to the library`); }
      catch (e) { toast("⚠️ " + e.message); }
      again();
    }));
  };
  if (videos.length) { $("#ccVideo").onchange = listFrom; listFrom(); }
  $$("#chCast .cast-card").forEach((el) => {
    const c = lib.characters.find((x) => x.id === el.dataset.eid);
    $(".cc-edit", el).onclick = () => { chEditingChar = chEditingChar === c.id ? null : c.id; again(); };
    $(".cc-del", el).onclick = async () => {
      if (!confirm(`Remove ${c.name} from the library? Videos already made keep their own copy.`)) return;
      try { await api("DELETE", `${base}/characters/${c.id}`); } catch (e) { toast("⚠️ " + e.message); }
      again();
    };
    const save = $(".cc-save", el), cancel = $(".cc-cancel", el);
    if (cancel) cancel.onclick = () => { chEditingChar = null; again(); };
    if (save) save.onclick = async () => {
      const body = Object.fromEntries($$("[data-c]", el).map((x) => [x.dataset.c, x.value]));
      body.appearance = Object.fromEntries($$("[data-look]", el).map((x) => [x.dataset.look, x.value]));
      body.outfits = variantRows($("[data-outfits]", el).value);
      try { await api("PUT", `${base}/characters/${c.id}`, body); chEditingChar = null; toast("Character saved"); again(); }
      catch (e) { toast("⚠️ " + e.message); }
    };
  });
}
/* ---------- saved places and props, with named variants ---------- */
const variantText = (rows) => (rows || []).map((v) => `${v.name}: ${v.description}`).join("\n");
const variantRows = (text) => text.split("\n").filter((l) => l.trim()).map((l) => {
  const at = l.indexOf(":");
  return at < 0 ? { name: l.trim(), description: "" } : { name: l.slice(0, at).trim(), description: l.slice(at + 1).trim() };
});
let chEditingPlace = null;     // an entry's id, "new", or nothing

async function renderWorld(channel) {
  const base = `/api/channels/${channel.id}/world`;
  let entries;
  try { entries = (await api("GET", base)).entries; } catch (e) { toast("⚠️ " + e.message); return; }
  const box = $("#chWorld");
  if (!box || editing?.id !== channel.id) return;
  const form = (e) => `<div class="cast-form">
      <label>Kind</label><select data-w="kind" ${e.id ? "disabled" : ""}><option value="location">Place</option><option value="prop" ${e.kind === "prop" ? "selected" : ""}>Prop</option></select>
      <label>Name</label><input data-w="name" value="${esc(e.name || "")}" placeholder="the village well">
      <label>Usual look (English)</label><textarea data-w="description" rows="2" placeholder="an old stone well under a neem tree">${esc(e.description || "")}</textarea>
      <label>Variants, one per line as “name: how it looks then”</label><textarea data-variants rows="3" placeholder="after rain: wet stones and puddles around the well">${esc(variantText(e.variants))}</textarea>
      <div class="row" style="margin-top:8px"><button class="small primary cw-save">Save</button><button class="small ghost cw-cancel">Cancel</button></div></div>`;
  const row = (e) => `<div class="cast-card" data-eid="${esc(e.id)}"><div class="cast-body"><b>${e.kind === "prop" ? "🔸" : "📍"} ${esc(e.name)}</b>
      <div class="meta">${esc(e.description)}</div>
      ${e.variants.length ? `<div class="meta">Variants: ${esc(e.variants.map((v) => v.name).join(", "))}</div>` : ""}
      <div class="row" style="margin-top:6px"><button class="small cw-edit">Edit</button><button class="small danger ghost cw-del">Remove</button></div></div>
      ${chEditingPlace === e.id ? form(e) : ""}</div>`;
  box.innerHTML = `<h3>📍 Places and props</h3>
    <div class="meta">Every new video of this channel may use these. The shot planner picks them by name, with no extra AI call.</div>
    <div class="cast-grid">${entries.map(row).join("") || `<div class="meta">Nothing saved yet.</div>`}</div>
    ${chEditingPlace === "new" ? `<div class="cast-card" data-eid="">${form({})}</div>` : `<button class="small cw-new">Add a place or prop</button>`}`;
  const again = () => renderWorld(channel);
  const add = $(".cw-new", box);
  if (add) add.onclick = () => { chEditingPlace = "new"; again(); };
  $$("#chWorld .cast-card").forEach((el) => {
    const e = entries.find((x) => x.id === el.dataset.eid);
    if (e) {
      $(".cw-edit", el).onclick = () => { chEditingPlace = chEditingPlace === e.id ? null : e.id; again(); };
      $(".cw-del", el).onclick = async () => {
        if (!confirm(`Remove ${e.name} from the library? Videos already made keep their own copy.`)) return;
        try { await api("DELETE", `${base}/${e.id}`); } catch (err) { toast("⚠️ " + err.message); }
        again();
      };
    }
    const save = $(".cw-save", el), cancel = $(".cw-cancel", el);
    if (cancel) cancel.onclick = () => { chEditingPlace = null; again(); };
    if (save) save.onclick = async () => {
      const body = Object.fromEntries($$("[data-w]", el).map((x) => [x.dataset.w, x.value]));
      save.disabled = true;
      try {
        body.variants = variantRows($("[data-variants]", el).value);
        await api(e ? "PUT" : "POST", e ? `${base}/${e.id}` : base, body);
        chEditingPlace = null; toast("Saved"); again();
      } catch (err) { save.disabled = false; toast("⚠️ " + err.message); }
    };
  });
}
window.renderChannelsPage = renderChannelsPage;
