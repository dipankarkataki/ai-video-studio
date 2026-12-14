// The Monitor, on Runs & queue: every video with its parts, scenes and shots, its queue and what it has cost.
const MON = { open: new Set(), view: null, detail: {} };

const STATE_PILL = { running: "run", "needs you": "wait", paused: "wait", stopped: "wait", failed: "bad", done: "ok" };
const cash = (x) => (x > 0 && x < 0.01 ? "under $0.01" : money(x || 0));

function monitorBody() {
  const v = MON.view;
  if (!v) return `<div class="card"><div class="meta">Loading the videos…</div></div>`;
  return `${channelLine(v.channel)}<h2>Videos</h2>
    <div class="meta" style="margin:-6px 0 10px">Spent ${cash(v.total.spent)} by the studio's ledger${v.total.uncertain ? `, of which ${cash(v.total.uncertain)} has no known outcome yet` : ""} (the videos listed).</div>
    ${v.videos.map(videoCard).join("") || `<div class="card"><div class="meta">No videos yet.</div></div>`}
    ${v.more ? `<div class="meta">${v.more} more video(s) are not shown.</div>` : ""}`;
}

function channelLine(c) {
  if (!c) return "";
  const age = c.age_hours == null ? "never synced" : c.age_hours < 48 ? `synced ${Math.round(c.age_hours)} h ago` : `synced ${Math.round(c.age_hours / 24)} days ago`;
  return `<div class="card"><div class="row" style="flex-wrap:wrap"><b>YouTube</b><span class="meta">${c.connected ? age : "not connected"}${c.problems ? ` · ${c.problems} report(s) could not be read` : ""}</span><span class="grow"></span><a href="#grow">Grow ›</a></div>
    <div class="meta">${c.views_28d == null ? "No daily figures" : `Last 28 days: ${fmtN(c.views_28d)} views, ${fmtN(c.subs_28d)} subscribers gained`} · ${c.published} published from the studio${c.ready_to_upload ? ` · <a href="#publish">${c.ready_to_upload} ready to upload</a>` : ""}</div></div>`;
}

function counts(c) {
  if (!c.scenes) return "no script yet";
  const shots = c.shots ? ` · pictures ${c.done}/${c.shots}${c.running ? `, ${c.running} running` : ""}${c.failed ? `, <b>${c.failed} failed</b>` : ""}` : "";
  return `${c.scenes} scene${c.scenes === 1 ? "" : "s"}, ${c.voiced} voiced${shots}`;
}

function queueRows(x) {
  if (!x.steps.length && !x.paused) return "";
  return `<div class="mon-queue">${x.steps.map((s) => `<span class="tag">${esc(s.name)} · ${s.state === "running" ? "running" : s.state === "held" ? "held" : "waiting"}${s.state === "running" ? "" : ` <button class="small ghost" data-mcancel="${esc(s.id)}" data-slug="${esc(x.slug)}" aria-label="Remove ${esc(s.name)} from the queue">✕</button>`}</span>`).join("")}
    ${x.paused ? `<button class="small" data-mcontinue="${esc(x.slug)}">▶ Continue queue</button>` : x.steps.some((s) => s.state !== "running") ? `<button class="small ghost" data-mpause="${esc(x.slug)}">⏸ Pause queue</button>` : ""}</div>`;
}

const stateLine = (x) => `<span class="pill ${STATE_PILL[x.state] || ""}">${esc(x.state)}</span> <span class="meta">${esc(x.message || "")}</span>`;

function videoCard(x) {
  const m = x.money;
  const open = MON.open.has(x.slug);
  return `<div class="card mon" data-mon="${esc(x.slug)}">
    <div class="row" style="flex-wrap:wrap"><a href="#p/${esc(x.slug)}"><b class="hi">${esc(x.title)}</b></a>${stateLine(x)}<span class="grow"></span>
      <span class="meta">${m ? `spent ${cash(m.spent)}` : "nothing spent"}${x.approved_usd != null ? ` of ${cash(x.approved_usd)} approved` : ""}${m?.uncertain_count ? ` · <b>${m.uncertain_count} uncertain (${cash(m.uncertain)})</b>` : ""}</span></div>
    <div class="meta">${counts(x.counts)}</div>
    ${queueRows(x)}
    ${x.parts.map((p) => `<div class="mon-part"><a href="#p/${esc(p.slug)}">Part ${p.k}</a> ${stateLine(p)} <span class="meta">${counts(p.counts)}</span>${queueRows(p)}</div>`).join("")}
    <details data-mdetail="${esc(x.slug)}" ${open ? "open" : ""}><summary class="meta">Scenes, shots and estimate</summary><div class="mon-detail">${open ? detailBody(x) : ""}</div></details></div>`;
}

function detailBody(x) {
  const slugs = x.parts.length ? x.parts.map((p) => [p.slug, `Part ${p.k}`]) : [[x.slug, ""]];
  const estimate = MON.detail[x.slug]?.remaining_usd;
  return `${estimate ? `<div class="meta">Still to spend (estimate): about ${cash(estimate[1])}, at most ${cash(estimate[2])}</div>` : `<div class="meta">${MON.detail[x.slug] ? "No estimate for what is left." : "Loading…"}</div>`}
    ${slugs.map(([slug, label]) => (MON.detail[slug]?.scenes || []).map((s) => `<div class="mon-scene"><span class="meta">${label ? label + " · " : ""}Scene ${s.id} · voice ${s.voice ? "✓" : "-"}</span>
      ${s.shots.map((h) => `<span class="mon-shot ${h.picture}" title="${esc(h.error || "")}">${esc(h.id)} ${h.picture === "done" ? "✓" : h.picture === "failed" ? "✗" : h.picture === "running" ? "…" : "-"}</span>`).join("")}</div>`).join("")).join("")}`;
}

async function loadDetail(x) {
  const slugs = [x.slug, ...x.parts.map((p) => p.slug)];
  try {
    for (const slug of slugs) MON.detail[slug] = await api("GET", `/api/monitor/${encodeURIComponent(slug)}`);
  } catch (e) { return toast("⚠️ " + e.message); }
  const box = $(`[data-mdetail="${x.slug}"] .mon-detail`);
  if (box) box.innerHTML = detailBody(x);
}

function bindMonitor() {
  $$("[data-mdetail]").forEach((el) => {
    const x = MON.view?.videos.find((v) => v.slug === el.dataset.mdetail);
    el.ontoggle = () => {
      if (el.open) { MON.open.add(x.slug); el.querySelector(".mon-detail").innerHTML = detailBody(x); loadDetail(x); }
      else MON.open.delete(x.slug);
    };
    if (el.open) loadDetail(x);
  });
  const act_ = async (method, url, ok) => {
    try { await api(method, url); toast(ok); } catch (e) { toast("⚠️ " + e.message); }
    loadMonitor();
  };
  const q = (slug) => `/api/projects/${encodeURIComponent(slug)}/queue`;
  $$("[data-mpause]").forEach((b) => (b.onclick = () => act_("POST", `${q(b.dataset.mpause)}/pause`, "Paused - the running step finishes, the rest waits")));
  $$("[data-mcontinue]").forEach((b) => (b.onclick = () => act_("POST", `${q(b.dataset.mcontinue)}/continue`, "Continuing")));
  $$("[data-mcancel]").forEach((b) => (b.onclick = () => act_("DELETE", `${q(b.dataset.slug)}/${b.dataset.mcancel}`, "Removed from the queue")));
}

async function loadMonitor() {
  if (!$("#monitorBox")) return;
  try { MON.view = await api("GET", "/api/monitor"); } catch (e) { return toast("⚠️ " + e.message); }
  const box = $("#monitorBox");
  if (box) { box.innerHTML = monitorBody(); bindMonitor(); }
}
