// Packaging lab (Publish tab) and the video autopsy (Grow).
async function loadPackaging() {
  const slug = data.slug;
  if (!$("#packBox")) return;
  let p;
  try { p = await api("GET", `/api/projects/${encodeURIComponent(slug)}/packaging`); } catch (e) { return; }
  const box = $("#packBox");
  if (!box || data.slug !== slug) return;
  const kit = data.final?.youtube || {};
  const ideas = [["Next in the series", kit.next_videos], ["Moments for Shorts", kit.shorts_ideas], ["Ending line", kit.call_to_action_hi ? [kit.call_to_action_hi] : []]].filter(([, x]) => x?.length);
  if (!p.concepts.length && !ideas.length) return;
  box.innerHTML = `${p.concepts.length ? `<div class="card"><h3>🎯 Thumbnail concepts</h3><div class="meta">Three different bets. Drawing one is a paid picture; putting one in use keeps the old one and changes nothing on YouTube.</div>
    <div class="cast-grid">${p.concepts.map((c) => `<div class="cast-card"><div class="cast-sheet">${c.image ? `<img src="${file(c.image)}?v=${Date.now()}" alt="Concept ${c.n}">` : `<span class="meta">Not drawn</span>`}</div>
      <div class="cast-body"><b class="hi">${esc(c.text_hi)}</b><div class="meta">${esc(c.why)}</div>
      <div class="row" style="margin-top:6px;flex-wrap:wrap"><button class="small" data-pdraw="${c.n}" ${busy() ? "disabled" : ""}>${c.image ? "Draw again (paid)" : "Draw (paid)"}</button>${c.image ? `<button class="small primary" data-puse="${c.n}" ${busy() ? "disabled" : ""}>Use</button>` : ""}</div></div></div>`).join("")}</div>
    ${p.history.length ? `<details><summary class="meta">What was in use, and the figures then</summary>${p.history.slice().reverse().map((h) => `<div class="meta">${new Date(h.at * 1000).toLocaleString()} · ${esc(h.why)} · <span class="hi">${esc(h.title || "")}</span> · ${h.views == null ? "no views figure" : `${fmtN(h.views)} views`} · ${h.ctr == null ? "no click-through figure" : `${h.ctr}% click-through`}</div>`).join("")}</details>` : ""}</div>` : ""}
    ${ideas.length ? `<div class="card"><h3>➡️ After this video</h3>${ideas.map(([label, rows]) => `<div class="meta" style="margin-top:6px"><b>${label}</b></div>${rows.map((x) => `<div>${esc(x)}</div>`).join("")}`).join("")}</div>` : ""}`;
  const url = (n, what) => `/api/projects/${encodeURIComponent(slug)}/packaging/${n}/${what}`;
  $$("[data-pdraw]", box).forEach((b) => (b.onclick = () => confirm("Draw this concept? It is one paid picture.") && act(() => api("POST", url(b.dataset.pdraw, "draw")), "Drawing…")));
  $$("[data-puse]", box).forEach((b) => (b.onclick = () => act(() => api("POST", url(b.dataset.puse, "use")), "Now the thumbnail - redraw the title if you want it on the picture")));
}

const autopsyValue = (c, x) => x == null ? "-" : c.unit === "%" ? `${x}%` : String(x);

function bindAutopsy() {
  $$("[data-autopsy]").forEach((b) => (b.onclick = async () => {
    const box = $("#autopsyBox");
    let a;
    try { a = await api("GET", `/api/autopsy/${encodeURIComponent(b.dataset.autopsy)}`); } catch (e) { return toast("⚠️ " + e.message); }
    box.innerHTML = `<div class="card"><div class="row" style="flex-wrap:wrap"><b>Autopsy: ${esc(a.title)}</b><span class="grow"></span><button class="small ghost" id="autopsyClose">Close</button></div>
      <div class="meta">Compared with the median of your other ${a.short ? "Shorts" : "videos"}. A figure YouTube didn't give is not guessed.</div>
      ${a.claims.map((c) => `<div class="row prod-row" title="${esc(a.definitions[c.key === "new_viewers" ? "subscribed" : c.key] || "")}"><span class="grow">${esc(c.label)}</span><span class="meta">${autopsyValue(c, c.value)}${c.usual == null ? "" : ` · usual ${autopsyValue(c, c.usual)} (${c.compared_with} videos)`}</span><span class="pill">${esc(c.verdict)}</span></div>`).join("")}
      ${a.prediction.gap == null ? "" : `<div class="meta">Predicted ${a.prediction.predicted}% watched, got ${a.prediction.real}% (${a.prediction.gap > 0 ? "+" : ""}${a.prediction.gap} points).</div>`}
      ${a.drops.length ? `<h4>Where viewers left</h4>${a.drops.map((d) => `<div class="meta">Scene ${d.scene} at ${Math.floor(d.at_s / 60)}:${String(d.at_s % 60).padStart(2, "0")}: ${d.lost_points} points lost · <span class="hi">${esc(d.text)}</span></div>`).join("")}` : `<div class="meta">No scene-by-scene figures: the video isn't linked to a studio project, or has no retention curve.</div>`}
      ${a.traffic ? `<h4>Where views came from</h4>${a.traffic.map((t) => `<div class="meta">${esc(t.source.replaceAll("_", " ").toLowerCase())}: ${t.share}% (${fmtN(t.views)})</div>`).join("")}` : `<div class="meta">Traffic sources: not available.</div>`}</div>`;
    $("#autopsyClose").onclick = () => (box.innerHTML = "");
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }));
}
