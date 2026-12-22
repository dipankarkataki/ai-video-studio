// App shell: router, sidebar (counts, usage, recent chats), top bar, theme and ⌘K search.

let OVERVIEW = { projects: [], attention: [], runs: {}, chats: [], usage: {} };
let ROUTE = [];

// ------------------------------------------------------------------ top bar

function setTop(crumbs, actions = "") {
  $("#crumbs").innerHTML = Array.isArray(crumbs)
    ? crumbs.map((c, i) => (i < crumbs.length - 1 ? `<a href="${c[1]}">${c[0]}</a><span class="sep">/</span>` : `<span class="cur">${c[0]}</span>`)).join("")
    : crumbs;
  $("#topActions").innerHTML = actions;
}

// ------------------------------------------------------------------ overview (sidebar counts, usage, chats)

// ---------------------------------------------------------------- the channel switcher
// One channel profile at a time (or all): Projects, counts, New video and Grow all follow it.
let ACTIVE_CH = null;

async function loadActiveChannel() {
  try { ACTIVE_CH = (await api("GET", "/api/active-channel")).channel_id || null; } catch { ACTIVE_CH = null; }
  PFILTER.ch = ACTIVE_CH || "";
  renderChannelSwitch();
}

function renderChannelSwitch() {
  const box = $("#chSwitch");
  if (!box) return;
  const c = CHANNELS.find((x) => x.id === ACTIVE_CH);
  box.innerHTML = `<label class="ch-switch-in">${c?.logo ? `<img src="${esc(c.logo.url)}" alt="">` : `<span class="av2">${c ? esc(c.name.slice(0, 2).toUpperCase()) : "★"}</span>`}
    <select id="chSwitchSel" aria-label="Channel">
      <option value="">All channels</option>${CHANNELS.map((x) => `<option value="${esc(x.id)}" ${x.id === ACTIVE_CH ? "selected" : ""}>${esc(x.name)}</option>`).join("")}
    </select><span class="ch-caret">▾</span></label>`;
  $("#chSwitchSel").onchange = (e) => switchChannel(e.target.value || null);
}

async function switchChannel(id) {
  try { await api("POST", "/api/active-channel", { channel_id: id }); } catch (e) { return toast("⚠️ " + e.message); }
  ACTIVE_CH = id;
  PFILTER.ch = id || "";
  if (id) localStorage.setItem("lastChannel", id);
  renderChannelSwitch();
  toast(id ? `Now showing ${CHANNELS.find((c) => c.id === id)?.name}` : "Now showing all channels");
  await loadOverview();
  if (ROUTE[0] === "p") location.hash = "#projects"; else route();
}

// The channels any picker may offer: while a profile is selected in the switcher, only that channel (plus `keep`, a channel the
// thing being edited already has), so the whole studio follows the switcher. "All channels" offers every channel.
const channelChoices = (keep) => (ACTIVE_CH ? CHANNELS.filter((c) => c.id === ACTIVE_CH || c.id === keep) : CHANNELS);

const inActive = (p) => !ACTIVE_CH || p.channel_id === ACTIVE_CH;

// ---------------------------------------------------------------- small screens: the sidebar slides in
function setNav(open) {
  document.body.classList.toggle("nav-open", open);
  $("#navToggle")?.setAttribute("aria-expanded", open ? "true" : "false");
  const sh = $("#navShade");
  if (sh) sh.hidden = !open;
}
(function bindNavToggle() {
  const t = $("#navToggle");
  if (t) t.onclick = () => setNav(!document.body.classList.contains("nav-open"));
  const sh = $("#navShade");
  if (sh) sh.onclick = () => setNav(false);
  window.addEventListener("hashchange", () => setNav(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setNav(false); });
})();

async function loadOverview() {
  try { OVERVIEW = await api("GET", "/api/overview"); } catch (e) { return OVERVIEW; }
  PROJECTS = OVERVIEW.projects;
  const top = OVERVIEW.projects.filter((p) => !p.part_of && inActive(p)).length;
  api("GET", "/api/publish").then((p) => { const c = $("#cPublish"); if (c) c.textContent = p.ready.length || ""; }).catch(() => {});
  $("#cProjects").textContent = top || "";
  api("GET", "/api/doctor").then(doctorBadge).catch(() => {});
  const running = OVERVIEW.runs.running || 0;
  const cr = $("#cRuns");
  cr.textContent = running || (OVERVIEW.runs.waiting ? OVERVIEW.runs.waiting : "");
  cr.className = "count" + (running ? " live" : "");
  const cs = $("#cStudio");
  if (cs) {
    const making = OVERVIEW.projects.filter((p) => p.job?.state === "running" || (p.queue || []).length).length;
    cs.textContent = making || "";
    cs.className = "count" + (making ? " live" : "");
  }
  const u = OVERVIEW.usage || {};
  $("#usageText").textContent = `${money(u.usd || 0)}${u.budget ? ` of ${money(u.budget)}` : ""} · Gemini ${SYS?.gemini_key ? "connected" : "not connected"}`;
  $("#usageBar").style.width = `${u.budget ? Math.min(100, (100 * u.usd) / u.budget) : Math.min(100, (u.usd || 0) * 2)}%`;
  return OVERVIEW;
}

const projectTitle = (p) => p.title_hi || p.topic || p.slug;
const card = (slug) => (OVERVIEW.projects || []).find((p) => p.slug === slug);

// ------------------------------------------------------------------ theme

function applyTheme(t) {
  localStorage.setItem("theme", t);
  const eff = t === "system" ? (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark") : t;
  document.documentElement.dataset.theme = eff;
  $$("[data-theme-set]").forEach((b) => b.classList.toggle("on", b.dataset.themeSet === eff));
}

// ------------------------------------------------------------------ router

function route() {
  const legacy = new URLSearchParams(location.search).get("p");
  if (legacy) { history.replaceState(null, "", "/#p/" + legacy); }
  let h = decodeURIComponent(location.hash.replace(/^#\/?/, ""));
  const alias = { dashboard: "chat", studio: legacy ? `p/${legacy}` : "projects", spend: "settings/usage", trash: "library/trash",
    health: "settings/system", files: "library/chats", tools: "agents" };
  const head = h.split("/")[0];
  if (alias[head]) h = alias[head] + (head === "studio" ? "" : h.slice(head.length));
  if (!h) h = "chat";
  ROUTE = h.split("/");
  const [r, a, b] = ROUTE;
  const nav = r === "p" ? "projects" : r === "story" ? "grow" : r;
  $$("#nav [data-nav]").forEach((x) => x.classList.toggle("on", x.dataset.nav === nav));
  document.body.classList.toggle("in-project", r === "p");
  if (r !== "p") { current = null; clearTimeout(pollTimer); }
  window.scrollTo(0, 0);
  const view = { chat: "dashboard", channels: "channels", agents: "agents" }[r] || "studio";
  document.body.dataset.view = view;
  if (window.bhimButtonUpdate) { bhimButtonUpdate(); if (document.body.classList.contains("dock-open")) dockLoad(); }
  if (r === "chat") return showChat(a);
  if (r === "projects") return renderProjectsPage();
  if (r === "new") return (OVERVIEW.projects.length ? Promise.resolve() : loadOverview()).then(() => renderNewVideo(a, b));
  if (r === "p" && a) return loadProject(a, b || "overview");
  if (r === "videostudio") return renderVideoStudioPage();
  if (r === "storybooks") return renderStoryLibraryPage();
  if (r === "runs") return renderRunsPage();
  if (r === "grow") return renderGrowPage();
  if (r === "publish") return renderPublishPage();
  if (r === "earnings") return renderEarningsPage();
  if (r === "story" && a) return renderStoryPage(a);
  if (r === "reference") return renderReferencePage(a);
  if (r === "library") return renderLibraryPage(a || "all");
  if (r === "knowledge") return renderKnowledgePage();
  if (r === "settings") return renderSettingsPage(a);
  if (r === "channels") { setTop([["Channels"]], `<button class="primary" id="addChannel">＋ Add channel</button>`); return renderChannelsPage(); }
  if (r === "agents") return renderAgentsAndTools();
  if (r === "doctor") return renderDoctorPage();
  if (r === "guidelines") return renderGuidelinesPage(a);
  if (r === "remote") return renderRemotePage();
  if (r === "tracking") return renderTrackingPage(a);
  location.hash = "#projects";
}

function showChat(sid) {
  setTop([["Chat with BHIM"]], `<button class="small" id="topNewChat">＋ New chat</button>`);
  $("#topNewChat").onclick = () => { newChat(); location.hash = "#chat"; };
  if (sid && sid !== SID) openChat(sid);
  else if (SID) openChat(SID, true);
  else { newChat(); renderRunPanel(); }
  loadChats();
}

// ------------------------------------------------------------------ the Run panel next to a BHIM chat

// On a narrow screen the Run panel is a bar above the chat that opens on tap; the choice survives the live refresh.
let RP_OPEN = false;
const RP_NARROW = window.matchMedia("(max-width: 1100px)");
RP_NARROW.addEventListener("change", () => renderRunPanel());

function renderRunPanel() {
  const el = $("#runPanel");
  if (!el) return;
  if (!S || !S.tasks?.length) { el.innerHTML = ""; return; }
  const lastTurn = Math.max(...S.tasks.map((t) => t.turn || 0));
  const tasks = S.tasks.filter((t) => t.turn === lastTurn && !t.parent);
  const done = tasks.filter((t) => ["Completed", "Failed", "Cancelled"].includes(t.status)).length;
  const icon = (st) => st === "Completed" ? `<span style="color:var(--ok)">✓</span>` : st === "Failed" ? `<span style="color:var(--bad)">✕</span>`
    : st === "In Progress" ? `<span class="dot run" style="margin-top:7px"></span>` : st === "Awaiting User" ? `<span style="color:var(--warn)">◉</span>` : `<span style="color:var(--faint)">○</span>`;
  const agentState = (a) => {
    const mine = S.tasks.filter((t) => t.agent === a && t.turn === lastTurn);
    if (mine.some((t) => t.status === "In Progress")) return ["running", "var(--violet)"];
    if (mine.some((t) => t.status === "Awaiting User")) return ["waiting on you", "var(--warn)"];
    if (mine.some((t) => t.status === "Completed")) return ["done", "var(--ok)"];
    return ["idle", "var(--faint)"];
  };
  const files = (S.files || []).filter((f) => f.by !== "user").slice(-8).reverse();
  el.innerHTML = `<details class="rp" ${!RP_NARROW.matches || RP_OPEN ? "open" : ""}><summary>
    <div class="rp-h"><b>Run</b><span class="meta">${done} of ${tasks.length} steps</span><span class="grow"></span><span class="pill ${working() ? "run" : ""}">${working() ? esc(S.turn.state) : "idle"}</span></div>
    <div class="progress"><span style="width:${tasks.length ? (100 * done) / tasks.length : 0}%"></span></div></summary>
    <ul class="rp-steps">${tasks.map((t) => `<li>${icon(t.status)}<span>${esc(t.objective)}<br><span class="meta">${esc((AGENT_META[t.agent] || ["", t.agent])[1])} · ${esc(t.status)}</span></span></li>`).join("")}</ul>
    <div class="meta" style="margin-bottom:6px">Agents</div>
    <div class="rp-agents">${["bhim", "creator", "content_writer", "media", "tools_manager"].map((a) => {
      const [s, c] = a === "bhim" ? [working() ? S.turn.state : "ready", working() ? "var(--violet)" : "var(--faint)"] : agentState(a);
      return `<div><span class="dot" style="background:${c}"></span>${esc((AGENT_META[a] || ["", a])[1])}<span class="s">${esc(s)}</span></div>`;
    }).join("")}</div>
    ${files.length ? `<div class="meta" style="margin:22px 0 6px">Files made</div><div class="rp-files">${files.map((f) => `<a href="${bfile(f.path)}" target="_blank">
      <span class="ftype">${esc((f.name.split(".").pop() || "").toUpperCase())}</span><span class="grow" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(f.name)}</span></a>`).join("")}</div>
      <a href="/api/bhim/sessions/${SID}/download.zip"><button class="small" style="margin-top:10px">⬇ Download all</button></a>` : ""}</details>`;
  const box = el.firstElementChild;
  box.querySelector("summary").onclick = (e) => { if (!RP_NARROW.matches) e.preventDefault(); else RP_OPEN = !box.open; };
}

// ------------------------------------------------------------------ ⌘K search

function openPalette() {
  const pal = $("#palette");
  pal.hidden = false;
  const input = $("#palInput");
  input.value = "";
  const pages = [["💬 Chat with BHIM", "#chat"], ["⊕ New video", "#new"], ["🎞 Video Studio - videos being made", "#videostudio"], ["📖 Story Library - cook new stories from your books", "#storybooks"],["🎬 Study a video", "#reference"], ["📈 Grow - analytics, ideas, playbook", "#grow"], ["🚀 Publish - ready to upload", "#publish"], ["💰 Earnings - revenue and monetization", "#earnings"], ["▦ Projects", "#projects"], ["≣ Runs & queue", "#runs"],
    ["📺 Channels", "#channels"], ["🗂 Library", "#library"], ["📚 Knowledge - your own research library", "#knowledge"], ["🗑 Trash", "#library/trash"], ["🤖 Agents & tools", "#agents"], ["📡 Tracking - agents, failures, chat history", "#tracking"], ["📜 Guidelines - every instruction the AI follows", "#guidelines"], ["🌐 Remote access - pair devices", "#remote"], ["🩺 Studio Doctor", "#doctor"],
    ["⚙ Settings", "#settings"], ["💰 Usage & spend", "#settings/usage"], ["🩺 System check", "#settings/system"]];
  let sel = 0;
  const items = () => {
    const q = input.value.trim().toLowerCase();
    const all = [
      ...pages.map(([t, h]) => ({ t, h, k: "page" })),
      ...(OVERVIEW.projects || []).map((p) => ({ t: (p.kind === "series" ? "🧩 " : p.part_of ? "↳ " : "🎬 ") + projectTitle(p), h: `#p/${p.slug}`, k: p.part_of ? `part ${p.part_of.k}` : p.genre_label || "video" })),
      ...(OVERVIEW.chats || []).map((c) => ({ t: "💬 " + c.title, h: `#chat/${c.id}`, k: "chat" })),
    ];
    return q ? all.filter((x) => x.t.toLowerCase().includes(q)) : all.slice(0, 14);
  };
  const draw = () => {
    const list = items();
    sel = Math.min(sel, Math.max(0, list.length - 1));
    $("#palList").innerHTML = list.slice(0, 30).map((x, i) => `<a href="${esc(x.h)}" class="${i === sel ? "sel" : ""}">${esc(x.t)}<span class="k">${esc(x.k)}</span></a>`).join("")
      || `<div class="meta" style="padding:14px">Nothing found</div>`;
    $$("#palList a").forEach((a) => (a.onclick = () => (pal.hidden = true)));
  };
  input.oninput = () => { sel = 0; draw(); };
  input.onkeydown = (e) => {
    const n = $$("#palList a").length;
    if (e.key === "ArrowDown") { sel = (sel + 1) % n; draw(); e.preventDefault(); }
    if (e.key === "ArrowUp") { sel = (sel - 1 + n) % n; draw(); e.preventDefault(); }
    if (e.key === "Enter") { const a = $$("#palList a")[sel]; if (a) { location.hash = a.getAttribute("href"); pal.hidden = true; } }
    if (e.key === "Escape") pal.hidden = true;
  };
  pal.onclick = (e) => { if (e.target === pal) pal.hidden = true; };
  draw();
  input.focus();
}

// ------------------------------------------------------------------ start

async function checkVersion() {
  try {
    const v = await api("GET", "/api/version");
    let b = $("#updateBanner");
    if (v.restart_needed && !b) {
      document.body.insertAdjacentHTML("afterbegin", `<div id="updateBanner">⟳ The studio was updated. Restart it to finish:
        press <b>Ctrl+C</b> in the terminal, then run <b>./run.sh</b>. Until then some new buttons won't work.</div>`);
    } else if (!v.restart_needed && b) b.remove();
  } catch { /* an old server has no /api/version - the 404 is itself the sign */
    if (!$("#updateBanner")) document.body.insertAdjacentHTML("afterbegin", `<div id="updateBanner">⟳ The studio was updated. Restart it to finish:
      press <b>Ctrl+C</b> in the terminal, then run <b>./run.sh</b>.</div>`);
  }
}

function startShell() {
  checkVersion();
  everyVisible(checkVersion, 60000);
  window.addEventListener("hashchange", route);
  $("#searchBtn").onclick = openPalette;
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); }
  });
  $$("[data-theme-set]").forEach((b) => (b.onclick = () => applyTheme(b.dataset.themeSet)));
  applyTheme(localStorage.getItem("theme") || "dark");
  loadOverview();
  loadChats();
  everyVisible(loadOverview, 15000);
  everyVisible(() => { if (document.body.dataset.view !== "dashboard") loadChats(); }, 30000);
}
