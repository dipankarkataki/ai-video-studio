// 💰 Earnings: what YouTube says each channel earned, and how far it is from earning. Real figures only.
let EARN = null;
let EARN_BUSY = false;

const earnNum = (x, digits = 0) => Number(x || 0).toLocaleString("en-US", { maximumFractionDigits: digits });
const earnDay = (d) => d ? new Date(d + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "";
const earnUsd = (x) => "$" + Number(x || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const EARN_GOALS = { subs: ["Subscribers", ""], hours: ["Watch hours, long videos (last 12 months)", "h"],
  shorts: ["Shorts views (last 90 days)", ""], uploads: ["Public uploads (last 90 days)", ""] };

async function renderEarningsPage() {
  setTop([["💰 Earnings"]], `<button class="small" id="earnRefresh">↻ Refresh from YouTube</button>`);
  $("#earnRefresh").onclick = () => earnRefresh(true);
  $("#main").innerHTML = waiting("Loading…");
  try { EARN = await api("GET", "/api/earnings"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  earnDraw();
  if (EARN.channels.some((c) => c.stale && !c.needs_reconnect)) earnRefresh(false);
}

async function earnRefresh(said) {
  if (EARN_BUSY) return;
  EARN_BUSY = true;
  const b = $("#earnRefresh");
  if (b) { b.disabled = true; b.textContent = "Asking YouTube…"; }
  try {
    EARN = await api("POST", "/api/earnings/refresh");
    (EARN.problems || []).forEach((p) => toast("⚠️ " + p));
    if (said && !(EARN.problems || []).length) toast("Figures updated");
  } catch (e) { toast("⚠️ " + e.message); }
  EARN_BUSY = false;
  if (ROUTE[0] !== "earnings") return;
  if (b) { b.disabled = false; b.textContent = "↻ Refresh from YouTube"; }
  earnDraw();
}

// one series, one colour: a bar per day, each with its own figure on hover
function earnBars(series, label, unit, digits = 0) {
  if (!series || !series.length) return "";
  const max = Math.max(0, ...series.map((x) => x[1])), total = series.reduce((a, x) => a + x[1], 0);
  const show = (v, d = digits) => unit === "$" ? earnUsd(v) : earnNum(v, d) + unit;
  return `<figure class="earn-spark"><figcaption><b>${label}</b><span class="meta">${show(total)} in ${series.length} days · best day ${show(max)}</span></figcaption>
    <div class="earn-bars" role="img" aria-label="${esc(label)}: ${show(total)} over ${series.length} days">${series.map(([d, v]) =>
      `<i title="${earnDay(d)}: ${show(v, Math.max(digits, 1))}"><u style="height:${max && v > 0 ? Math.max(3, (100 * v) / max) : 0}%"></u></i>`).join("")}</div>
    <div class="row meta"><span>${earnDay(series[0][0])}</span><span class="grow"></span><span>${earnDay(series[series.length - 1][0])}</span></div></figure>`;
}

function earnMoney(c) {
  const m = c.money || {};
  const spent = c.spent_usd != null ? `<div class="meta">Spent on AI for this channel's videos so far: <b>${earnUsd(c.spent_usd)}</b> (the studio's estimate).</div>` : "";
  if (m.state !== "ok") {
    const text = {
      reconnect: `<b>Revenue needs one more permission.</b><div class="meta">Reconnect the channel once and allow “View monetary reports”. It is read-only.</div>
        <a href="/api/youtube/connect?channel=${encodeURIComponent(c.id)}"><button class="small primary" style="margin-top:8px">Reconnect to see earnings</button></a>`,
      refresh: `<b>Permission given.</b><div class="meta">Press “Refresh from YouTube” to read the revenue.</div>`,
      not_monetized: `<b>No revenue yet.</b><div class="meta">YouTube reports money only for channels in the Partner Program. Your progress to it is below.</div>`,
      unavailable: `<b>YouTube didn't return the revenue report.</b><div class="meta">${esc(m.why || "Try Refresh again later.")}</div>`,
    }[m.state] || `<div class="meta">Not fetched yet.</div>`;
    return `<div class="card"><h3>Earnings</h3>${text}${spent}</div>`;
  }
  const net = c.spent_usd != null ? m.year - c.spent_usd : null;
  const months = m.months || [];
  const cpm = months.length ? months[months.length - 1].cpm : null;
  return `<div class="card"><h3>Earnings <span class="meta">YouTube's estimate in US$, adjusted by YouTube at month end</span></h3>
    <div class="kpis">${[["last 28 days", earnUsd(m.last28)], ["last 12 months", earnUsd(m.year)],
      ["12 months minus AI spend", net == null ? "-" : (net < 0 ? "−" : "") + earnUsd(Math.abs(net))], ["CPM, latest month", cpm == null ? "-" : earnUsd(cpm)]]
      .map(([l, n]) => `<div class="kpi"><div class="n">${n}</div><div class="l">${l}</div></div>`).join("")}</div>
    ${earnBars((m.days || []).map((d) => [d.day, d.estimatedRevenue]), "Revenue per day", "$", 2)}
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Month</th><th>Total</th><th>From ads (net)</th><th>Ads before YouTube's share</th><th>CPM</th><th>Paid views</th></tr></thead>
      <tbody>${months.slice().reverse().map((r) => `<tr><td>${esc(r.month)}</td><td><b>${earnUsd(r.estimatedRevenue)}</b></td><td>${earnUsd(r.estimatedAdRevenue)}</td>
        <td>${earnUsd(r.grossRevenue)}</td><td>${earnUsd(r.cpm)}</td><td>${earnNum(r.monetizedPlaybacks)}</td></tr>`).join("") || `<tr><td colspan="6" class="meta">No month has revenue yet.</td></tr>`}</tbody></table></div>
    ${(m.videos || []).length ? `<h4>Top earning videos, last 12 months</h4><div class="tbl-wrap"><table class="tbl"><thead><tr><th>Video</th><th>Earned</th><th>Views</th><th>Per 1,000 views</th></tr></thead>
      <tbody>${m.videos.map((v) => `<tr><td class="hi">${esc(v.title)}</td><td><b>${earnUsd(v.estimatedRevenue)}</b></td><td>${earnNum(v.views)}</td><td>${v.views ? earnUsd((1000 * v.estimatedRevenue) / v.views) : "-"}</td></tr>`).join("")}</tbody></table></div>` : ""}
    ${(m.countries || []).length ? `<h4>Where it comes from</h4><div class="chips">${m.countries.map((x) => `<span class="tag">${esc(x.country)} ${earnUsd(x.estimatedRevenue)}</span>`).join("")}</div>` : ""}
    ${spent}</div>`;
}

function earnGoal(key, g) {
  const [label, unit] = EARN_GOALS[key];
  const digits = key === "hours" ? 1 : 0;
  let next = "✓ done";
  if (!g.done) {
    const need = g.per_day != null ? `needs about ${earnNum(g.per_day, g.per_day < 10 ? 1 : 0)}${unit} a day${key === "shorts" ? " for 90 days" : " to get there in 6 months"} · you average ${earnNum(g.pace, 2)}` : "";
    next = key === "uploads" ? `${g.need - g.have} more to upload` : `${g.date ? "about " + earnDay(g.date) : "not at this pace"} · ${need}`;
  }
  return `<div class="earn-goal"><div class="row"><span class="grow">${label}</span><b>${earnNum(g.have, digits)}</b><span class="meta">of ${earnNum(g.need)} · ${g.have && g.share < 0.01 ? "&lt;1" : Math.floor(g.share * 100)}%</span></div>
    <div class="progress ${g.done ? "done" : ""}"><span style="width:${g.have ? Math.max(1, g.share * 100) : 0}%"></span></div>
    <div class="meta">${next}</div></div>`;
}

function earnTiers(c) {
  const pv = c.per_video || {};
  return `<div class="card"><h3>Road to monetization</h3>
    <div class="meta">Subscribers, plus <b>either</b> watch hours <b>or</b> Shorts views. Dates assume your pace of the last 28 days, with old days dropping out of YouTube's window.</div>
    ${c.tiers.map((t) => {
      const more = [];
      if (!t.reached && pv.videos) {
        const h = t.goals.hours, s = t.goals.subs;
        if (!h.done && pv.hours > 0) more.push(`${earnNum(Math.ceil((h.need - h.have) / pv.hours))} more long videos like your average for the watch hours`);
        if (!s.done && pv.subs > 0) more.push(`${earnNum(Math.ceil((s.need - s.have) / pv.subs))} for the subscribers`);
      }
      return `<section class="earn-tier"><div class="row"><b class="grow">${esc(t.name)}</b>
          <span class="pill ${t.reached ? "ok" : t.eta ? "wait" : ""}">${t.reached ? "✓ requirements met" : t.eta ? "about " + earnDay(t.eta) : "not at this pace"}</span></div>
        <div class="meta">${esc(t.money)}${t.starts ? ` · applies from ${earnDay(t.starts)}` : ""}${t.id === "full" && !t.reached && (!t.eta || t.eta >= "2027-02-01") ? " · at your pace this closes before you get there, so the figures from 1 Feb 2027 are the ones to aim for" : ""}</div>
        <div class="earn-goals">${earnGoal("subs", t.goals.subs)}${earnGoal("hours", t.goals.hours)}${earnGoal("shorts", t.goals.shorts)}${t.goals.uploads ? earnGoal("uploads", t.goals.uploads) : ""}</div>
        ${more.length ? `<div class="meta">That is roughly ${more.join(", and ")} (from your ${pv.videos} watched videos: ${earnNum(pv.hours, 1)} h and ${earnNum(pv.subs, 1)} subscribers each).</div>` : ""}</section>`;
    }).join("")}
    <div class="meta">Counted by the studio from YouTube Analytics (data up to ${earnDay(c.figures.through)}; Shorts by ${esc(c.figures.shorts_counted)}). The official count is on YouTube Studio's Earn tab, which also leaves out private, unlisted, deleted and advertised views.</div></div>`;
}

function earnChecks(c) {
  return `<div class="card"><h3>Also required <span class="meta">tick what you have done - YouTube doesn't report these</span></h3>
    ${Object.entries(c.checklist).map(([k, x]) => `<label class="check"><input type="checkbox" data-earntick="${esc(k)}" data-ch="${esc(c.id)}" ${x.done ? "checked" : ""}> <span>${esc(x.label)}</span></label>`).join("")}</div>`;
}

function earnChannel(c) {
  const head = `<div class="earn-head">${c.thumb ? `<img src="${esc(c.thumb)}" alt="">` : ""}<div class="grow"><h2>${esc(c.channel?.title || c.title || "Channel")}</h2>
      <div class="meta">${c.channel ? `${earnNum(c.channel.subscribers)} subscribers · ${earnNum(c.channel.views)} views · ${earnNum(c.channel.videos)} videos · ` : ""}${c.fetched_at ? "updated " + new Date(c.fetched_at * 1000).toLocaleString() : "not fetched yet"}</div></div></div>`;
  if (c.needs_reconnect) return `${head}<div class="card">The YouTube sign-in expired. <a href="/api/youtube/connect?channel=${encodeURIComponent(c.id)}"><button class="small primary">Reconnect</button></a></div>`;
  if (!c.channel) return `${head}${waiting("Reading this channel's figures…")}`;
  const h = c.history;
  return `${head}${earnMoney(c)}${earnTiers(c)}
    <div class="card"><h3>Last 90 days</h3><div class="earn-sparks">${earnBars(h.subs, "Net new subscribers", "")}${earnBars(h.views, "Views", "")}${earnBars(h.hours, "Watch hours, long videos", " h", 1)}${earnBars(h.shorts, "Shorts views", "")}</div></div>
    ${(c.top || []).length ? `<div class="card"><h3>What brings watch time <span class="meta">last 12 months</span></h3><div class="tbl-wrap"><table class="tbl"><thead><tr><th>Video</th><th>Watch hours</th><th>Views</th><th>Subscribers gained</th></tr></thead>
      <tbody>${c.top.map((v) => `<tr><td class="hi">${esc(v.title)}</td><td>${earnNum(v.estimatedMinutesWatched / 60, 1)}</td><td>${earnNum(v.views)}</td><td>${earnNum(v.subscribersGained)}</td></tr>`).join("")}</tbody></table></div></div>` : ""}
    ${earnChecks(c)}`;
}

function earnDraw() {
  const e = EARN;
  const body = !e.connected ? `<div class="empty">Connect YouTube on the <a href="#grow">Grow page</a> to see earnings.</div>`
    : !e.channels.length ? `<div class="empty">This profile has no YouTube channel chosen. Pick it under <a href="#channels">Channels</a>.</div>`
    : e.channels.map(earnChannel).join("");
  $("#main").innerHTML = `<div class="ph"><div><h1>Earnings</h1><div class="sub">Real figures from YouTube, and what is left before your channel can earn.</div></div></div>${body}
    <div class="meta" style="margin-top:8px">Rules checked ${earnDay(e.rules_checked)}:
      <a href="https://support.google.com/youtube/answer/72851" target="_blank" rel="noopener">YouTube Partner Program</a> ·
      <a href="https://support.google.com/youtube/answer/13429240" target="_blank" rel="noopener">the 500-subscriber tier</a> ·
      <a href="https://support.google.com/youtube/answer/12843009" target="_blank" rel="noopener">changes from 1 Feb 2027</a>. YouTube can change them; it also reviews every channel before approving it.</div>`;
  $$("[data-earntick]").forEach((b) => (b.onchange = async () => {
    try { await api("POST", "/api/earnings/checklist", { channel: b.dataset.ch, item: b.dataset.earntick, done: b.checked }); }
    catch (err) { toast("⚠️ " + err.message); b.checked = !b.checked; }
  }));
}
