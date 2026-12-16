// Intro & ending videos, downloads, background sounds, social thumbnails, the scene editor.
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
    <div class="meta">Changes apply the next time the video is assembled${["review"].includes(data.stage) ? " - click Re-assemble" : ""}. ${data.settings.orientation === "vertical" ? "Use vertical clips: a horizontal intro or ending is left out of a vertical video." : "Any size or shape is fitted to 16:9."} Videos without sound get silence.</div>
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
  const msg = `Move "${name}" to the trash?${data.kind === "series" ? " Its parts go with it." : ""}\n\n`
    + "You can restore it from 🗑️ Trash for 30 days; after that it is removed for good.";
  if (!confirm(msg)) return;
  try {
    await api("DELETE", "/api/projects/" + encodeURIComponent(current));
    toast("Moved to the trash - restore it from 🗑️ Trash");
    current = null;
    await loadOverview();
    location.hash = "#projects";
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

// ------------------------------------------------------------------ choose the thumbnail

async function showThumbChoices() {
  const slug = data.slug, P = `/api/projects/${encodeURIComponent(slug)}`;
  let got;
  try { got = await api("GET", `${P}/thumbnail-choices`); } catch (e) { return; }
  const box = $("#thumbChoices");
  if (!box || data.slug !== slug || !got.choices.length) return;
  box.innerHTML = `<h3 style="margin-top:14px">Choose another picture</h3>
    <div class="meta">Every thumbnail made for this video. Using one is free; YouTube changes only when you upload.</div>
    <div class="thumbs">${got.choices.map((p) => `<figure><img src="${file(p)}" loading="lazy"><figcaption>${p.startsWith("uploads/") ? "Added picture" : p.includes("concept") ? "Concept" : "Earlier version"}
      <button class="small" data-thumb="${esc(p)}" style="float:right" ${busy() ? "disabled" : ""}>Use this</button></figcaption></figure>`).join("")}</div>`;
  $$("[data-thumb]", box).forEach((b) => (b.onclick = () => act(() => api("POST", `${P}/thumbnail`, { path: b.dataset.thumb }), "Thumbnail changed")));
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
    if (!confirm(`Remove scene ${n}?\n\nIts voice-over, images${SYS.stills_mode ? "" : " and clips"} leave the video immediately; their files are kept. You'll need to re-assemble the video.`)) return;
    act(() => api("DELETE", `${P}/scenes/${b.dataset.scene}`), "Scene removed");
  }));
}

