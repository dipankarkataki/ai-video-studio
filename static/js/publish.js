// 🚀 Publish: everything of the selected channel that is ready to go out, almost ready, scheduled or published.

let PUB = null;
let pubTimer = null;

async function renderPublishPage() {
  setTop([["🚀 Publish"]]);
  $("#main").innerHTML = waiting("Loading…");
  await pubLoad();
}

async function pubLoad() {
  clearTimeout(pubTimer);
  if (ROUTE[0] !== "publish") return;
  try { PUB = await api("GET", "/api/publish"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  pubRender();
  if (PUB.ready.some((x) => x.status.state === "uploading")) pubTimer = setTimeout(pubLoad, 3000);
}

function pubName(x) {
  return x.part ? `<span class="tag">Part ${x.part.k}/${x.part.n}</span> ` : "";
}

function pubRow(x, mode) {
  const st = x.status || {};
  const thumb = x.thumb ? `<img src="${esc(x.thumb)}" alt="">` : `<div class="pub-noimg">🎬</div>`;
  const shorts = (x.shorts || []).length ? `<div class="meta">📱 ${x.shorts.length} Short${x.shorts.length > 1 ? "s" : ""}:
      ${x.shorts.map((s) => s.uploaded ? `<a href="${esc(s.uploaded)}" target="_blank" rel="noopener">#${s.n} ✓</a>`
        : mode === "ready" && x.can_upload ? `<button class="small ghost" data-pubshort="${esc(x.slug)}|${s.n}">#${s.n} upload</button>` : `#${s.n}`).join(" ")}</div>` : "";
  let right = "";
  if (mode === "ready") {
    if (st.state === "uploading") right = `<span class="pill run">${esc(st.label)}</span>`;
    else if (!x.destination) right = `<a href="#channels" class="meta">Choose its YouTube channel →</a>`;
    else if (!x.can_upload) right = `<a href="#grow" class="meta">Reconnect ${esc(x.destination)} to upload →</a>`;
    else right = `<div class="pub-up" data-slug="${esc(x.slug)}">
        <select class="small pub-priv">${[["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"], ["schedule", "Schedule…"]]
          .map(([v, l]) => `<option value="${v}" ${v === (SYS.prefs?.DEFAULT_UPLOAD_PRIVACY || "private") ? "selected" : ""}>${l}</option>`).join("")}</select>
        <input type="datetime-local" class="small pub-when" hidden>
        <label class="check small"><input type="checkbox" class="pub-kids" ${x.kids ? "checked" : ""}> kids</label>
        <button class="small primary pub-go">${st.state === "paused" ? "Continue upload" : "📤 Upload"}</button></div>`;
  } else if (mode === "almost") {
    right = `<a href="#p/${esc(x.slug)}"><button class="small primary">Review & approve →</button></a>`;
  } else {
    right = `<span class="pill ${st.state === "scheduled" ? "wait" : "ok"}">${esc(st.label)}${st.at ? " · " + new Date(st.at).toLocaleString() : ""}</span>
      ${st.url ? `<a href="${esc(st.url)}" target="_blank" rel="noopener" class="small">▶ YouTube</a>` : ""}`;
  }
  return `<div class="pub-row"><a href="#p/${esc(x.slug)}/publish" class="pub-thumb">${thumb}</a>
    <div class="grow pub-main"><a href="#p/${esc(x.slug)}/publish" class="pub-title hi">${pubName(x)}${esc(x.title || "")}</a>
      <div class="meta">${x.series_title ? esc(x.series_title) + " · " : ""}${x.duration ? fmtDur(x.duration) : ""}
        ${x.launch != null ? ` · launch check <b>${x.launch}/10</b>` : ""}${x.destination ? ` · to 📺 ${esc(x.destination)}` : ""}</div>${shorts}</div>
    <div class="pub-act">${right}</div></div>`;
}

function pubRender() {
  const p = PUB;
  const chName = (CHANNELS.find((c) => c.id === p.channel) || {}).name;
  const block = (title, items, mode, empty) => `<div class="card flush"><div class="card-head">${title} <span class="tag">${items.length}</span></div>
    ${items.length ? items.map((x) => pubRow(x, mode)).join("") : `<div class="meta" style="padding:14px 16px">${empty}</div>`}</div>`;
  $("#main").innerHTML = `<div class="ph"><div><h1>Publish</h1><div class="sub">${chName ? `📺 ${esc(chName)} - ` : "All channels - "}videos ready to go out, almost ready, and already on YouTube.</div></div></div>
    ${block("Ready to publish", p.ready, "ready", "Nothing waiting. Approved videos and episodes appear here.")}
    ${p.almost.length ? block("Almost ready - waiting for your final approval", p.almost, "almost", "") : ""}
    ${block("Scheduled & published", p.done, "done", "Nothing uploaded yet.")}
    <div class="meta" style="margin-top:8px">Uploads only happen on your click. Until your Google Cloud project passes YouTube's free API audit, YouTube keeps uploads private.</div>`;
  $$(".pub-up").forEach((box) => {
    const sel = $(".pub-priv", box), when = $(".pub-when", box);
    sel.onchange = () => { when.hidden = sel.value !== "schedule"; };
    $(".pub-go", box).onclick = async () => {
      const x = p.ready.find((r) => r.slug === box.dataset.slug);
      const v = sel.value;
      if (v === "schedule" && !when.value) return toast("Pick the date and time it goes public");
      if (!confirm(`Upload "${x.title}" to ${x.destination} (${v === "schedule" ? "scheduled for " + new Date(when.value).toLocaleString() : v})?`)) return;
      try {
        await api("POST", `/api/projects/${encodeURIComponent(x.slug)}/upload`, { privacy: v === "schedule" ? "private" : v,
          publish_at: v === "schedule" ? new Date(when.value).toISOString() : null, made_for_kids: $(".pub-kids", box).checked });
        toast("Uploading…"); pubLoad();
      } catch (e) { toast("⚠️ " + e.message); }
    };
  });
  $$("[data-pubshort]").forEach((b) => (b.onclick = async () => {
    const [slug, n] = b.dataset.pubshort.split("|");
    if (!confirm("Upload this Short (private)?")) return;
    try { await api("POST", `/api/projects/${encodeURIComponent(slug)}/upload`, { privacy: "private", short: +n }); toast("Uploading the Short…"); pubLoad(); }
    catch (e) { toast("⚠️ " + e.message); }
  }));
}
