// Long videos: the main project's overview - every part with its state and the one next action.

// "No long video needed": the long video is complete with its parts
const noFullVideo = (slug) => ({ label: "No long video needed", method: "POST", url: `/api/projects/${slug}/parts/no-full-video`,
  confirm: "Mark this long video complete without joining the parts? Nothing is made, spent or deleted, and you can undo it." });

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
    return `<div class="card"><div class="row"><b style="font-size:16px">Part ${p.k}</b>
        <span class="pill ${ip.cls === "ok" ? "ok" : ip.cls === "run" ? "run" : ip.cls === "wait" ? "wait" : ""}">${esc(ip.label)}</span>
        <span class="grow"></span>${btn}</div>
      ${c?.attention ? `<div class="meta" style="margin-top:6px">⚑ ${esc(c.attention.text)}</div>` : ""}
      ${what ? `<div class="meta" style="margin-top:6px">${what}</div>` : ""}
      ${!p.slug && !startable ? `<div class="meta" style="margin-top:6px">Can start once part ${p.k - 1}'s script is approved - it continues from there with the same voices, characters and look.</div>` : ""}</div>`;
  }).join("");
  const allDone = s.parts.every((p) => p.status === "done" || p.status === "joined");
  const skipped = s.full_video === "skipped";      // you said no full video is needed
  const made = data.stage === "done" && data.series?.full_video !== "skipped";
  const create = allDone && !made ? { label: "Create full video", method: "POST",
    url: `/api/projects/${data.slug}/parts/merge${data.final?.video ? "?replace=true" : ""}`,
    confirm: (data.final?.video ? "This replaces your finished full video; the old one is kept in publish/previous. " : "")
      + "Create the full video? The parts are joined on your computer. Its upload title, description and thumbnail use a small paid AI call." } : null;
  const ep = s.publish_as === "episodes";
  const locked = s.parts.some((p) => p.status === "done" || p.status === "joined");
  const other = { label: ep ? "Switch to one long video" : "Switch to separate episodes", method: "POST",
    url: `/api/projects/${data.slug}/publish-as`, body: { mode: ep ? "one" : "episodes" },
    confirm: ep ? "Join the parts into one long video instead? (intro and ending once; parts lose their own recap/teaser framing)"
      : "Publish each part as its own episode? Parts not yet approved get the channel's intro and ending and their own title; rewrite a part's script to add its recap and teaser." };
  return `
    <div class="card"><b>🧩 ${ep ? "Story in episodes" : "Long video"} · ${s.n} parts</b> <span class="meta">(${data.settings.duration_min} min in total, ≤ ${SYS.video_target_min || 15} min each)</span>
      <div class="meta" style="margin-top:6px">${ep
        ? "Each part is its <b>own video</b>: the channel's intro and ending, its own title card, a recap at the start and a cliffhanger at the end, its own YouTube kit - publish each one from the 🚀 Publish page as soon as it's approved."
        : "Each part goes through the usual approvals, one after another, with the same narrator, characters and look. When every part is approved, you can create <b>one full video</b> (intro and title once, ending once, one set of subtitles, chapters and the upload kit)."}</div>
      <div class="row" style="margin-top:8px">${locked ? `<span class="meta">Publishing mode is fixed once a part is approved.</span>`
        : `<button class="small" data-action='${esc(JSON.stringify(other))}'>${esc(other.label)}</button>`}</div></div>
    ${rows}
    ${footer(skipped ? `<span class="grow meta">✓ Completed without a full video (your choice). The parts stay as they are.</span>
      <button data-action='${esc(JSON.stringify({ label: "I want the full video after all", method: "POST", url: `/api/projects/${data.slug}/parts/want-full-video` }))}'>I want the full video after all</button>`
    : `<span class="grow meta">${made ? "The full video is made." : allDone
        ? `All parts are approved. Nothing is joined until you click.${ep ? " The episodes stay as they are." : ""}`
        : `Full video: available when every part is approved (waiting for part ${s.parts.filter((p) => p.status !== "done" && p.status !== "joined").map((p) => p.k).join(", ")}).`}</span>
      ${allDone && !made ? `<button data-action='${esc(JSON.stringify(noFullVideo(data.slug)))}'>No long video needed</button>` : ""}
      <button class="primary" ${create ? `data-action='${esc(JSON.stringify(create))}'` : "disabled"}>🔗 Create full video</button>`)}`;
}
