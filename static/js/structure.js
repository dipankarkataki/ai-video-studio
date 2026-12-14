// The screenplay structure of a long story, shown before you approve the script: the plan and what the draft does.
let STRUCT = { key: null, view: null };

const structKey = () => `${data.slug}:${data.script_version || 0}:${data.review?.at || 0}`;

function structureCard() {
  return `<div id="structBox">${structureBody()}</div>`;
}

function structureBody() {
  const v = STRUCT.key && STRUCT.key === structKey() ? STRUCT.view : null;
  if (!v || !v.applies) return "";
  const p = v.plan, c = v.check, ai = v.review;
  const list = (rows) => rows.map((r) => `<li>${r}</li>`).join("");
  const turns = ai?.turns || [], arcs = ai?.arcs || [];
  return `<div class="card struct">
    <div class="row" style="flex-wrap:wrap"><b>🎬 Screenplay structure</b>
      ${c ? `<span class="pill ${c.notes.length || turns.some((t) => !t.found) ? "wait" : "ok"}">${c.notes.length || turns.some((t) => !t.found) ? "worth a look" : "nothing counted against it"}</span>` : ""}
      <span class="grow"></span><span class="meta">${p.whole ? "" : `This part: ${esc(p.from)}-${esc(p.to)} of ${p.minutes} min`}</span></div>
    <div class="meta" style="margin-top:6px">${p.acts.map((a) => `${esc(a.name)} ${esc(a.from)}-${esc(a.to)}`).join(" · ")}</div>
    ${c ? `<div class="meta">Characters speak ${Math.round(c.dialogue_share * 100)}% of the words · ${c.scenes} scenes · about ${esc(c.length)}</div>
      ${c.notes.length ? `<ul>${list(c.notes.map(esc))}</ul>` : ""}
      ${c.characters.filter((x) => x.main).length ? `<div class="meta">Main voices: ${c.characters.filter((x) => x.main).map((x) => `${esc(x.name)} (scenes ${x.first_scene}-${x.last_scene})`).join(", ")}</div>` : ""}` : ""}
    <details style="margin-top:8px"><summary>Planned turns${turns.length ? ` and what the script check found` : ""}</summary>
      <ul>${list(p.turns.map((t) => `${esc(t.at)} · ${esc(t.name)}`))}</ul>
      ${turns.length ? `<ul>${list(turns.map((t) => `${t.found ? "✓" : "✗"} ${esc(t.name)}${t.scene_id ? ` (scene ${t.scene_id})` : ""}${t.note ? ` - ${esc(t.note)}` : ""}`))}</ul>` : ""}
      ${arcs.length ? `<ul>${list(arcs.map((a) => `<b>${esc(a.character)}</b>: wants ${esc(a.want)}; ${esc(a.change)}${a.resolved ? "" : " - <b>not resolved</b>"}`))}</ul>` : ""}
      ${!ai ? `<div class="meta">The script check reports the turns and arcs it finds; it has not run on this draft.</div>`
        : v.review_is_current ? "" : `<div class="meta">These findings are from an earlier draft.</div>`}
    </details></div>`;
}

async function loadStructure() {
  if (!data.script || !$("#structBox")) return;
  const slug = data.slug, key = structKey();
  if (STRUCT.key === key) return;
  try {
    const view = await api("GET", `/api/projects/${encodeURIComponent(slug)}/structure`);
    if (data.slug !== slug) return;
    STRUCT = { key, view };
  } catch (e) { return; }
  const box = $("#structBox");
  if (box) box.innerHTML = structureBody();
}
