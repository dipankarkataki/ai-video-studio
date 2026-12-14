// Music per scene, and what you record about each music file (source, licence, moods).
async function loadMusic() {
  if (!$("[data-music]")) return;
  let files;
  try { files = (await api("GET", "/api/library/music")).files; } catch (e) { return; }
  $$("[data-music]").forEach((el) => {
    const sc = data.script?.scenes.find((s) => s.id === +el.dataset.music);
    if (!sc || !files.length) return;
    const now = sc.music || "";
    el.innerHTML = `<label class="inline">🎵 <select aria-label="Music of scene ${sc.id}" ${busy() ? "disabled" : ""}>
      <option value="">By mood, else the usual</option><option value="none" ${now === "none" ? "selected" : ""}>No music</option>
      ${files.map((m) => `<option value="${esc(m.file)}" ${now === m.file ? "selected" : ""}>${esc(m.file)}${m.licensed ? "" : " (no licence recorded)"}</option>`).join("")}</select></label>`;
    el.querySelector("select").onchange = (e) =>
      act(() => api("PATCH", `/api/projects/${encodeURIComponent(data.slug)}/scenes/${sc.id}/music`, { file: e.target.value || null }),
        "Saved - re-make the video to hear it");
  });
}

async function loadMusicInfo() {
  if (!$("[data-minfo]")) return;
  let files;
  try { files = (await api("GET", "/api/library/music")).files; } catch (e) { toast("⚠️ " + e.message); return; }
  $$("[data-minfo]").forEach((el) => {
    const m = files.find((x) => x.file === el.dataset.minfo);
    if (!m) return;
    el.innerHTML = `<input data-k="source" value="${esc(m.source)}" placeholder="Where it came from" aria-label="Source">
      <input data-k="licence" value="${esc(m.licence)}" placeholder="Licence" aria-label="Licence">
      <input data-k="moods" value="${esc(m.moods)}" placeholder="Moods, e.g. tense, calm" aria-label="Moods">
      <button class="small">Save</button>${m.licensed ? `<span class="badge done">✓ licence recorded</span>` : `<span class="meta">no licence recorded</span>`}`;
    el.querySelector("button").onclick = async () => {
      const body = { file: m.file };
      $$("[data-k]", el).forEach((i) => (body[i.dataset.k] = i.value));
      try { await api("PUT", "/api/library/music-info", body); toast("Saved"); loadMusicInfo(); }
      catch (e) { toast("⚠️ " + e.message); }
    };
  });
}
