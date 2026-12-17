// The Video Studio page: every video being made, waiting for you or stopped, in one place, and the BHIM chat it came from.

let vsTimer = null;

async function renderVideoStudioPage() {
  clearTimeout(vsTimer);
  setTop([["Video Studio"]], `<a href="#new"><button class="primary">⊕ New video</button></a>`);
  let d;
  try { d = await api("GET", "/api/video-studio"); } catch (e) { return toast("⚠️ " + e.message); }
  if (ROUTE[0] !== "videostudio") return;
  const c = d.count;
  const pill = { running: "run", queued: "", waiting: "wait", failed: "bad", paused: "wait", stopped: "wait" };
  const label = { running: "making now", queued: "queued", waiting: "waiting on you", failed: "stopped by an error", paused: "paused", stopped: "stopped" };
  const stage = (k) => (STAGES.find(([x]) => x === k) || ["", k])[1];
  const shape = (o) => o === "vertical" ? "9:16" : o === "horizontal" ? "16:9" : "";
  const row = (v) => {
    const live = v.status === "running" || v.status === "queued";
    const pct = v.progress != null ? v.progress : v.stage_progress;
    return `<div class="prow" data-vs="${esc(v.slug)}">
      <div class="pthumb" style="${v.thumb ? `background-image:url('${esc(v.thumb)}')` : ""}"></div>
      <div class="grow"><div class="title">${esc(v.title)}</div>
        <div class="meta">${esc(stage(v.stage))} · ${esc((v.genre_label || "").replace(/^\S+\s/, ""))}${v.channel_id ? ` · ${esc(chName(v.channel_id))}` : ""}${shape(v.orientation) ? ` · ${shape(v.orientation)}` : ""}${v.part_of ? " · a part of a long video" : ""}</div>
        ${v.message ? `<div class="meta hi" style="margin-top:4px">${esc(v.message)}</div>` : ""}
        ${live || pct != null ? `<div class="progress" style="margin-top:8px"><span style="width:${Math.round((pct != null ? pct : 0.12) * 100)}%"></span></div>` : ""}
        ${v.chat ? `<div class="meta" style="margin-top:6px">Started from the BHIM chat <a href="#chat/${esc(v.chat.id)}">${esc(v.chat.title)}</a>${v.chat.busy ? ` · <span class="pill run">BHIM still working</span>` : ""}</div>` : ""}</div>
      <span class="pill ${pill[v.status]}">${label[v.status]}</span>
      ${live ? `<button class="small danger" data-stop="${esc(v.slug)}">■ Stop</button>` : ""}
      ${v.attention && !v.attention.action.open ? actBtn(v.attention.action) : ""}
      <a href="#p/${esc(v.slug)}"><button class="small primary">Open →</button></a></div>`;
  };
  const group = (title, hint, list) => list.length ? `<div class="group-h">${title} <span class="meta">${hint}</span></div>${list.map(row).join("")}` : "";
  const by = (...s) => d.videos.filter((v) => s.includes(v.status));
  $("#main").innerHTML = `
    <div class="ph"><div><h1>Video Studio</h1><div class="sub">Videos being made or waiting for you, whether you started them here or in a BHIM chat. Open any one to work on it.</div></div></div>
    <div class="stats"><div class="stat run"><div class="meta">Making now</div><div class="n">${c.running}</div></div>
      <div class="stat wait"><div class="meta">Waiting on you</div><div class="n">${c.waiting}</div></div>
      <div class="stat"><div class="meta">Queued</div><div class="n">${c.queued}</div></div>
      <div class="stat bad"><div class="meta">Stopped</div><div class="n">${c.failed + c.paused + c.stopped}</div></div></div>
    ${d.bhim.length ? `<div class="card"><b>BHIM is working in ${d.bhim.length === 1 ? "a chat" : `${d.bhim.length} chats`}</b>
      <div class="meta">A video from a chat appears below as soon as BHIM starts it. Until then, follow its research in the chat.</div>
      ${d.bhim.map((x) => `<div class="row" style="margin-top:8px"><span class="dot run"></span><span class="grow hi">${esc(x.title)}</span><a href="#chat/${esc(x.id)}"><button class="small">Open chat</button></a></div>`).join("")}</div>` : ""}
    ${group("Making now", "", by("running"))}
    ${group("Waiting on you", "approve or answer to continue", by("waiting"))}
    ${group("Queued", "", by("queued"))}
    ${group("Stopped", "Open one to resume it", by("failed", "paused", "stopped"))}
    ${(d.chat_videos || []).length ? `<div class="group-h">Made inside a BHIM chat <span class="meta">not a Video Studio project, so there are no steps to approve or publish from here</span></div>
      ${d.chat_videos.map((v) => {
        const src = `/bhim-files/${esc(v.chat)}/files/${v.path.split("/").map(encodeURIComponent).join("/")}`;
        return `<div class="card"><div class="row"><b class="grow hi">${esc(v.name)}</b><span class="meta">${(v.size / 1048576).toFixed(1)} MB</span>
          <a href="${src}" download="${esc(v.name)}"><button class="small">Download</button></a><a href="#chat/${esc(v.chat)}"><button class="small">Open chat</button></a></div>
          <div class="meta">From the chat ${esc(v.chat_title)}</div>
          <video controls preload="metadata" src="${src}" style="margin-top:8px;max-height:420px;max-width:100%;border-radius:10px"></video></div>`;
      }).join("")}` : ""}
    ${!d.videos.length ?`<div class="empty">Nothing is being made right now. <a href="#new">Make a video →</a> or <a href="#projects">see all projects →</a></div>` : ""}`;
  $$("[data-vs]").forEach((el) => (el.onclick = (e) => { if (!e.target.closest("[data-action],[data-stop],a,button")) location.hash = `#p/${el.dataset.vs}`; }));
  vsTimer = setTimeout(() => { if (ROUTE[0] === "videostudio") renderVideoStudioPage(); }, c.running || c.queued || d.bhim.length ? 4000 : 15000);
}
