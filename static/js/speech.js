// Does the voice match the captions? A check by the speech model on this computer. It only flags lines.
let SPEECH = { key: null, view: null };

const speechKey = () => `${data.slug}:${(data.script?.scenes || []).map((s) => s.audio_v || 0).join(",")}:${data.speech_check?.at || 0}`;

function speechCard() {
  return `<div id="speechBox">${speechBody()}</div>`;
}

function speechBody() {
  const v = SPEECH.key === speechKey() ? SPEECH.view : null;
  if (!v || !v.voiced) return "";
  const r = v.result;
  return `<div class="card"><div class="row" style="flex-wrap:wrap"><b>👂 Voice against captions</b><span class="grow"></span>
      <button class="small" id="speechRun" ${!v.available || busy() ? "disabled" : ""}>${r ? "Check again" : "Check the voice"}</button></div>
    <div class="meta">${v.available ? "Listens on this computer, free. Speech recognition makes mistakes: a flag means listen to the line." : esc(v.note)}</div>
    ${r ? `<div class="meta">${r.flagged.length ? `${r.flagged.length} of ${r.lines} lines to listen to` : `All ${r.lines} lines sounded like their captions`}${v.current ? "" : " (recordings have changed since this check)"}</div>
      ${r.flagged.map((f) => `<div class="cont-row"><div><b>Scene ${f.scene} · line ${f.line + 1}</b><div class="hi">Caption: ${esc(f.written)}</div><div class="meta">Heard: ${esc(f.heard || "nothing")}</div></div></div>`).join("")}` : ""}</div>`;
}

async function loadSpeech() {
  if (!$("#speechBox")) return;
  const slug = data.slug, key = speechKey();
  if (SPEECH.key !== key) {
    try {
      const view = await api("GET", `/api/projects/${encodeURIComponent(slug)}/speech-check`);
      if (data.slug !== slug) return;
      SPEECH = { key, view };
    } catch (e) { return; }
    const box = $("#speechBox");
    if (box) box.innerHTML = speechBody();
  }
  const run = $("#speechRun");
  if (run) run.onclick = () => act(() => api("POST", `/api/projects/${encodeURIComponent(slug)}/speech-check`), "Listening to the voice…");
}
