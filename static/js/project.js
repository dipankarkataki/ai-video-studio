// The project page: header, steps, job status, routing to the step screens.
// ------------------------------------------------------------------ project view

async function openProject(slug) {
  current = slug;
  lastSig = "";
  asSig = "";
  pendingFiles = [];
  document.body.classList.remove("no-project");
  history.replaceState(null, "", "/?p=" + encodeURIComponent(slug) + (location.hash || "#studio"));
  await refresh(true);
  loadSidebar();
}

function signature(d) {
  // everything except live progress text, so typing isn't interrupted by progress updates
  const j = d.job || {};
  return JSON.stringify([d.stage, d.research, d.script, d.test, d.final, d.preview, d.settings, d.branding, j.state, j.name, d.queue]);
}

async function refresh(force = false) {
  if (!current) return;
  let d;
  try { d = await api("GET", "/api/projects/" + encodeURIComponent(current)); }
  catch (e) { toast("⚠️ " + e.message); return; }
  data = d;
  renderJob();
  renderAssistant();
  const sig = signature(d);
  const editing = document.activeElement && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)
    && $("#main").contains(document.activeElement);
  if (force || (sig !== lastSig && !editing)) {
    const prevState = JSON.parse(lastSig || "[]")[8];
    lastSig = sig;
    render();
    if (prevState === "running" && d.job?.state !== "running") loadSidebar();
  }
  schedulePoll();
}

function busy() {
  return data && (data.job?.state === "running" || (data.queue || []).length > 0);
}

function schedulePoll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(() => refresh(false), busy() ? 2500 : 15000);
}

function renderJob() {
  const box = $("#jobBox");
  if (!box || !data) return;
  const j = data.job || {};
  const q = data.queue || [];
  if (j.state === "running" || q.length) {
    const pct = j.total ? Math.round((100 * j.done) / j.total) : 5;
    box.className = "job";
    box.innerHTML = `<div class="msg">⏳ ${esc(j.message || "Working…")}</div>
      ${q.length ? `<div class="meta">Queued next: ${esc(q.join(", "))}</div>` : ""}
      <div class="bar"><div style="width:${pct}%"></div></div>`;
  } else if (j.state === "error" || j.state === "paused") {
    box.className = "job error";
    box.innerHTML = `<div class="row"><div class="msg grow">${j.state === "paused" ? "⏸ Paused" : "⚠️ Failed"} during "${esc(j.name)}": ${esc(j.message)}</div>
      <button class="primary small" id="resumeBtn">↻ Resume</button></div>
      ${j.error ? `<details><summary class="meta">Details</summary><pre>${esc(j.error)}</pre></details>` : ""}`;
    $("#resumeBtn").onclick = () => act(() => api("POST", `/api/projects/${current}/resume`), "Resuming from the saved checkpoint…");
  } else if (j.warnings) {
    box.className = "job error";
    box.innerHTML = `<div class="msg">⚠️ ${esc(j.warnings)}</div>`;
  } else {
    box.className = "";
    box.innerHTML = "";
  }
}

function render() {
  const d = data;
  const sc = d.script;
  const idx = STAGE_INDEX[d.stage] ?? 0;
  const steps = STAGES.map(([key, label], i) => (SYS.stills_mode && ["test_video", "clips"].includes(key)) ? ""
    : `<div class="step ${i < idx ? "done" : i === idx ? "now" : ""}">${i < idx ? "✓ " : ""}${label}</div>`).join("");
  const R = {
    research: renderResearch, script: renderScript, voice: renderVoice, test_image: renderTestImage,
    images: renderImages, test_video: renderTestVideo, clips: renderClips, review: renderReview, done: renderDone,
  }[d.stage] || renderResearch;
  const RR = d.kind === "series" && d.stage !== "done" ? renderParts : R;

  $("#main").innerHTML = `
    <div class="row"><div class="grow">
      <h1 class="hi">${esc(sc?.title_hi || d.topic)}</h1>
      <div class="sub"><select id="projChannel" class="small" title="Who this video is for" ${busy() || d.stage === "done" ? "disabled" : ""}>
          <option value="">📺 No channel (broad audience)</option>
          ${CHANNELS.map((c) => `<option value="${esc(c.id)}" ${c.id === d.settings.channel_id ? "selected" : ""}>📺 ${esc(c.name)}</option>`).join("")}
        </select> · ${esc((SYS.genres.find((g) => g.id === d.settings.genre) || {}).label || "")} · ${esc(sc?.title_en || "")} · ${d.settings.duration_min} min · folder: <code>projects/${esc(d.slug)}/</code> <span class="meta" id="projSpend"></span></div></div>
      <button class="small danger" id="delBtn">🗑️ ${d.stage === "done" ? "Delete video" : "Delete project"}</button></div>
    ${d.kind === "series" ? "" : `<div class="steps">${steps}</div>`}
    <div id="jobBox"></div>
    ${advisorCard()}
    ${d.part_of ? `<div class="card">🧩 <b>Part ${d.part_of.k} of ${d.part_of.n}</b> of a long video -
      <a href="#" data-openpart="${esc(d.part_of.id)}">open the main project</a>. The intro, title, ending, YouTube kit and thumbnails are made once, for the complete video.
      ${d.part_of.k < d.part_of.n ? `After you approve this part's script you can start part ${d.part_of.k + 1} from the main project.`
        : "This is the last part: when every part is approved, merge them from the main project."}
      <div style="margin-top:8px"><button class="small" data-openpart="${esc(d.part_of.id)}">🧩 Go to the main project ›</button></div></div>` : ""}
    ${d.stage !== "done" && !d.part_of ? bumperCard() : ""}
    ${RR()}
    ${downloadsCard()}`;
  renderJob();
  bindAdvisor();
  loadProjectSpend();
  $$("#delBtn, #delBtn2").forEach((b) => (b.onclick = removeProject));
  $$("[data-openpart]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openProject(a.dataset.openpart); }));
  $$("[data-startpart]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("POST", `/api/projects/${current}/parts/${b.dataset.startpart}/start`);
      await loadSidebar();
      openProject(r.slug);
    } catch (e) { toast("⚠️ " + e.message); b.disabled = false; }
  }));
  const mg = $("#mergeParts");
  if (mg) mg.onclick = () => confirm("Merge all parts into one complete video? Afterwards the part projects are removed (their scripts are kept).")
    && act(() => api("POST", `/api/projects/${current}/parts/merge`), "Joining the parts into one video…");
  const pc = $("#projChannel");
  if (pc) pc.onchange = async () => {
    try {
      await api("PATCH", `/api/projects/${current}/settings`, { channel_id: pc.value });
      const c = CHANNELS.find((x) => x.id === pc.value);
      alert(c ? `Channel set to ${c.name}.${c.intro || c.outro ? " Its intro/ending will be used." : ""}\nSteps generated from now on are tailored to this channel (use Revise to rewrite earlier ones).`
        : "No channel - steps generated from now on are written for a broad audience.");
    } catch (e) { alert(e.message); }
    openProject(current);
  };
  bind();
  bindBumpers();
  bindDownloads();
}

const waiting = (msg) => `<div class="empty">⏳ ${msg}</div>`;
const footer = (inner) => `<div class="footer-bar">${inner}</div>`;

