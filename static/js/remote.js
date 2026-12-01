// 🔐 Remote devices: pair this browser with the studio once; after that sw.js signs every request.
// On the studio's own computer this file does nothing. The private key is created here, is NON-EXTRACTABLE and never leaves
// this browser; the studio keeps only the public half. Changes need your write passphrase (15 minutes); deleting needs it again.

(() => {
  if (["127.0.0.1", "localhost", "[::1]"].includes(location.hostname)) return;
  const DB = "studio-remote", STORE = "kv";
  const idb = () => new Promise((res, rej) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  const kv = async (mode, key, value) => {
    const db = await idb();
    return new Promise((res, rej) => {
      const store = db.transaction(STORE, mode === "get" ? "readonly" : "readwrite").objectStore(STORE);
      const q = mode === "get" ? store.get(key) : mode === "put" ? store.put(value, key) : store.delete(key);
      q.onsuccess = () => res(q.result);
      q.onerror = () => rej(q.error);
    });
  };
  const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf)));
  const wall = (html) => {
    let el = document.getElementById("remoteWall");
    if (!el) { el = document.createElement("div"); el.id = "remoteWall"; el.style.cssText = "position:fixed;inset:0;z-index:9999;background:var(--bg,#fff);display:flex;align-items:center;justify-content:center;padding:20px;overflow:auto"; document.body.appendChild(el); }
    el.innerHTML = `<div class="card" style="max-width:440px;width:100%">${html}</div>`;
    return el;
  };
  const closeWall = () => document.getElementById("remoteWall")?.remove();
  const text = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  async function pair() {
    return new Promise((resolve) => {
      const el = wall(`<h2>🔐 Pair this device</h2><p class="meta">On the studio's computer open Settings → Remote access → <b>Pair a device</b>. It shows a code for 2 minutes.</p>
        <input id="rpCode" placeholder="Pairing code" autocomplete="off" style="width:100%;margin:6px 0"><input id="rpName" placeholder="Name this device (e.g. My phone)" style="width:100%;margin:6px 0">
        <div id="rpMsg" class="meta"></div><button class="primary" id="rpGo">Pair</button>`);
      el.querySelector("#rpGo").onclick = async () => {
        const msg = el.querySelector("#rpMsg");
        try {
          msg.textContent = "Making this device's key…";
          const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, ["sign", "verify"]);
          const spki = b64(await crypto.subtle.exportKey("spki", pair.publicKey));
          const res = await fetch("/api/remote/enroll", { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ code: el.querySelector("#rpCode").value, name: el.querySelector("#rpName").value, public_key: spki }) });
          const j = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(j.detail || res.statusText);
          await kv("put", "device", { id: j.id, name: j.name, key: pair.privateKey });
          location.reload();
          resolve();
        } catch (e) { msg.textContent = "⚠️ " + e.message; }
      };
    });
  }

  async function prompt_(title, ask) {
    return new Promise((resolve) => {
      const el = wall(`<h2>${text(title)}</h2><p class="meta">${text(ask)}</p><input id="rpPw" type="password" autocomplete="current-password" style="width:100%;margin:6px 0">
        <div id="rpMsg" class="meta"></div><button class="primary" id="rpGo">Unlock</button> <button id="rpNo">Cancel</button>`);
      const done = (v) => { closeWall(); resolve(v); };
      el.querySelector("#rpNo").onclick = () => done(null);
      el.querySelector("#rpGo").onclick = () => done(el.querySelector("#rpPw").value);
    });
  }

  let unlocking = null;
  async function unlock(reason) {
    if (!unlocking) unlocking = (async () => {
      for (let tries = 0; tries < 3; tries++) {
        const pw = await prompt_("🔓 Unlock changes", reason || "Enter your write passphrase to make changes from this device.");
        if (pw === null) return false;
        const res = await rawFetch("/api/remote/unlock", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ passphrase: pw }) });
        if (res.ok) { badge(); return true; }
        const j = await res.json().catch(() => ({}));
        alert(j.detail || "Could not unlock");
      }
      return false;
    })().finally(() => { unlocking = null; });
    return unlocking;
  }

  const rawFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {                       // a locked change asks for the passphrase, then goes again
    const res = await rawFetch(input, init);
    if (res.status === 423 && typeof input === "string" && input.startsWith("/api/")) {
      const j = await res.clone().json().catch(() => ({}));
      if (await unlock(j.code === "locked_recent" ? "Deleting needs your passphrase again." : "")) return rawFetch(input, init);
    }
    return res;
  };

  async function badge() {
    try {
      const me = await (await rawFetch("/api/remote/me")).json();
      let el = document.getElementById("remoteBadge");
      if (!el) { el = document.createElement("div"); el.id = "remoteBadge"; el.style.cssText = "position:fixed;right:10px;bottom:10px;z-index:900;font-size:12px;background:var(--card,#fff);border:1px solid var(--line,#ddd);border-radius:14px;padding:4px 10px;cursor:pointer"; document.body.appendChild(el); }
      const open = me.unlocked_until && me.unlocked_until * 1000 > Date.now();
      el.textContent = (open ? "🔓 changes on" : "🔒 read-only") + ` · ${me.device || "device"} · $${me.spent_today_usd}/$${me.spend_cap_usd} today`;
      el.title = open ? "Click to lock" : "Click to unlock changes";
      el.onclick = async () => { if (open) { await rawFetch("/api/remote/lock", { method: "POST" }); badge(); } else unlock(); };
    } catch (e) { /* the badge is a convenience */ }
  }

  window.remoteReady = (async () => {
    if (!window.isSecureContext || !window.crypto?.subtle || !("serviceWorker" in navigator)) {
      wall(`<h2>🔐 Open the secure address</h2><p>This page needs <b>https://</b> with your studio's certificate installed on this device (see docs/REMOTE_SETUP.md). Browsers only allow the device key on a secure address.</p>`);
      return new Promise(() => {});
    }
    await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    await navigator.serviceWorker.ready;
    const dev = await kv("get", "device");
    if (!dev) { await pair(); return new Promise(() => {}); }
    if (!navigator.serviceWorker.controller) {                  // the first visit: reload so the signing helper is in charge
      if (!sessionStorage.getItem("swReload")) { sessionStorage.setItem("swReload", "1"); location.reload(); return new Promise(() => {}); }
    }
    const me = await rawFetch("/api/remote/me");
    if (me.status === 401) { await kv("delete", "device"); await pair(); return new Promise(() => {}); }    // revoked: pair again
    badge();
    setInterval(badge, 60000);
  })();
})();
