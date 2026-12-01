// 🌐 Remote access (this computer only): switch it on, pair your devices, set the write passphrase, pause it, read the audit log.
// Nothing here is available from a remote device: the studio refuses these calls unless they come from this computer.

async function renderRemotePage() {
  setTop([["🌐 Remote access"]]);
  const local = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
  if (!local) { $("#main").innerHTML = `<div class="card">Remote access is managed on the studio's own computer.</div>`; return; }
  $("#main").innerHTML = waiting("Loading…");
  let s;
  try { s = await api("GET", "/api/remote/status"); } catch (e) { $("#main").innerHTML = `<div class="empty">⚠️ ${esc(e.message)}</div>`; return; }
  const when = (t) => (t ? new Date(t * 1000).toLocaleString() : "never");
  const live = s.devices.filter((d) => !d.revoked);
  $("#main").innerHTML = `<div class="ph"><div><h1>Remote access</h1><div class="sub">Use the studio from your own phone or computer, anywhere. It listens only on your private WireGuard address,
      every request is signed by a paired device, and changes need your passphrase. Nothing is exposed to the internet. Setup steps: <code>docs/REMOTE_SETUP.md</code>.</div></div></div>
    <div class="card"><div class="row"><b class="grow">${s.listening ? (s.paused ? "⏸ Paused" : "🟢 On") : s.enabled ? "🟡 Enabled - restart the studio to start it" : "⚪ Off"}</b>
        ${s.enabled ? `<button class="small ${s.paused ? "primary" : "danger"}" id="rmPause">${s.paused ? "▶ Resume" : "⏸ Pause now (kill switch)"}</button>` : ""}</div>
      <div class="meta">Address ${esc(s.host || "not set")}:${s.port} · TLS certificate ${s.tls ? "ready" : "missing"} · write passphrase ${s.has_passphrase ? "set" : "NOT set (remote devices are read-only)"}</div></div>
    <h2>Settings</h2><div class="card"><div class="row">
      <label class="grow">WireGuard address of this computer<input id="rmHost" value="${esc(s.host)}" placeholder="10.77.0.1" style="width:100%"></label>
      <label>Port<input id="rmPort" type="number" value="${s.port}" style="width:90px"></label>
      <label>Daily AI spend limit for remote ($)<input id="rmCap" type="number" step="0.5" value="${s.daily_spend_usd}" style="width:90px"></label>
      <label>Write session (minutes)<input id="rmMin" type="number" value="${s.write_minutes}" style="width:90px"></label></div>
      <div class="row" style="margin-top:8px"><label class="check"><input type="checkbox" id="rmOn" ${s.enabled ? "checked" : ""}> Allow remote access</label><span class="grow"></span>
        <button class="primary" id="rmSave">Save (restart the studio to apply)</button></div></div>
    <h2>Write passphrase</h2><div class="card"><div class="meta">Needed from a remote device to change anything. Reading never needs it. At least 10 characters; it is stored only as a salted hash.</div>
      <div class="row" style="margin-top:6px"><input id="rmPw" type="password" class="grow" placeholder="New passphrase" autocomplete="new-password"><button id="rmPwSave">Set</button></div></div>
    <h2>Devices</h2><div class="card flush">
      ${live.length ? live.map((d) => `<div class="trow"><div class="grow"><b>${esc(d.name)}</b><div class="meta">paired ${when(d.created)} · last seen ${when(d.last_seen)}<br>${esc(d.ua || "")}</div></div>
        <button class="small danger" data-revoke="${esc(d.id)}">Revoke</button></div>`).join("") : `<div class="trow meta">No device is paired.</div>`}
      <div class="trow"><div class="grow meta">Open the studio's address on the device, then enter the code shown here.</div><button class="small primary" id="rmPair">＋ Pair a device</button></div>
      <div id="rmCode" class="trow" hidden></div></div>
    <h2>Audit log <span class="meta">every change made remotely</span></h2><div class="card flush" id="rmAudit"><div class="trow meta">Loading…</div></div>`;
  const toast_ = (m) => toast(m);
  $("#rmSave").onclick = async () => {
    try {
      await api("POST", "/api/remote/config", { enabled: $("#rmOn").checked, host: $("#rmHost").value.trim(), port: +$("#rmPort").value,
        daily_spend_usd: +$("#rmCap").value, write_minutes: +$("#rmMin").value });
      toast_("Saved. Restart the studio to apply."); renderRemotePage();
    } catch (e) { toast_("⚠️ " + e.message); }
  };
  $("#rmPwSave").onclick = async () => { try { await api("POST", "/api/remote/passphrase", { passphrase: $("#rmPw").value }); $("#rmPw").value = ""; toast_("Passphrase set"); renderRemotePage(); } catch (e) { toast_("⚠️ " + e.message); } };
  $("#rmPause")?.addEventListener("click", async () => { await api("POST", `/api/remote/${s.paused ? "resume" : "pause"}`); renderRemotePage(); });
  $$("[data-revoke]").forEach((b) => (b.onclick = async () => { if (confirm("Revoke this device? It is cut off at once.")) { await api("POST", `/api/remote/devices/${b.dataset.revoke}/revoke`); renderRemotePage(); } }));
  $("#rmPair").onclick = async () => {
    const r = await api("POST", "/api/remote/pairing");
    const box = $("#rmCode"); box.hidden = false;
    let left = r.expires_in;
    const tick = () => { box.innerHTML = `<div class="grow"><span style="font-size:28px;letter-spacing:4px"><b>${esc(r.code)}</b></span><div class="meta">Type it on the new device. Works once, ${left}s left.</div></div>`; if (left-- > 0 && document.body.contains(box)) setTimeout(tick, 1000); else box.hidden = true; };
    tick();
  };
  api("GET", "/api/remote/audit?n=60").then((a) => {
    $("#rmAudit").innerHTML = a.items.length ? a.items.map((x) => `<div class="trow"><span class="meta" style="width:150px">${when(x.at)}</span><span class="pill ${x.status >= 400 ? "bad" : "ok"}">${x.status}</span>
      <span class="grow"><b>${esc(x.method)}</b> ${esc(x.path)} <span class="meta">${esc(x.class)}${x.note ? " · " + esc(x.note) : ""} · ${esc(x.ip)}</span></span></div>`).join("") : `<div class="trow meta">Nothing yet.</div>`;
  });
}
