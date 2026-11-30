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

function impactCard() {
  const im = data.review?.impact;
  if (!im || im.overall == null || !data.script) return "";
  const draft = data.stage === "script";
  const cls = im.overall >= 75 ? "ok" : im.overall >= 55 ? "wait" : "bad";
  const bar = (k, label) => `<div class="imp-row"><span>${label}</span><div class="progress ${im[k] >= 7 ? "done" : im[k] >= 5 ? "" : "warn"}"><span style="width:${(im[k] || 0) * 10}%"></span></div><b>${im[k] ?? "-"}</b></div>`;
  const risks = im.drop_risks || [];
  return `<div class="card impact">
    <div class="row"><b>📈 Predicted impact</b><span class="pill ${cls}">${im.overall}/100</span><span class="grow"></span>
      <span class="meta">≈ ${im.retention_30s ?? "?"}% still watching at 30 s · ≈ ${im.avg_view_percent ?? "?"}% watched on average</span></div>
    <div class="imp-grid">${bar("hook", "Hook")}${bar("curiosity", "Curiosity")}${bar("pacing", "Pacing")}${bar("emotion", "Emotion")}${bar("clarity", "Clarity")}</div>
    ${risks.length ? `<div class="meta" style="margin:8px 0 4px">Where viewers may leave:</div>
      ${risks.slice(0, 5).map((r, i) => `<div class="tip warn"><span class="tip-icon">↘</span><div class="grow"><b>Scene ${r.scene_id || "-"}</b> ${esc(r.why)}
        <div class="meta">Fix: ${esc(r.fix)}</div></div>${draft ? `<button class="small" data-fixrisk="${i}" ${busy() ? "disabled" : ""}>Fix it</button>` : ""}</div>`).join("")}
      ${draft && risks.length > 1 ? `<button class="small primary" id="fixAllRisks" ${busy() ? "disabled" : ""}>✨ Fix all and rewrite the draft</button>` : ""}` : ""}
    ${(im.strengths || []).length ? `<div class="meta" style="margin-top:8px">Strong: ${esc(im.strengths.slice(0, 3).join(" · "))}</div>` : ""}
    <div class="meta" style="margin-top:6px">A prediction from the script alone - real results come from YouTube (Grow page).</div></div>`;
}

function bindImpact() {
  const pc = $("#planCard");
  if (pc) pc.addEventListener("toggle", () => localStorage.setItem("planOpen", pc.open ? "1" : ""));
  const risks = data.review?.impact?.drop_risks || [];
  const revise = (items) => act(() => api("POST", `/api/projects/${current}/script/revise`, {
    feedback: "Improve viewer retention. " + items.map((r) => `Scene ${r.scene_id}: ${r.why} → ${r.fix}`).join(" | ") }),
  "Rewriting the draft to hold viewers…");
  $$("[data-fixrisk]").forEach((b) => (b.onclick = () => revise([risks[+b.dataset.fixrisk]])));
  const all = $("#fixAllRisks");
  if (all) all.onclick = () => revise(risks.slice(0, 5));
}
