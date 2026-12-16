// BHIM's plan for a video (the Strategist) and the predicted impact of its script, with one-click fixes.

function planCard() {
  const b = data.brief;
  if (!b || !b.promise) return "";
  const hook = (b.hooks || [])[b.best_hook || 0] || {};
  const open = localStorage.getItem("planOpen") === "1";
  return `<details class="card plan" ${open ? "open" : ""} id="planCard"><summary><b>🧠 BHIM's plan</b>
      <span class="meta">${esc(b.promise.slice(0, 110))}</span></summary>
    <dl class="kv" style="margin-top:10px">
      <dt>Viewer wants</dt><dd>${esc(b.viewer_intent || "")}</dd>
      <dt>Angle</dt><dd>${esc(b.angle || "")}</dd>
      <dt>Hook</dt><dd><b>${esc((hook.type || "").replaceAll("_", " "))}</b> - ${esc(hook.idea || "")}<div class="meta">${esc(hook.first_line_hinglish || hook.first_line_hi || "")}</div></dd>
      <dt>Structure</dt><dd>${(b.structure || []).map((s) => `<div><span class="meta">${s.at_percent}%</span> ${esc(s.beat)}</div>`).join("")}</dd>
      <dt>Titles</dt><dd>${(b.titles || []).slice(0, 3).map((t) => `<div>${esc(t.title_hinglish || t.title_hi)}</div>`).join("")}</dd>
      <dt>Thumbnail</dt><dd>${esc(b.thumbnail || "")}</dd>
      <dt>Next video</dt><dd>${esc(b.next_video || "")}</dd></dl></details>`;
}

function sceneStart(id) {
  const scenes = data.script?.scenes || [];
  const at = scenes.findIndex((s) => s.id === id);
  if (at < 0) return "";
  const secs = Math.round(scenes.slice(0, at).reduce((n, s) => n + (s.est_seconds || 0), 0));
  return ` <span class="meta">at about ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}</span>`;
}

function impactCard() {
  const im = data.review?.impact;
  if (!im || im.overall == null || !data.script) return "";
  const draft = data.stage === "script";
  const current_ = data.review.version === data.script_version;     // scene numbers of an older draft may have moved
  const optional = !(data.review.issues || []).some((x) => x.severity !== "info");
  const cls = im.overall >= 75 ? "ok" : im.overall >= 55 ? "wait" : "bad";
  const bar = (k, label) => `<div class="imp-row"><span>${label}</span><div class="progress ${im[k] >= 7 ? "done" : im[k] >= 5 ? "" : "warn"}"><span style="width:${(im[k] || 0) * 10}%"></span></div><b>${im[k] ?? "-"}</b></div>`;
  const risks = im.drop_risks || [];
  // [risk, its number in the stored list] - what the studio writes itself is left out
  const shown = risks.map((r, i) => [r, i]).filter(([r]) => !r.locked).slice(0, 5);
  const openRisks = shown.filter(([r]) => !r.tried && !r.stale);
  return `<div class="card impact">
    <div class="row"><b>📈 Predicted impact</b><span class="pill ${cls}">${im.overall}/100</span><span class="grow"></span>
      <span class="meta">≈ ${im.retention_30s ?? "?"}% still watching at 30 s · ≈ ${im.avg_view_percent ?? "?"}% watched on average</span></div>
    <div class="meta" id="impactCal"></div>
    <div class="imp-grid">${bar("hook", "Hook")}${bar("curiosity", "Curiosity")}${bar("pacing", "Pacing")}${bar("emotion", "Emotion")}${bar("clarity", "Clarity")}</div>
    ${shown.length ? `<div class="meta" style="margin:8px 0 4px">${optional
        ? "Optional ideas - the check found no real problems. There are always some; you don't need to apply them."
        : "Where viewers may leave:"}</div>
      ${shown.map(([r, i]) => `<div class="tip ${optional ? "info" : "warn"}"><span class="tip-icon">↘</span><div class="grow"><b>Scene ${r.scene_id || "-"}</b>${sceneStart(r.scene_id)} ${esc(r.why)}
        <div class="meta">Fix: ${esc(r.fix)}</div>${r.stale || r.tried ? `<div class="meta">${r.stale
          ? "You changed this scene since the check. Check the draft again."
          : "Already asked once and it came back - change it by hand if you still want it."}</div>` : ""}
        ${r.line_hi && r.rewrite_hi ? `<div class="rewrite"><div class="meta">Now: <span class="hi">${esc(r.line_hi)}</span></div><div>Instead: <span class="hi">${esc(r.rewrite_hi)}</span></div>
          ${draft && current_ && !r.stale && !data.settings.own_script ? `<button class="small primary" data-rewrite="${i}" ${busy() ? "disabled" : ""}>Use this line</button>` : ""}</div>` : ""}</div>${draft && current_ && !r.stale && !r.tried && (r.scene_id || !data.settings.own_script)
          ? `<button class="small" data-fixrisk="${i}" ${busy() ? "disabled" : ""}>${optional ? "Try it" : "Fix it"}</button>` : ""}</div>`).join("")}
      ${draft && current_ && !optional && openRisks.length > 1 ? `<button class="small primary" id="fixAllRisks" ${busy() ? "disabled" : ""}>✨ Fix all of these</button>` : ""}` : ""}
    ${(im.strengths || []).length ? `<div class="meta" style="margin-top:8px">Strong: ${esc(im.strengths.slice(0, 3).join(" · "))}</div>` : ""}
    <div class="meta" style="margin-top:6px">A prediction from the script alone - real results come from YouTube (Grow page).</div></div>`;
}

// What this channel's earlier predictions were worth: shown beside the prediction, never instead of it.
async function showCalibration() {
  const box = $("#impactCal"), raw = data.review?.impact?.avg_view_percent;
  if (!box || raw == null) return;
  let c;
  const shape = data.settings.orientation === "vertical" ? "vertical" : "horizontal";
  try { c = await api("GET", `/api/calibration?channel=${encodeURIComponent(data.settings.channel_id || "")}&shape=${shape}`); } catch (e) { return; }
  const whose = `${c.videos} of your ${shape} videos${c.all_channels ? " (all your channels)" : ""}`;
  if (c.shift != null) box.textContent = `The checker says ${raw}% watched. On ${whose} it was about ${Math.round(Math.abs(c.shift))} points too ${c.shift < 0 ? "high" : "low"}, so expect about ${Math.round(Math.min(100, Math.max(0, raw + c.shift)))}%.${c.state === "early estimate" ? ` This is an early estimate until ${c.needed} videos count.` : ""}`;
  else if (c.state === "not enough videos") box.textContent = `Not corrected yet: ${c.videos} of your ${shape} videos have both a guess and enough views (3 needed).`;
}

function bindImpact() {
  showCalibration();
  const pc = $("#planCard");
  if (pc) pc.addEventListener("toggle", () => localStorage.setItem("planOpen", pc.open ? "1" : ""));
  const risks = data.review?.impact?.drop_risks || [];
  const revise = (all) => {
    const own = data.settings.own_script;
    const items = own ? all.filter((r) => r.scene_id) : all;          // your own words change only in named scenes
    const scenes = items.every((r) => r.scene_id) ? [...new Set(items.map((r) => r.scene_id))] : [];
    if (!items.length) return;
    if (own && !confirm(`This changes YOUR OWN WORDS in scene(s) ${scenes.join(", ")}. Every other scene stays as it is. Continue?`)) return;
    act(() => api("POST", `/api/projects/${current}/script/revise`, { scenes,
      feedback: "Improve viewer retention. " + items.map((r) => `Scene ${r.scene_id}: ${r.why} → ${r.fix}`).join(" | ") }),
    scenes.length ? "Rewriting only those scenes…" : "Rewriting the draft to hold viewers…");
  };
  $$("[data-rewrite]").forEach((b) => (b.onclick = () => act(() => api("POST", `/api/projects/${current}/review/rewrite`,
    { index: +b.dataset.rewrite }), "Line replaced - nothing was sent to the AI")));
  $$("[data-fixrisk]").forEach((b) => (b.onclick = () => revise([risks[+b.dataset.fixrisk]])));
  const all = $("#fixAllRisks");
  if (all) all.onclick = () => revise(risks.filter((r) => !r.locked && !r.tried && !r.stale).slice(0, 5));
}
