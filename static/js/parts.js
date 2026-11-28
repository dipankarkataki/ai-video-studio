// Long videos: the main project's overview - every part with its state and the one next action.

function renderParts() {
  const s = data.series;
  const info = seriesInfo(data);
  const rows = s.parts.map((p) => {
    const ip = info?.parts.find((x) => x.k === p.k) || { label: p.slug ? "" : "not started", cls: "" };
    const c = ip.card;
    const what = s.outline ? `${esc(s.outline[p.k - 1]?.title_en || "")} - ${esc(s.outline[p.k - 1]?.covers || "")}`
      : s.texts ? `<span class="hi">${esc((s.texts[p.k - 1] || "").slice(0, 160))}…</span>` : "";
    const startable = info?.action && info.action.url?.endsWith(`/parts/${p.k}/start`);
    const btn = p.slug
      ? `<a href="#p/${p.slug}"><button class="small ${c?.attention ? "primary" : ""}">${c?.attention ? esc(c.attention.action.label || "Open") : p.status === "done" ? "Open" : "Continue"} part ${p.k} →</button></a>`
      : startable ? `<button class="small primary" data-action='${esc(JSON.stringify(info.action))}'>▶ Start part ${p.k}</button>`
      : `<button class="small" disabled title="Approve part ${p.k - 1}'s script first">▶ Start part ${p.k}</button>`;
    return `<div class="card"><div class="row"><b style="font-size:16px">भाग ${p.k}</b>
        <span class="pill ${ip.cls === "ok" ? "ok" : ip.cls === "run" ? "run" : ip.cls === "wait" ? "wait" : ""}">${esc(ip.label)}</span>
        <span class="grow"></span>${btn}</div>
      ${c?.attention ? `<div class="meta" style="margin-top:6px">⚑ ${esc(c.attention.text)}</div>` : ""}
      ${what ? `<div class="meta" style="margin-top:6px">${what}</div>` : ""}
      ${!p.slug && !startable ? `<div class="meta" style="margin-top:6px">Can start once part ${p.k - 1}'s script is approved - it continues from there with the same voices, characters and look.</div>` : ""}</div>`;
  }).join("");
  const allDone = s.parts.every((p) => p.status === "done" || p.status === "joined");
  const mergeAct = info?.action?.url?.endsWith("/parts/merge") ? info.action : null;
  return `
    <div class="card"><b>🧩 Long video · ${s.n} parts</b> <span class="meta">(${data.settings.duration_min} min in total)</span>
      <div class="meta" style="margin-top:6px">Each part goes through the usual approvals, one after another, with the same narrator, characters and look.
      When every part is approved, merge them into <b>one complete video</b> (intro and title once, ending once, one set of subtitles, chapters and the upload kit).</div></div>
    ${rows}
    ${footer(`<span class="grow meta">${allDone ? "All parts are approved." : `Merge becomes available when every part is approved (waiting for part ${s.parts.filter((p) => p.status !== "done" && p.status !== "joined").map((p) => p.k).join(", ")}).`}</span>
      <button class="primary" ${mergeAct ? `data-action='${esc(JSON.stringify(mergeAct))}'` : "disabled"}>🔗 Merge all parts → complete video</button>`)}`;
}
