// Long videos: the main project with its parts.
// ------------------------------------------------------------------ long video: the main project

function renderParts() {
  const s = data.series;
  const stageOf = (slug) => (PROJECTS.find((p) => p.slug === slug) || {}).stage;
  const ready = (k) => { // part k can start: part k-1 exists and its script is approved
    if (k === 1) return true;
    const prev = s.parts[k - 2];
    return !!prev.slug && (prev.status === "done" || !["research", "script", undefined].includes(stageOf(prev.slug)));
  };
  const rows = s.parts.map((p) => {
    const st = p.status === "done" ? `<span class="badge done">approved</span>`
      : p.slug ? `<span class="badge running">${esc(stageLabel(stageOf(p.slug) || "research"))}</span>`
      : `<span class="badge">waiting</span>`;
    const what = s.outline ? `<div class="meta">${esc(s.outline[p.k - 1]?.title_en || "")} - ${esc(s.outline[p.k - 1]?.covers || "")}</div>`
      : s.texts ? `<div class="meta hi">${esc((s.texts[p.k - 1] || "").slice(0, 140))}…</div>` : "";
    return `<div class="card"><div class="row"><b>भाग ${p.k}</b><span class="grow"></span>${st}
        ${p.slug ? `<button class="small" data-openpart="${esc(p.slug)}">${p.status === "done" ? "Open" : "Continue"} part ${p.k} ›</button>`
          : `<button class="small ${ready(p.k) ? "primary" : ""}" data-startpart="${p.k}" ${ready(p.k) && !busy() ? "" : "disabled"}>▶ Start part ${p.k}</button>`}</div>${what}
      ${!p.slug && !ready(p.k) ? `<div class="meta">You can start it once part ${p.k - 1}'s script is approved (it continues from there and inherits the voices, characters and look).</div>` : ""}</div>`;
  }).join("");
  const allDone = s.parts.every((p) => p.status === "done" || p.status === "joined");
  const left = s.parts.filter((p) => p.status !== "done" && p.status !== "joined").map((p) => p.k);
  return `
    <div class="card"><b>🧩 Long video - ${s.n} parts</b> (${data.settings.duration_min} min in total)
      <div class="meta">Each part goes through the usual steps and approvals, one after another, keeping the same narrator,
      character voices and look. When the last part is approved, they are joined into <b>one complete video</b>: the intro
      and title once at the start, the ending once at the end, one set of subtitles, chapters, YouTube kit and thumbnails.
      The part projects are then removed (their scripts are kept here).</div></div>
    ${rows}
    ${footer(`<span class="grow meta">${allDone ? "All parts are approved - merge them into the complete video."
        : `Merge becomes available when every part's final video is approved (waiting for part ${left.join(", ")}).`}</span>
      <button class="primary" id="mergeParts" ${allDone && !busy() ? "" : "disabled"}>🔗 Merge all parts → complete video</button>`)}`;
}
