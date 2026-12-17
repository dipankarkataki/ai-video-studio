// ⚙ Settings: every configuration of the studio on one page, in accordions. Each setting says when a change takes
// effect (now / new videos / after a restart) and whether it is the default or your saved value. Saved in the
// studio database (and a file copy), so nothing resets; a video keeps the settings it was created with.

const APPLY = { live: ["ok", "applies now"], "new videos": ["", "new videos"], restart: ["wait", "after a restart"] };
let SETTINGS = null;

async function renderSettingsPage(section) {
  setTop([["⚙ Settings"]], "");
  $("#main").innerHTML = waiting("Loading settings…");
  try { SETTINGS = await api("GET", "/api/settings"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  const s = SETTINGS;
  const open = (id) => (section ? section === id : ["appearance", "video"].includes(id));
  const sec = (id, title, sub, body) => `<details class="card acc set-acc" data-acc="set-${id}" id="sec-${id}" ${open(id) ? "open" : ""}>
      <summary><span class="acc-title">${title}</span><span class="meta set-sub">${sub}</span><span class="grow"></span><span class="acc-caret">▾</span></summary>
      <div class="acc-body">${body}</div></details>`;
  const theme = localStorage.getItem("theme") || "dark";
  $("#main").innerHTML = `<div class="ph"><div><h1>Settings</h1><div class="sub">Everything the studio can be set to, in one place. Saved in the studio database - nothing resets on restart,
      and each video keeps the settings it was created with.</div></div></div>
    <div class="set-wrap">
    ${sec("appearance", "🎨 Appearance", "this computer", `<div class="themes">${[["light", "Light", "#fff", "#f3f3f5"], ["dark", "Dark", "#141416", "#1b1b1e"], ["system", "Match system", "linear-gradient(90deg,#fff 50%,#141416 50%)", "transparent"]]
      .map(([k, l, a, b]) => `<button class="theme-card ${theme === k ? "on" : ""}" data-theme-pick="${k}"><div class="sw" style="background:${a}"><i style="background:${b}"></i><i style="background:${b}"></i></div><b>${l}</b></button>`).join("")}</div>`)}
    ${s.groups.map((g) => sec(g.id, esc(g.title), esc(g.about), settingsGroup(g))).join("")}
    ${sec("channels", "📺 Channels & YouTube", "profiles, connected YouTube channels, competitors, keys", `<div id="setChannels">${waiting("Loading…")}</div>`)}
    ${sec("usage", "📊 Usage & spend", "this month, by video, step and model", `<div id="spendPage"></div>`)}
    ${sec("database", "🗄 Database", s.database.connected ? "connected" : s.database.configured ? "not reachable" : "not set up", settingsDb(s.database))}
    ${sec("system", "🩺 System check, storage & backups", "this computer", `<div id="mediaBackup"></div><div id="healthPage"></div>`)}
    ${sec("history", "🕘 Change history", `${(s.history || []).length} recent changes`, settingsHistory(s.history || []))}
    </div>`;
  $$("[data-theme-pick]").forEach((b) => (b.onclick = () => { applyTheme(b.dataset.themePick); renderSettingsPage("appearance"); }));
  $$("details.set-acc").forEach((d) => d.addEventListener("toggle", () => {
    if (d.open && d.id === "sec-channels") loadSettingsChannels();
    if (d.open && d.id === "sec-usage") renderSpendPage();
    if (d.open && d.id === "sec-system") renderHealthPage();
  }));
  bindSettingsGroups();
  if (open("channels")) loadSettingsChannels();
  if (open("usage")) renderSpendPage();
  if (open("system")) renderHealthPage();
  if (section) setTimeout(() => $(`#sec-${section}`)?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
}

function settingControl(it) {
  const id = `set_${it.key}`;
  const v = it.value;
  if (it.type === "bool") return `<label class="switch"><input type="checkbox" id="${id}" ${v ? "checked" : ""}><span></span></label>`;
  if (it.type === "select") return `<select id="${id}">${it.options.map(([k, l]) => `<option value="${esc(k)}" ${k === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  if (it.type === "number") return `<input id="${id}" type="number" min="${it.min}" max="${it.max}" step="${it.step || 1}" value="${v ?? ""}" style="width:120px">`;
  if (it.type === "pair") return `<span class="pair"><input id="${id}_a" type="number" min="0" step="0.01" value="${v?.[0] ?? ""}" style="width:90px"> /
    <input id="${id}_b" type="number" min="0" step="0.01" value="${v?.[1] ?? ""}" style="width:90px"></span>`;
  return `<input id="${id}" value="${esc(v ?? "")}" style="width:260px">`;
}

function settingValue(it) {
  const id = `set_${it.key}`;
  if (it.type === "bool") return $("#" + id).checked;
  if (it.type === "number") return $("#" + id).value === "" ? null : +$("#" + id).value;
  if (it.type === "pair") return [+$(`#${id}_a`).value, +$(`#${id}_b`).value];
  return $("#" + id).value;
}

function settingsGroup(g) {
  return `<div class="set-list">${g.items.map((it) => {
    const [cls, label] = APPLY[it.apply] || ["", it.apply];
    const changed = it.source === "saved" && JSON.stringify(it.value) !== JSON.stringify(it.default);
    return `<div class="set-row"><div class="grow"><b>${esc(it.label)}</b>
        <div class="meta">${esc(it.help || "")}</div>
        <div class="set-tags"><span class="pill ${cls}">${esc(label)}</span>
          ${changed ? `<span class="tag">saved · default ${esc(Array.isArray(it.default) ? it.default.join(" / ") : String(it.default))}</span>
            <a href="#" data-reset="${esc(it.key)}" class="meta">reset to default</a>` : `<span class="meta">default</span>`}</div></div>
      <div class="set-ctl">${settingControl(it)}</div></div>`;
  }).join("")}</div>
  <div class="row" style="margin-top:10px"><span class="grow meta" id="setMsg-${g.id}"></span><button class="primary small" data-savegroup="${g.id}">Save ${esc(g.title.replace(/^\S+\s/, "").toLowerCase())}</button></div>`;
}

function bindSettingsGroups() {
  $$("[data-savegroup]").forEach((b) => (b.onclick = async () => {
    const g = SETTINGS.groups.find((x) => x.id === b.dataset.savegroup);
    const changes = {};
    g.items.forEach((it) => {
      const v = settingValue(it);
      if (JSON.stringify(v) !== JSON.stringify(it.value)) changes[it.key] = v;
    });
    if (!Object.keys(changes).length) return toast("Nothing changed");
    const restart = g.items.filter((it) => it.key in changes && it.apply === "restart");
    b.disabled = true;
    try {
      await api("PUT", "/api/settings", { changes });
      toast(`Saved ${Object.keys(changes).length} setting(s)${restart.length ? " - restart the studio for: " + restart.map((x) => x.label).join(", ") : ""}`);
      await loadSystem?.();
      renderSettingsPage(g.id);
    } catch (e) { toast("⚠️ " + e.message); b.disabled = false; }
  }));
  $$("[data-reset]").forEach((a) => (a.onclick = async (e) => {
    e.preventDefault();
    const it = SETTINGS.groups.flatMap((g) => g.items).find((x) => x.key === a.dataset.reset);
    try { await api("PUT", "/api/settings", { changes: { [it.key]: null } }); toast(`${it.label}: back to the default`); renderSettingsPage(it.group); }
    catch (err) { toast("⚠️ " + err.message); }
  }));
}

function settingsDb(d) {
  if (!d.configured) return `<div class="meta">No database configured. Start it with <code>docker compose up -d</code> and set <code>DATABASE_URL</code> in <code>.env</code>.
    The studio works without it, but keeps no history for learning.</div>`;
  if (!d.connected) return `<div class="banner bad">The database isn't reachable. Start it with <code>docker compose up -d</code> (container <b>hindi-video-studio-db</b>). Settings are kept in a file meanwhile.</div>`;
  const t = d.tables || {};
  const label = { yt_videos: "YouTube videos", yt_video_stats: "Daily video stats", yt_retention: "Retention points", scenes: "Scenes", scene_retention: "Scene retention",
    demand_snapshots: "Demand snapshots", ai_costs: "AI cost records", attention_model: "Attention model versions", app_settings: "Saved settings", app_settings_history: "Setting changes" };
  return `<div class="row"><span class="pill ok">✓ connected</span><span class="meta">${esc(d.where)}</span></div>
    <div class="kpis">${Object.entries(label).map(([k, l]) => `<div class="kpi"><div class="n">${fmtN(t[k] ?? 0)}</div><div class="l">${l}</div></div>`).join("")}</div>
    <div class="meta" style="margin-top:10px"><b>Browse it in Drizzle Studio:</b> add a PostgreSQL connection
      <code>postgresql://studio:&lt;STUDIO_DB_PASSWORD from .env&gt;@host.docker.internal:5434/studio</code> (from the Drizzle gateway in Docker)
      or <code>127.0.0.1:5434</code> from this computer. The password stays in <code>.env</code> and is never shown here.</div>`;
}

function settingsHistory(h) {
  if (!h.length) return `<div class="meta">No changes yet.</div>`;
  const show = (v) => v == null ? "default" : Array.isArray(v) ? v.join(" / ") : String(v);
  return `<table class="tbl"><thead><tr><th>When</th><th>Setting</th><th>From</th><th>To</th></tr></thead><tbody>
    ${h.map((r) => `<tr><td class="meta">${new Date(r.at).toLocaleString()}</td><td>${esc(r.key)}</td><td>${esc(show(r.old_value))}</td><td><b>${esc(show(r.new_value))}</b></td></tr>`).join("")}</tbody></table>`;
}

async function loadSettingsChannels() {
  const box = $("#setChannels");
  if (!box) return;
  let g;
  try { g = await api("GET", "/api/grow"); } catch (e) { box.innerHTML = `<div class="meta">⚠️ ${esc(e.message)}</div>`; return; }
  const accs = g.youtube.accounts || [];
  const keys = SETTINGS.keys || {};
  const badge = (ok, yes, no) => ok ? `<span class="ok-badge">${yes}</span>` : `<span class="no-badge">${no}</span>`;
  box.innerHTML = `
    <h4 style="margin-top:0">Channel profiles</h4>
    ${CHANNELS.length ? CHANNELS.map((c) => `<div class="set-row"><div class="grow"><b>${esc(c.name)}</b>
        <div class="meta">${esc(genreInfo(c.genre).label)} · ${c.duration_min || "-"} min · intro ${c.intro ? "✓" : "-"} · ending ${c.outro ? "✓" : "-"}</div></div>
        <div class="set-ctl"><select data-chyt="${esc(c.id)}"><option value="">${accs.length === 1 ? `Automatic (${esc(accs[0].title)})` : "YouTube channel…"}</option>
          ${accs.map((a) => `<option value="${esc(a.id)}" ${a.id === c.youtube_channel_id ? "selected" : ""}>📺 ${esc(a.title)}</option>`).join("")}</select>
          <a href="#channels"><button class="small ghost">Edit profile</button></a></div></div>`).join("") : `<div class="meta">No channel profiles yet - <a href="#channels">add one</a>.</div>`}
    <h4>Connected YouTube channels</h4>
    ${accs.map((a) => `<div class="set-row"><div class="grow"><b>📺 ${esc(a.title)}</b><div class="meta">${a.needs_reconnect ? "⚠️ sign-in expired - reconnect" : a.can_upload ? "analytics + uploads" : "analytics only - reconnect to allow uploads"}</div></div>
        <div class="set-ctl">${a.can_upload && !a.needs_reconnect ? "" : `<a href="${ytReconnect(a)}"><button class="small">Reconnect</button></a>`}
          <button class="small ghost" data-setdisc="${esc(a.id)}">Disconnect</button></div></div>`).join("") || `<div class="meta">None connected.</div>`}
    <div class="row" style="margin-top:8px">${accs.length ? `<button class="small" id="ytAddOpen">＋ Add a channel</button>` : `<a href="#grow"><button class="small">Set up the YouTube connection →</button></a>`}</div>
    ${accs.length ? ytAddBox(accs) : ""}
    <h4>Competitors watched ${g.studio_channel ? `<span class="meta">(for ${esc((CHANNELS.find((c) => c.id === g.studio_channel) || {}).name || "")})</span>` : ""}</h4>
    <div class="row"><input id="setComp" class="grow" placeholder="@handle, @handle2 … (up to 10)" value="${esc((g.competitors || []).join(", "))}"><button class="small" id="setCompSave">Save</button></div>
    <h4>Keys</h4><div class="meta">Keys live only in <code>.env</code> and are never shown or sent anywhere but their own service.</div>
    <div class="set-row"><div class="grow"><b>Google Gemini</b></div>${badge(keys.gemini, "Connected", "Missing")}</div>
    <div class="set-row"><div class="grow"><b>Freesound</b> <span class="meta">optional sound effects library</span></div>${badge(keys.freesound, "Connected", "Not set")}</div>`;
  $$("[data-chyt]").forEach((sel) => (sel.onchange = async () => {
    try { await api("POST", `/api/channels/${sel.dataset.chyt}/youtube`, { youtube_channel_id: sel.value || null }); toast("Saved"); await loadChannels(); }
    catch (e) { toast("⚠️ " + e.message); }
  }));
  $$("[data-setdisc]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Disconnect this YouTube channel? Its data already pulled stays.")) return;
    await api("POST", "/api/youtube/disconnect", { channel_id: b.dataset.setdisc }); loadSettingsChannels();
  }));
  ytAddBind();
  $("#setCompSave").onclick = async () => {
    try { const r = await api("POST", "/api/grow/competitors", { handles: $("#setComp").value.split(/[,\s]+/).filter(Boolean) }); toast(`Watching ${r.handles.length} channel(s)`); }
    catch (e) { toast("⚠️ " + e.message); }
  };
}

// Videos, pictures and audio are not in the daily zip: copy them to another drive from here.
async function renderMediaBackup() {
  const box = $("#mediaBackup");
  if (!box) return;
  let d;
  try { d = await api("GET", "/api/media-backup"); } catch (e) { return; }
  const last = d.last?.at ? `Last copied ${new Date(d.last.at * 1000).toLocaleString()} to <code>${esc(d.last.folder)}</code>${d.last.failed ? ` · ${d.last.failed} file(s) failed` : ""}.` : "Your videos, pictures and audio have no backup yet.";
  box.innerHTML = `<div class="card"><b>Back up videos, pictures and audio</b><div class="meta">${last} The daily zip keeps only text and records.</div>
    <div class="row" style="margin-top:8px"><input id="mbFolder" class="grow" placeholder="Folder on an external drive, e.g. /Volumes/MyDrive/studio" value="${esc(d.last?.folder || (d.volumes[0] ? `${d.volumes[0]}` : ""))}"><button class="primary" id="mbGo">Copy new files</button></div>
    <div class="meta" style="margin-top:6px">${d.volumes.length ? `Plugged in: ${d.volumes.map(esc).join(", ")}` : "No external drive is plugged in."} Only new and changed files are copied; nothing is deleted there. Your keys and sign-ins are not copied.</div></div>`;
  $("#mbGo").onclick = () => act(() => api("POST", "/api/media-backup", { folder: $("#mbFolder").value.trim() }), "Copying - see Runs & queue");
}
