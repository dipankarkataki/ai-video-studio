// What a video is likely to cost (PE1.2): read-only. Opening this panel sends nothing to any AI and changes nothing.

const estimateOpen = {};          // slug → the panel is open (kept while the page redraws itself)

function estimateCard() {
  return `<details class="card" id="estimate" ${estimateOpen[current] ? "open" : ""}>
    <summary><b>💰 Cost estimate</b> <span class="meta">· estimates, not spending</span></summary>
    <div id="estimateBody" class="meta">Loading…</div></details>`;
}

function bindEstimate() {
  const box = $("#estimate");
  if (!box) return;
  const load = async () => {
    estimateOpen[current] = box.open;
    if (!box.open) return;
    const slug = current;
    let html;
    try { html = estimateHtml(await api("GET", `/api/projects/${slug}/estimate`)); }
    catch (e) { html = `⚠️ ${esc(e.message)}`; }
    if (slug === current && $("#estimateBody")) $("#estimateBody").innerHTML = html;
  };
  box.ontoggle = load;
  if (box.open) load();
}

function estimateHtml(e) {
  const cell = "text-align:right;padding-left:6px;white-space:nowrap;vertical-align:top";
  const fine = (x) => x > 0 && x < 0.1 ? `$${x.toFixed(3)}` : money(x);       // a voice line costs a fraction of a cent
  const three = (c) => c.map((x) => `<td style="${cell}">${fine(x)}</td>`).join("");
  const table = (first, rows) => `<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse;font-size:12px">
    <tr><th style="text-align:left">${first}</th>${["Min", "Expected", "Max"].map((h) => `<th style="${cell}">${h === "Expected" ? "Likely" : h}</th>`).join("")}</tr>
    ${rows.filter(([, cost]) => cost).map(([label, cost]) => `<tr><td>${esc(label)}</td>${three(cost)}</tr>`).join("")}</table></div>`;
  const lim = e.limits, m = lim.month;
  const month = m.budget ? `This month ${money(m.counted)} is counted of ${money(m.budget)}: ${esc(m.verdict)}.` : "No monthly budget is set.";
  const steps = lim.steps.filter((s) => s.verdict !== "fits").map((s) => `<li>${esc(s.label)}: <b>${esc(s.verdict)}</b> (${money(lim.job_limit)}; expected ${money(s.expected)}, maximum ${money(s.maximum)}, one call can be held at ${money(s.largest_hold)})${s.clips_before_pause !== undefined ? ` - about ${s.clips_before_pause} clip(s) before it pauses` : ""}</li>`).join("");
  const rows = e.parts.length ? e.parts.map((p) => [`Part ${p.k}${p.slug ? "" : " (not started)"}${p.rough ? " - rough" : ""}`, p.remaining])
    : e.stages.map((s) => [s.label, s.cost]);
  return `
    ${e.rough ? `<p>⚠️ <b>Rough:</b> there is no script yet for some of this, so it is based on the target length.</p>` : ""}
    <h4>Still to spend (estimate)</h4>${table("Step", [...rows, ["Total still to spend", e.remaining]])}
    <h4>Already counted in the ledger (not an estimate)</h4>
    <div>${money(e.spent.charged)} charged${e.spent.uncertain > 0.0001 ? ` · <b>${money(e.spent.uncertain)} uncertain</b> (no known outcome)` : ""}</div>
    <h4>Whole video</h4>${table("", [["Counted so far + still to spend", e.projected_total], ["If made again from scratch", e.from_scratch]])}
    <h4>Limits</h4><div>${month} Job limit ${lim.job_limit ? money(lim.job_limit) : "none"}. ${esc(lim.note)}</div>
    ${steps ? `<ul>${steps}</ul>` : lim.steps.length ? `<div>Each step fits the job limit.</div>` : ""}
    <details><summary>Per picture, voice line and scene</summary>
      ${table("Each", Object.values(e.units).map((u) => [u.label, u.cost]))}
      ${e.scenes.length ? table("Scene (still to make)", e.scenes.map((s) => [`${s.id}: ${s.voice_lines} line(s), ${s.pictures} picture(s)${s.clips ? `, ${s.clips} clip(s)` : ""}`, s.cost])) : ""}
    </details>
    <details><summary>Assumptions and what is left out</summary>
      <p>Likely = the expected cost. Maximum = every automatic retry plus one spare take of each picture and clip.</p>
      <ul>${e.assumptions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>
      <b>Not included</b><ul>${e.excluded.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></details>`;
}
