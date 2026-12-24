// A micro-drama's story check (five rules, beat by beat), its show notes, and the storyboard you approve before any
// video is bought. Shown only on videos created as a micro-drama.
let MICRO = { key: null, view: null, board: null };

const microOn = () => data?.settings?.format === "micro_drama";
// the pictures are part of the key: a finished or redrawn picture is a different board
const microKey = () => `${data.slug}:${data.script_version || 0}:${data.review?.at || 0}:${data.storyboard?.at || 0}:${data.stage}:`
  + (data.script?.scenes || []).flatMap((s) => s.shots || []).map((s) => `${s.image_status}${s.image || ""}`).join("|");

function microCard(part) {
  return microOn() ? `<div data-micro="${part}">${microBody(part)}</div>` : "";
}

function microBody(part) {
  if (MICRO.key !== microKey() || !MICRO.view?.applies) return "";
  const v = MICRO.view, b = MICRO.board;
  if (part === "board") {
    if (!b || !b.shots.length) return "";
    return `<div class="card"><div class="row" style="flex-wrap:wrap"><b>🎞️ Storyboard</b>
        <span class="pill ${b.approved ? "ok" : "wait"}">${b.approved ? "approved" : "approve before any video is bought"}</span>
        <span class="grow"></span><span class="meta">${b.shots.length} shots · ${b.seconds} s</span></div>
      ${b.sheets_needed.length ? `<div class="meta">Seen twice with no saved sheet: ${b.sheets_needed.map((s) => esc(`${s.name} (${s.kind})`)).join(", ")}. Save them in the library so they stay the same.</div>` : ""}
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:8px">
        ${b.shots.map((s) => `<div class="meta">${s.picture ? `<img src="${esc(s.picture)}" loading="lazy" style="width:100%;border-radius:6px">` : `<div class="badge failed">no picture</div>`}
          <b>${esc(s.id)}</b> · ${s.seconds} s · ${esc(s.camera)}<br>${esc(s.action)}${s.line ? `<br><i>${esc(s.line)}</i>` : ""}
          ${s.problems.length ? `<br><span class="badge failed">${esc(s.problems.join("; "))}</span>` : ""}</div>`).join("")}</div>
      ${b.approved ? "" : `<button id="microApprove" style="margin-top:8px" ${b.missing.length ? "disabled" : ""}>Approve storyboard</button>
        <span class="meta">Redraw any picture that is wrong first: a picture costs cents to fix, a video costs dollars.</span>`}</div>`;
  }
  const n = v.show_notes;
  return `<div class="card"><div class="row" style="flex-wrap:wrap"><b>📱 Micro-drama story check</b>
      <span class="pill ${v.checked && !v.failed.length ? "ok" : "wait"}">${!v.checked ? "not checked yet" : v.failed.length ? `${v.failed.length} rule(s) to fix` : "all five rules pass"}</span></div>
    <ul>${v.rules.map((r) => { const f = v.failed.find((x) => x.rule === r.rule);
      return `<li>${!v.checked ? "·" : f ? "✗" : "✓"} <b>${esc(r.name)}</b>${f ? ` - ${esc(f.why)}${f.scene_id ? ` (scene ${f.scene_id})` : ""}` : ""}</li>`; }).join("")}</ul>
    ${v.notes.length ? `<ul>${v.notes.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${v.beats.length ? `<details><summary>Beat by beat</summary><div style="overflow-x:auto"><table class="meta">
      <tr><th>Time</th><th>What happens</th><th>Open question</th><th>We hope for</th><th>Viewer knows</th><th>Turn</th><th>Link</th></tr>
      ${v.beats.map((x) => `<tr><td>${esc(x.time)}</td><td>${esc(x.what_happens)}</td><td>${esc(x.open_question)}</td><td>${esc(x.hope_for)}</td><td>${esc(x.viewer_knows)}</td><td>${esc(x.turn)}</td><td>${esc(x.link)}</td></tr>`).join("")}</table></div></details>` : ""}
    ${n ? `<details><summary>Show notes for the next episode</summary><div class="meta">${esc(n.happened || "")}
      <ul>${(n.knows || []).map((k) => `<li>${esc(k.who)} knows: ${esc(k.what)}</li>`).join("")}${(n.props || []).map((p) => `<li>${esc(p.prop)} is with ${esc(p.holder)}</li>`).join("")}</ul>
      ${n.next_opens_on ? `Next episode opens on: ${esc(n.next_opens_on)}` : ""}</div></details>` : ""}</div>`;
}

async function loadMicro() {
  if (!microOn() || !document.querySelector("[data-micro]")) return;
  const slug = data.slug, key = microKey(), P = `/api/projects/${encodeURIComponent(slug)}`;
  if (MICRO.key !== key) {
    try {
      const [view, board] = await Promise.all([api("GET", `${P}/microdrama`), api("GET", `${P}/storyboard`)]);
      if (data.slug !== slug) return;
      MICRO = { key, view, board };
    } catch (e) { return; }
  }
  document.querySelectorAll("[data-micro]").forEach((el) => { el.innerHTML = microBody(el.dataset.micro); });
  const ok = $("#microApprove");
  if (ok) ok.onclick = () => act(() => api("POST", `${P}/storyboard/approve`, { mark: MICRO.board.mark }), "Storyboard approved");
}
