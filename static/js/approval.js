// Spending approval (PE1.3): your ceiling for a video, the estimate before one is created, and the charges whose
// outcome nobody knows. Nothing here fills in or approves an amount by itself.

const approvalOpen = {};          // slug → the card was opened or closed by you (kept while the page redraws)

const TRADE_OFF = "The amount is a ceiling, not a target: nothing is spent just because it is allowed. A lower amount "
  + "protects your money, but production can pause part-way (the likely estimate has run about 22% low so far). A "
  + "higher amount rarely pauses but allows more. A pause keeps finished work: change the amount and press Resume.";

function suggestionText(s) {
  return `Suggested: <b>${money(s.total)}</b>, between the likely ${money(s.likely_total)} and the maximum ${money(s.maximum_total)}.`
    + (s.above_maximum ? ` It is above the maximum because one call is held at up to ${money(s.largest_hold)} before it is sent (released to its real cost after).` : "");
}

// ---------------------------------------------------------------- a video's card

function approvalCard() {
  const gate = data.spend_gate;
  const needed = gate && (gate.approved_usd === null || gate.blocked);
  const open = approvalOpen[current] ?? !!needed;
  const line = !gate ? "only information while 'Stop at the budget' is off"
    : gate.approved_usd === null ? "⚠️ no amount approved - paid steps wait for you" : gate.blocked ? "⚠️ used up" : `approved ${money(gate.approved_usd)}`;
  return `<details class="card ${needed ? "warn" : ""}" id="approval" style="margin-bottom:16px" ${open ? "open" : ""}>
    <summary><b>🔒 Spending approval</b> <span class="meta">· ${line}</span></summary><div id="approvalBody" class="meta">Loading…</div></details>`;
}

function bindApproval() {
  const box = $("#approval");
  if (!box) return;
  const slug = current;
  const draw = async () => {
    const body = $("#approvalBody");
    if (!box.open || !body) return;
    try {
      const s = await api("GET", `/api/projects/${slug}/budget`);
      if (slug !== current || !$("#approvalBody")) return;
      $("#approvalBody").innerHTML = approvalHtml(s);
      bindApprovalForm(s, slug);
    } catch (e) { body.textContent = "⚠️ " + e.message; }
  };
  box.querySelector("summary").onclick = () => { approvalOpen[slug] = !box.open; };
  box.ontoggle = draw;
  draw();
}

function approvalHtml(s) {
  return `
    ${s.video !== current ? `<p><b>This is one part of a long video.</b> The amount and the figures below cover the whole long video, all parts together.</p>` : ""}
    <p>Counted so far: <b>${money(s.counted)}</b>${s.uncertain > 0.0001 ? ` (of which ${money(s.uncertain)} uncertain - see Settings → Usage & spend)` : ""}.
      Approved total: <b>${s.approved_usd === null ? "none" : money(s.approved_usd)}</b>${s.remaining === null ? "" : ` · ${money(s.remaining)} left`}.</p>
    <p>Still to spend: likely ${money(s.likely)}, maximum ${money(s.maximum)}. ${suggestionText(s.suggested)}</p>
    <label for="approveAmount">Most this video may spend in total (US$), including what is already counted</label>
    <div class="row" style="flex-wrap:wrap"><input id="approveAmount" type="number" min="0" step="0.5" inputmode="decimal" style="max-width:140px">
      <button class="small" id="useSuggested">Fill in ${money(s.suggested.total)}</button>
      <button class="small primary" id="approveSpend">Approve this amount</button>
      ${s.approved_usd === null ? "" : `<button class="small danger" id="cancelSpend">Cancel approval</button>`}</div>
    <p>${TRADE_OFF}</p>
    ${s.enforced ? `<p>The monthly budget and the job limit still apply.</p>` : `<p>⚠️ 'Stop at the budget' is off, so this amount stops nothing yet.</p>`}
    ${s.history.length ? `<details><summary>Changes</summary><ul>${s.history.map((h) => `<li>${new Date(h.at * 1000).toLocaleString()}: ${h.from === null ? "none" : money(h.from)} → ${h.to === null ? "cancelled" : money(h.to)} (counted ${money(h.counted)})</li>`).join("")}</ul></details>` : ""}`;
}

function bindApprovalForm(s, slug) {
  const save = async (max_usd, question, done) => {
    if (!confirm(question)) return;
    try { await api("POST", `/api/projects/${slug}/budget`, { max_usd, confirm: true }); toast(done); }
    catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
  $("#useSuggested").onclick = () => { $("#approveAmount").value = s.suggested.total; };   // fills the box, approves nothing
  $("#approveSpend").onclick = () => {
    const v = parseFloat($("#approveAmount").value);
    if (!(v >= 0)) return toast("Enter an amount first");
    save(v, `Approve spending up to ${money(v)} in total on this video? ${money(s.counted)} is already counted.`
      + (v <= s.counted ? "\n\nThat is not more than what is counted, so no further paid step will run." : ""), "Approved");
  };
  const c = $("#cancelSpend");
  if (c) c.onclick = () => save(null, "Cancel the approval? While 'Stop at the budget' is on, this video's paid steps will wait for a new one.", "Approval cancelled");
}

// ---------------------------------------------------------------- a paid step of unattended work that waits for your yes

function paidStepCard() {
  const w = data.paid_steps?.waiting;
  if (!w) return "";
  return html`<div class="card warn" id="paidStep" style="margin-bottom:16px"><b>🔒 A paid step waits for your approval</b>
    <p class="meta">The studio's own work on this video stopped before paying for <b>${w.step}</b>
      (the next call could cost up to ${money(w.need)}). Nothing was sent. Free work is not held back.</p>
    <label for="paidStepAmount">Most the step "${w.step}" may cost for this video in total (US$)</label>
    <div class="row" style="flex-wrap:wrap"><input id="paidStepAmount" type="number" min="0" step="0.5" inputmode="decimal" style="max-width:140px">
      <button class="small primary" id="paidStepApprove">Approve and continue</button></div>
    <p class="meta">Every other paid step asks again. Commissioned videos also keep the unattended daily and monthly ceilings.</p></div>`;
}

async function bindPaidStep() {
  const w = data.paid_steps?.waiting, slug = current;
  if (!w || !$("#paidStep")) return;
  try {
    const s = await api("GET", `/api/projects/${slug}/paid-steps`);
    if (slug === current && $("#paidStepAmount") && !$("#paidStepAmount").value) $("#paidStepAmount").value = s.waiting?.suggested ?? "";
  } catch (e) { /* the box stays empty */ }
  $("#paidStepApprove").onclick = async () => {
    const v = parseFloat($("#paidStepAmount").value);
    if (!(v > 0)) return toast("Enter an amount first");
    if (!confirm(`Approve the paid step "${w.step}" up to ${money(v)} for this video, and continue?`)) return;
    try {
      await api("POST", `/api/projects/${slug}/paid-steps`, { step: w.step, max_usd: v, confirm: true, resume: true });
      toast("Approved - continuing");
    } catch (e) { toast("⚠️ " + e.message); }
    refresh(true);
  };
}

// ---------------------------------------------------------------- the New video page

let newEstimateKey = "", newEstimateTimer = null;

function newVideoEstimate(minutes, genre, research) {
  const box = $("#newEstimate");
  if (!box || !(minutes >= 0.5)) return;
  const key = `${minutes.toFixed(1)}|${genre}|${research}`;
  if (key === newEstimateKey && box.dataset.done) return;
  delete box.dataset.done;
  newEstimateKey = key;
  clearTimeout(newEstimateTimer);
  newEstimateTimer = setTimeout(async () => {
    try {
      const e = await api("GET", `/api/estimate/new?minutes=${minutes.toFixed(1)}&genre=${encodeURIComponent(genre)}&research=${research}`);
      if (key !== newEstimateKey || !$("#newEstimate")) return;
      $("#newEstimate").innerHTML = newEstimateHtml(e);
      $("#newEstimate").dataset.done = "1";
      $("#estCost").textContent = `≈ ${money(e.remaining[1])} likely`;
      $("#newUse").onclick = () => { $("#newApprove").value = e.suggested.total; };       // fills the box only
    } catch (err) { box.textContent = "⚠️ " + err.message; }
  }, 300);
}

function newEstimateHtml(e) {
  const [low, likely, high] = e.remaining;
  return `<div><b>Before anything is spent</b> (rough estimate${e.parts > 1 ? `, ${e.parts} parts` : ""})</div>
    <div>Whole video: ${money(low)} minimum · <b>${money(likely)} likely</b> · ${money(high)} maximum</div>
    ${e.first_step ? `<div>Starts as soon as you create it: ${esc(e.first_step[0])}${e.outline ? " (after the paid outline)" : ""}, likely ${money(e.first_step[1][1])}</div>` : ""}
    <div>🧠 "Let BHIM plan it" is paid too, about ${money(e.planning)}, and belongs to no video.</div>
    <div style="margin-top:6px">${suggestionText(e.suggested)}</div>`;
}

function newVideoApprovalBlock() {
  return `<div id="newEstimate" class="meta" style="margin:8px 0">Estimating…</div>
    <label for="newApprove">Most this video may spend (US$)</label>
    <div class="row"><input id="newApprove" type="number" min="0" step="0.5" inputmode="decimal" placeholder="not approved" style="max-width:140px">
      <button class="small" id="newUse" type="button">Use suggested</button></div>
    <div class="meta">${TRADE_OFF} Left empty, nothing is approved; with 'Stop at the budget' on, the video then waits before its first paid step.</div>`;
}

// the amount you typed, or null; asks you to confirm it
function newVideoApproval() {
  const v = parseFloat($("#newApprove")?.value);
  if (!(v >= 0)) return { ok: true, value: null };
  return { ok: confirm(`Approve spending up to ${money(v)} on this new video?`), value: v };
}

// ---------------------------------------------------------------- charges with no known outcome

async function renderUncertain() {
  const el = $("#uncertain");
  if (!el) return;
  let rows;
  try { rows = await api("GET", "/api/uncertain"); } catch (e) { el.textContent = "⚠️ " + e.message; return; }
  const shown = rows.slice(0, 100);
  el.innerHTML = `<h3>Uncertain charges ${rows.length ? `(${rows.length}, ${money(rows.reduce((a, r) => a + r.usd, 0))})` : ""}</h3>
    <div class="meta">Counted because nobody knows whether Google charged them. They stay counted until you check your Google billing and say what it shows. A correction is added beside the original; nothing is deleted.</div>
    ${rows.length ? shown.map((r, i) => `<div class="row" style="flex-wrap:wrap;border-top:1px solid var(--line, #3333);padding:8px 0">
        <span class="grow">${esc(new Date(r.at * 1000).toLocaleString())} · ${esc(r.project || "")} · ${esc(r.step || r.type)} · ${esc(r.model || "")} · <b>${money(r.usd)}</b></span>
        ${r.why_not ? `<span class="meta">${esc(r.why_not)}</span>` : `<button class="small" data-none="${i}">Google did not charge this</button>
          <input type="number" min="0" step="0.01" inputmode="decimal" id="billed-${i}" placeholder="US$ charged" style="max-width:110px">
          <button class="small" data-charged="${i}">Record charged amount</button>`}</div>`).join("") : `<div class="meta">None.</div>`}
    ${rows.length > shown.length ? `<div class="meta">${rows.length - shown.length} older ones are not shown.</div>` : ""}`;
  const send = async (r, usd) => {
    if (!confirm(`You checked Google's billing and it shows ${usd ? money(usd) + " charged" : "no charge"} for this ${money(r.usd)} entry?\n\nThis changes what counts against your limits.`)) return;
    try { await api("POST", `/api/uncertain/${encodeURIComponent(r.id)}/reconcile`, { charged_usd: usd, confirm: true }); toast("Recorded"); }
    catch (e) { toast("⚠️ " + e.message); }
    renderSpendPage($("#spendMonth")?.value);
  };
  el.querySelectorAll("[data-none]").forEach((b) => (b.onclick = () => send(shown[b.dataset.none], 0)));
  el.querySelectorAll("[data-charged]").forEach((b) => (b.onclick = () => {
    const v = parseFloat($(`#billed-${b.dataset.charged}`).value);
    if (!(v > 0)) return toast("Enter the amount Google charged");
    send(shown[b.dataset.charged], v);
  }));
}
