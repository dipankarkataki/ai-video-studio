// The project list.
// ------------------------------------------------------------------ sidebar

let PROJECTS = [];
async function loadSidebar() {
  const list = await api("GET", "/api/projects");
  PROJECTS = list;
  $("#projectList").innerHTML = list.length
    ? list.map((p) => `
      <div class="proj ${p.slug === current ? "active" : ""}" data-slug="${esc(p.slug)}">
        <div class="t">${p.kind === "series" ? "🧩 " : p.part_of ? "↳ " : ""}${esc(p.title_hi || p.topic)}</div>
        <div class="s">${p.kind === "series" ? (p.stage === "done" ? "✓ Complete video" : `Long video · ${p.parts} parts`) : esc(stageLabel(p.stage))}${p.part_of ? ` · part ${p.part_of.k}/${p.part_of.n}` : ""}${p.job?.state === "running" ? " · ⏳" : ""}${p.job?.state === "error" ? " · ⚠️" : ""}${p.job?.state === "paused" ? " · ⏸" : ""}</div>
      </div>`).join("")
    : `<div class="meta">No videos yet.</div>`;
  $$(".proj").forEach((el) => (el.onclick = () => openProject(el.dataset.slug)));
}

function stageLabel(stage) {
  return (STAGES[STAGE_INDEX[stage] ?? 0] || [])[1] || stage;
}

async function loadSystem() {
  SYS = await api("GET", "/api/system");
  $("#systemStatus").innerHTML = `
    Gemini key: ${SYS.gemini_key ? "✅" : "❌ missing"}<br>
    Subtitle burn-in: ${SYS.can_burn_subtitles ? "✅" : "- (.srt only)"}<br>
    Video: ${SYS.stills_mode ? "free stills (zoom/pan)" : "AI clips (paid)"}<br>
    <span title="${esc(JSON.stringify(SYS.models, null, 1))}">Models ⓘ</span>`;
}

