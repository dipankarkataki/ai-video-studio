// A micro-drama's story check (five rules, beat by beat), its show notes, and the storyboard you approve before any
// video is bought. The step screens hold empty <div data-micro="story|board"> boxes; they stay empty on other videos.
let MICRO = { key: null, view: null, board: null };

const microOn = () => data?.settings?.format === "micro_drama";
// the pictures are part of the key: a finished or redrawn picture is a different board
const microKey = () => `${data.slug}:${data.script_version || 0}:${data.review?.at || 0}:${data.storyboard?.at || 0}:${data.stage}:`
  + (data.script?.scenes || []).flatMap((s) => s.shots || []).map((s) => `${s.image_status}${s.image || ""}`).join("|");

function microBoard(b) {
  if (!b || !b.shots.length) return html``;
  return html`<div class="card"><div class="row" style="flex-wrap:wrap"><b>🎞️ Storyboard</b>
      <span class="pill ${b.approved ? "ok" : "wait"}">${b.approved ? "approved" : "approve before any video is bought"}</span>
      <span class="grow"></span><span class="meta">${b.shots.length} shots · ${b.seconds} s</span></div>
    ${b.sheets_needed.length ? html`<div class="meta">Seen twice with no saved sheet: ${b.sheets_needed.map((s) => `${s.name} (${s.kind})`).join(", ")}. Save them in the library so they stay the same.</div>` : ""}
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:8px">
      ${b.shots.map((s) => html`<div class="meta">${s.picture ? html`<img src="${s.picture}" loading="lazy" style="width:100%;border-radius:6px">` : html`<div class="badge failed">no picture</div>`}
        <b>${s.id}</b> · ${s.seconds} s · ${s.camera}<br>${s.action}${s.line ? html`<br><i>${s.line}</i>` : ""}
        ${s.problems.length ? html`<br><span class="badge failed">${s.problems.join("; ")}</span>` : ""}</div>`)}</div>
    ${b.approved ? "" : html`<button id="microApprove" style="margin-top:8px" ${b.missing.length ? "disabled" : ""}>Approve storyboard</button>
      <span class="meta">Redraw any picture that is wrong first: a picture costs cents to fix, a video costs dollars.</span>`}</div>`;
}

function microStory(v) {
  const n = v.show_notes;
  const mark = (f) => (!v.checked ? "·" : f ? "✗" : "✓");
  return html`<div class="card"><div class="row" style="flex-wrap:wrap"><b>📱 Micro-drama story check</b>
      <span class="pill ${v.checked && !v.failed.length ? "ok" : "wait"}">${!v.checked ? "not checked yet" : v.failed.length ? `${v.failed.length} rule(s) to fix` : "all five rules pass"}</span></div>
    <ul>${v.rules.map((r) => { const f = v.failed.find((x) => x.rule === r.rule);
      return html`<li>${mark(f)} <b>${r.name}</b>${f ? ` - ${f.why}${f.scene_id ? ` (scene ${f.scene_id})` : ""}` : ""}</li>`; })}</ul>
    ${v.notes.length ? html`<ul>${v.notes.map((x) => html`<li>${x}</li>`)}</ul>` : ""}
    ${v.beats.length ? html`<details><summary>Beat by beat</summary><div style="overflow-x:auto"><table class="meta">
      <tr><th>Time</th><th>What happens</th><th>Open question</th><th>We hope for</th><th>Viewer knows</th><th>Turn</th><th>Link</th></tr>
      ${v.beats.map((x) => html`<tr><td>${x.time}</td><td>${x.what_happens}</td><td>${x.open_question}</td><td>${x.hope_for}</td><td>${x.viewer_knows}</td><td>${x.turn}</td><td>${x.link}</td></tr>`)}</table></div></details>` : ""}
    ${n ? html`<details><summary>Show notes for the next episode</summary><div class="meta">${n.happened || ""}
      <ul>${(n.knows || []).map((k) => html`<li>${k.who} knows: ${k.what}</li>`)}${(n.props || []).map((p) => html`<li>${p.prop} is with ${p.holder}</li>`)}</ul>
      ${n.next_opens_on ? `Next episode opens on: ${n.next_opens_on}` : ""}</div></details>` : ""}</div>`;
}

async function loadMicro() {
  const boxes = () => document.querySelectorAll("[data-micro]");
  if (!microOn() || !boxes().length) return;
  const slug = data.slug, key = microKey(), P = `/api/projects/${encodeURIComponent(slug)}`;
  if (MICRO.key !== key) {
    try {
      const [view, board] = await Promise.all([api("GET", `${P}/microdrama`), api("GET", `${P}/storyboard`)]);
      if (data.slug !== slug) return;
      MICRO = { key, view, board };
    } catch (e) { return; }
  }
  if (!MICRO.view?.applies) return;
  boxes().forEach((el) => { el.innerHTML = (el.dataset.micro === "board" ? microBoard(MICRO.board) : microStory(MICRO.view)).s; });
  const ok = $("#microApprove");
  if (ok) ok.onclick = () => act(() => api("POST", `${P}/storyboard/approve`, { mark: MICRO.board.mark }), "Storyboard approved");
}
