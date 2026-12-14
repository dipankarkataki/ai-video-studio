// The Continuity tab: what differs between pictures, by shot, character and place. It only reads.
let CONT = { slug: null, report: null };

function tabContinuity() {
  return `<div id="contBox">${continuityBody()}</div>`;
}

function continuityBody() {
  const r = CONT.slug === data.slug ? CONT.report : null;
  if (!r) return `<div class="card"><div class="meta">Loading…</div></div>`;
  if (!r.shots) return `<div class="card"><div class="meta">The report appears once the shots are planned.</div></div>`;
  const where = (f) => `Scene ${f.scene}${f.shot ? ` · shot ${esc(f.shot)}` : ""}`;
  const finding = (f) => `<div class="cont-row">
      ${f.image ? `<a href="${file(f.image)}" target="_blank" rel="noopener"><img src="${file(f.image)}" alt="Shot ${esc(f.shot)}" loading="lazy"></a>` : ""}
      <div><b>${where(f)}</b> <span class="meta">${esc(f.characters.join(", "))}${f.place ? ` · ${esc(f.place)}` : ""}</span>
        <div>${esc(f.title)}</div><div class="meta">${esc(f.detail)}</div></div></div>`;
  const change = (c) => `<div class="cont-row"><div><b>${where(c)}</b> <span class="meta">${esc(c.what)}</span><div class="meta">${esc(c.detail)}</div></div></div>`;
  const tally = (rows, extra) => rows.map((x) => `<div class="row"><span class="grow">${esc(x.name)}</span><span class="meta">${x.shots} shot${x.shots === 1 ? "" : "s"}${extra ? extra(x) : ""} · ${x.mismatches ? `<b>${x.mismatches} to look at</b>` : "nothing found"}</span></div>`).join("");
  return `<div class="card"><h3>Continuity</h3>
      <div class="meta">${r.checked} of ${r.shots} pictures were looked at by the picture inspector${r.not_checked ? `; ${r.not_checked} were not (not drawn yet, reused, rolled back, or the inspector was off), so problems there would not show here` : ""}. This report never changes a picture.</div></div>
    <div class="card"><h3>In the pictures (${r.findings.length})</h3>${r.findings.map(finding).join("") || `<div class="meta">No mismatch was found in the pictures looked at.</div>`}</div>
    <div class="card"><h3>In the plan's wording (${r.changes.length})</h3>${r.changes.map(change).join("") || `<div class="meta">No unexplained change between scenes or earlier videos.</div>`}</div>
    ${framingCard(r.framing)}
    ${r.characters.length ? `<div class="card"><h3>By character</h3>${tally(r.characters)}</div>` : ""}
    ${r.places.length ? `<div class="card"><h3>By place</h3>${tally(r.places, (x) => ` · scene${x.scenes.length === 1 ? "" : "s"} ${x.scenes.join(", ")}`)}</div>` : ""}`;
}

function framingCard(f) {
  if (!f || !f.shots) return "";
  const nice = (s) => s.replaceAll("_", " ");
  const row = (s) => `<div class="cont-row"><div><b>Scene ${s.scene}</b> <span class="meta">${esc(Object.entries(s.types).map(([k, n]) => `${n} ${nice(k)}`).join(", "))}</span>
      <div class="meta">${s.notes.map(esc).join("<br>")}</div></div></div>`;
  const flagged = f.scenes.filter((s) => s.notes.length);
  return `<div class="card"><h3>Framing (${flagged.length} scene${flagged.length === 1 ? "" : "s"} to look at)</h3>
    <div class="meta">${f.known} of ${f.shots} shots say or show how they are framed. Judged from the plan, not the pictures.</div>
    ${flagged.map(row).join("") || `<div class="meta">No repetitive framing found.</div>`}</div>`;
}

async function loadContinuity() {
  const slug = data.slug;
  try {
    const report = await api("GET", `/api/projects/${encodeURIComponent(slug)}/continuity-report`);
    if (data.slug !== slug || TAB !== "continuity") return;
    CONT = { slug, report };
  } catch (e) { toast("⚠️ " + e.message); return; }
  const box = $("#contBox");
  if (box) box.innerHTML = continuityBody();
}
