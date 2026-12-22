// The signing helper of a paired remote device. It does nothing on the studio's own computer.
//
// On a remote device every request the page makes (pages' data, pictures, videos) goes through here and is signed with the
// device's private key, which lives in this browser's storage as a NON-EXTRACTABLE key: not even this script can read it
// out, only use it. The studio refuses anything unsigned. The signature covers the method, the path and query, a hash of the
// body, the time and a one-time number, so it cannot be reused or changed.
//
// This file must stay byte-for-byte compatible with app/core/remote.py (canonical()).

const DB = "studio-remote", STORE = "kv";
const MAX_SIGNED_BODY = 5000000;
const LOCAL = ["127.0.0.1", "localhost", "[::1]"];
const PUBLIC = [/^\/$/, /^\/sw\.js$/, /^\/static\//, /^\/fonts\//, /^\/assets\/branding\//, /^\/api\/remote\/(ping|enroll)$/];
let offset = null;      // the studio's clock minus this device's clock, in seconds

function idb() {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}

async function readDevice() {
  const db = await idb();
  try {
    return await new Promise((res, rej) => {
      const q = db.transaction(STORE).objectStore(STORE).get("device");
      q.onsuccess = () => res(q.result || null);
      q.onerror = () => rej(q.error);
    });
  } finally { db.close(); }
}

// The device, kept in memory instead of opening the database for every request. "No device" is never kept (pairing then
// works at once), the page says when it pairs or forgets the device, a refusal from the studio drops it, and it is
// read again at least every DEVICE_TTL ms.
const DEVICE_TTL = 60000;
let cached = null, cachedAt = 0;
async function device() {
  if (cached && Date.now() - cachedAt < DEVICE_TTL) return cached;
  const dev = await readDevice();
  cached = dev && dev.key ? dev : null;
  cachedAt = Date.now();
  return dev;
}
function forgetDevice() { cached = null; cachedAt = 0; }
self.addEventListener("message", (e) => { if (e.data === "device-changed") forgetDevice(); });

const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

async function clockOffset() {
  if (offset !== null) return offset;
  try {
    const t0 = Date.now();
    const j = await (await fetch("/api/remote/ping", { cache: "no-store" })).json();
    offset = j.now - (t0 + Date.now()) / 2000;
  } catch (e) { offset = 0; }
  return offset;
}

async function signed(request) {
  const dev = await device();
  if (!dev || !dev.key) return null;
  const url = new URL(request.url);
  const method = request.method.toUpperCase();
  let body = null, size = 0;
  if (method !== "GET" && method !== "HEAD") { body = await request.clone().arrayBuffer(); size = body.byteLength; }
  const bodyHash = size > MAX_SIGNED_BODY ? "UNSIGNED" : hex(await crypto.subtle.digest("SHA-256", body || new ArrayBuffer(0)));
  const ts = String(Math.floor(Date.now() / 1000 + (await clockOffset())));
  const nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
  const msg = new TextEncoder().encode(["studio-v1", method, url.pathname + url.search, bodyHash, ts, nonce, dev.id].join("\n"));
  const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, dev.key, msg);
  const headers = new Headers(request.headers);
  headers.set("X-Device", dev.id); headers.set("X-Ts", ts); headers.set("X-Nonce", nonce); headers.set("X-Sig", b64u(sig));
  return new Request(request.url, { method, headers, body: size ? body : undefined, mode: "same-origin", credentials: "omit", cache: "no-store", redirect: "follow" });
}

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== location.origin || LOCAL.includes(location.hostname)) return;     // other sites, and the studio's own computer: untouched
  if (PUBLIC.some((r) => r.test(url.pathname))) return;                                // the page's own files and pairing carry no secrets
  e.respondWith((async () => {
    try {
      const res = await fetch((await signed(e.request)) || e.request);
      if (res.status === 401) forgetDevice();            // revoked or re-paired: the next request reads the device again
      return res;
    } catch (err) {
      return new Response(JSON.stringify({ detail: "Could not send the request: " + (err && err.message) }),
        { status: 502, headers: { "Content-Type": "application/json" } });
    }
  })());
});
