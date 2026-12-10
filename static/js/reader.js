// Read the whole script as one page (read-only). Free: it only lays out what is already there.
// ------------------------------------------------------------------ script reader

const READER_OPTS = { scenes: true, speakers: true, sound: false, visuals: false };
const READER_LABELS = { scenes: "Scene numbers", speakers: "Speaker names", sound: "Delivery & sounds", visuals: "Visuals" };
try { Object.assign(READER_OPTS, JSON.parse(localStorage.getItem("reader-opts") || "{}")); } catch { /* defaults */ }

// the editor on screen wins, so edits that aren't saved yet can be read too
const readerScript = () => ($(".scene-edit") ? { ...data.script, ...collectScript() } : data.script);

function readerFacts(sc) {
  const words = sc.scenes.reduce((n, s) => n + String(s.narration_hi || "").split(/\s+/).filter(Boolean).length, 0);
  const secs = sc.scenes.reduce((n, s) => n + (s.scene_duration || s.est_seconds || 0), 0);
  return `${sc.scenes.length} scenes · ${words} words${secs ? ` · about ${(secs / 60).toFixed(1)} min` : ""}`;
}

const readerName = (sc, id) => (id === NARR ? "Narrator" : (sc.characters || []).find((c) => c.id === id)?.name || id);

// consecutive lines of one speaker are one block, so narration flows as prose
function readerBlocks(scene) {
  const out = [];
  beatsOf(scene).forEach((b) => {
    if (b.kind === "sfx") {
      if (READER_OPTS.sound) out.push({ sfx: b.sound_en });
      return;
    }
    const text = READER_OPTS.sound && b.emotion ? `(${b.emotion}) ${b.text_hi}` : b.text_hi;
    const last = out[out.length - 1];
    if (last && last.speaker === b.speaker) last.text.push(text);
    else out.push({ speaker: b.speaker, text: [text] });
  });
  return out;
}

function readerPage(sc) {
  return `<h1 class="hi">${esc(sc.title_hi || data.topic)}</h1>
    <div class="meta">${esc(readerFacts(sc))}</div>
    ${sc.scenes.map((s, i) => `<section>
      ${READER_OPTS.scenes ? `<h2>Scene ${i + 1}</h2>` : ""}
      ${READER_OPTS.visuals && s.visual_en ? `<p class="rd-vis">${esc(s.visual_en)}</p>` : ""}
      ${readerBlocks(s).map((b) => (b.sfx !== undefined ? `<p class="rd-sfx">[ ${esc(b.sfx)} ]</p>`
        : `<p class="hi ${b.speaker === NARR ? "" : "rd-char"}">${READER_OPTS.speakers && b.speaker !== NARR
          ? `<b>${esc(readerName(sc, b.speaker))}:</b> ` : ""}${esc(b.text.join(" "))}</p>`)).join("")}
    </section>`).join("")}`;
}

function readerText(sc) {
  const scenes = sc.scenes.map((s, i) => [
    ...(READER_OPTS.scenes ? [`— Scene ${i + 1} —`] : []),
    ...(READER_OPTS.visuals && s.visual_en ? [`[Visual: ${s.visual_en}]`] : []),
    ...readerBlocks(s).map((b) => (b.sfx !== undefined ? `[ ${b.sfx} ]`
      : `${READER_OPTS.speakers && b.speaker !== NARR ? `${readerName(sc, b.speaker)}: ` : ""}${b.text.join(" ")}`)),
  ].join("\n"));
  return [sc.title_hi || data.topic, ...scenes].join("\n\n");
}

function closeReader() {
  const r = $("#reader");
  if (!r) return;
  r.remove();
  document.body.classList.remove("reading");
  r._from?.focus?.();
}

function openReader(from) {
  if (!data?.script?.scenes?.length) return;
  closeReader();
  const sc = readerScript();
  const r = document.createElement("div");
  r.id = "reader";
  r._from = from;
  r.setAttribute("role", "dialog");
  r.setAttribute("aria-modal", "true");
  r.setAttribute("aria-label", "Full script");
  r.innerHTML = `<div class="rd-bar">
      ${Object.entries(READER_LABELS).map(([k, label]) =>
        `<label class="check"><input type="checkbox" data-rd="${k}" ${READER_OPTS[k] ? "checked" : ""}> ${label}</label>`).join("")}
      <span class="grow"></span>
      <button class="small" id="rdCopy">📋 Copy</button>
      <button class="small" id="rdPrint">🖨 Print / PDF</button>
      <button class="small primary" id="rdClose">✕ Close</button>
    </div>
    <article class="rd-page" tabindex="-1">${readerPage(sc)}</article>`;
  document.body.appendChild(r);
  document.body.classList.add("reading");
  $$("[data-rd]", r).forEach((box) => (box.onchange = () => {
    READER_OPTS[box.dataset.rd] = box.checked;
    try { localStorage.setItem("reader-opts", JSON.stringify(READER_OPTS)); } catch { /* not important */ }
    $(".rd-page", r).innerHTML = readerPage(sc);
  }));
  $("#rdClose", r).onclick = closeReader;
  $("#rdPrint", r).onclick = () => window.print();
  $("#rdCopy", r).onclick = async () => {
    try { await navigator.clipboard.writeText(readerText(sc)); toast("Script copied"); }
    catch { toast("⚠️ Couldn't copy here - select the text instead"); }
  };
  $(".rd-page", r).focus({ preventScroll: true });   // keys scroll the page, title stays in view
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-readscript]");
  if (b) openReader(b);
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeReader(); });
window.addEventListener("hashchange", closeReader);
