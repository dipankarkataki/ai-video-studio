"""Remote access: use the studio from your own devices anywhere, and from nowhere else.

The studio keeps listening on 127.0.0.1 exactly as before. Remote access is a SECOND listener, off by default, bound only to
your private WireGuard address (never 0.0.0.0, never a public address) and wrapped in TLS from your own certificate authority.
A request arriving there is served only if ALL of this holds:

1. It carries a valid signature from an enrolled device. Each browser makes its own key pair (ECDSA P-256, the private key is
   non-extractable and never leaves the browser); the studio keeps only the public key. Every request is signed over its
   method, path and query, a hash of the body, a timestamp and a one-time number. A wrong signature, a time more than
   SKEW seconds off, a number seen before, or a request made before this process started is refused (a restart cannot be
   used to replay old requests), and so is anything when the studio cannot check - it fails closed.
2. Its device is not revoked and its source address is not locked out (repeated failures lock it for 15 minutes).
3. A paired device is a full administrator: it can do everything the studio's own computer does, with no passphrase. The one
   limit is the day's remote spending cap (set it to 0 for none). Only the connection itself (on/off, address, port) stays on
   the computer, because a wrong value would cut every device off. The studio still names each request's class (read, write,
   spend, destructive, admin, security) from its method and path, for the audit log.
4. Every change it makes is written to an append-only audit log.

Enrolling a device needs a one-time pairing code that exists only on this computer's screen (2 minutes, used once).
A kill switch (pause) stops all remote requests at once; the local studio keeps working.

Nothing here makes an AI call. Devices, the audit log and the configuration live in workspace/remote/ (mode 600).
"""
import base64
import functools
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.requests import Request

from app.core import logs
from app.core.asgi import watch_start
from app.core.config import ROOT

DIR = ROOT / "workspace" / "remote"
log = logs.get("remote")

SKEW = 60                       # seconds a request's time may differ from ours
NONCE_TTL = 180
PAIR_TTL = 120                  # a pairing code lives 2 minutes and works once
PAIR_TRIES = 5                  # wrong codes before pairing is locked for LOCK_SECONDS
FAIL_LIMIT, FAIL_WINDOW, LOCK_SECONDS = 10, 300, 900
MAX_SIGNED_BODY = 5_000_000     # a larger body is signed as "UNSIGNED" (the headers and path are still signed)
STARTED = time.time()
_lock = threading.RLock()
_nonces: Dict[str, float] = {}
_fails: Dict[str, List[float]] = {}
_pair: Dict[str, object] = {"hash": None, "expires": 0.0, "tries": 0, "locked_until": 0.0}
_REMOTE_PORT: Optional[int] = None          # set while the remote listener runs
_stop = threading.Event()
_server = None


class Denied(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ------------------------------------------------------------------ configuration and files

DEFAULTS = {"enabled": False, "paused": False, "host": "", "port": 8443, "cert": "", "key": "",
            "daily_spend_usd": 5.0, "names": []}


def _private(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _read(name: str, default):
    try:
        return json.loads((DIR / name).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def _write(name: str, data) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / f".{name}.{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    _private(tmp)
    tmp.replace(DIR / name)


def config() -> dict:
    stored = _read("config.json", {}) or {}
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}     # old passphrase settings are dropped


def save_config(**changes) -> dict:
    with _lock:
        c = config()
        c.update(changes)
        _write("config.json", c)
        return c


def valid_bind(host: str) -> bool:
    """Only a private address (your WireGuard address) may be listened on - never everything, never a public address."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not (ip.is_unspecified or ip.is_multicast or ip.is_global) and (ip.is_private or ip.is_loopback)


def public_config() -> dict:
    c = config()
    return {"enabled": c["enabled"], "paused": c["paused"], "host": c["host"], "port": c["port"],
            "listening": _REMOTE_PORT is not None,
            "daily_spend_usd": c["daily_spend_usd"],
            "tls": bool(c["cert"] and c["key"] and Path(c["cert"]).exists() and Path(c["key"]).exists())}


# ------------------------------------------------------------------ devices

_devices_cache: tuple = (None, [])       # ((mtime_ns, size, inode) of devices.json, its rows)


def devices(include_revoked: bool = True) -> List[dict]:
    """Every enrolled device. Read again only when devices.json changed (every signed request asks); each caller gets its
    own copies, so changing one never changes what the next request sees."""
    global _devices_cache
    try:
        st = (DIR / "devices.json").stat()
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)     # each save replaces the file: a new inode
    except FileNotFoundError:
        stamp = None
    if stamp is None:
        rows = []
    elif _devices_cache[0] == stamp:
        rows = _devices_cache[1]
    else:
        rows = _read("devices.json", []) or []
        _devices_cache = (stamp, rows)
    rows = [dict(d) for d in rows]
    return rows if include_revoked else [d for d in rows if not d.get("revoked")]


@functools.lru_cache(maxsize=64)
def _public_key(spki_b64: str) -> ec.EllipticCurvePublicKey:
    key = serialization.load_der_public_key(base64.b64decode(spki_b64))
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("The device key must be an ECDSA P-256 key")
    return key


def get_device(did: str) -> Optional[dict]:
    return next((d for d in devices() if d["id"] == did), None)


def revoke(did: str) -> None:
    with _lock:
        rows = devices()
        hit = next((d for d in rows if d["id"] == did), None)
        if not hit:
            raise KeyError(did)
        hit["revoked"] = time.time()
        _write("devices.json", rows)
    audit(did, "-", "REVOKE", "/devices", "admin", 200, "device revoked on this computer")


def _touch(did: str) -> None:
    """Note when a device was last seen (at most once a minute). Read and written under the lock, so it can never put
    back a device that was revoked (or drop one enrolled) between its read and its write."""
    with _lock:
        rows = devices()
        for d in rows:
            if d["id"] == did and time.time() - d.get("last_seen", 0) > 60:
                d["last_seen"] = time.time()
                _write("devices.json", rows)


# ------------------------------------------------------------------ pairing

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # no 0/O/1/I/L


def new_pairing_code() -> dict:
    """A one-time code, shown only on this computer. Makes any earlier code useless."""
    code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    with _lock:
        _pair.update(hash=hashlib.sha256(code.encode()).hexdigest(), expires=time.time() + PAIR_TTL, tries=0)
    return {"code": f"{code[:4]}-{code[4:]}", "expires_in": PAIR_TTL}


def enroll(code: str, name: str, spki_b64: str, ua: str = "", ip: str = "") -> dict:
    """Register a device with a valid pairing code. Wrong codes are counted and lock pairing."""
    with _lock:
        if time.time() < _pair["locked_until"]:
            raise Denied(429, "pairing_locked", "Too many wrong codes. Pairing is locked for a while.")
        ok = bool(_pair["hash"]) and time.time() < _pair["expires"] and hmac.compare_digest(
            _pair["hash"], hashlib.sha256(re.sub(r"[^A-Za-z0-9]", "", code or "").upper().encode()).hexdigest())
        if not ok:
            _pair["tries"] = int(_pair["tries"]) + 1
            if _pair["tries"] >= PAIR_TRIES:
                _pair.update(hash=None, locked_until=time.time() + LOCK_SECONDS)
            raise Denied(403, "bad_code", "That pairing code is wrong or has expired.")
        try:
            _public_key(spki_b64)                                  # a bad key doesn't use up a good code
        except Exception:  # noqa: BLE001
            raise Denied(422, "bad_key", "The device key is not valid.")
        _pair.update(hash=None, expires=0.0, tries=0)              # used once
    dev = {"id": secrets.token_hex(8), "name": (name or "Device").strip()[:60], "key": spki_b64, "created": time.time(),
           "last_seen": time.time(), "ua": ua[:160], "revoked": None}
    with _lock:
        rows = devices()
        rows.append(dev)
        _write("devices.json", rows)
    audit(dev["id"], ip, "ENROLL", "/api/remote/enroll", "admin", 200, f"device '{dev['name']}' paired")
    return {k: dev[k] for k in ("id", "name")}


# ------------------------------------------------------------------ failures and lockout

def _fail(who: str) -> None:
    now = time.time()
    with _lock:
        rows = [t for t in _fails.get(who, []) if now - t < FAIL_WINDOW] + [now]
        _fails[who] = rows
        if len(_fails) > 5000:
            for k in [k for k, v in _fails.items() if not v or now - v[-1] > FAIL_WINDOW]:
                _fails.pop(k, None)


def locked_out(who: str) -> bool:
    now = time.time()
    rows = [t for t in _fails.get(who, []) if now - t < FAIL_WINDOW]
    if len(rows) < FAIL_LIMIT:
        return False
    return now - rows[-1] < LOCK_SECONDS


# ------------------------------------------------------------------ signatures

def canonical(method: str, target: str, body_hash: str, ts: str, nonce: str, device: str) -> bytes:
    return "\n".join(["studio-v1", method.upper(), target, body_hash, ts, nonce, device]).encode("utf-8")


def body_hash(body: Optional[bytes], size: int) -> str:
    if size > MAX_SIGNED_BODY:
        return "UNSIGNED"
    return hashlib.sha256(body or b"").hexdigest()


def _b64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify(headers, method: str, target: str, body: Optional[bytes], size: int) -> dict:
    """The enrolled device that signed this request, or Denied. Nothing is accepted when a check cannot be made."""
    did, ts, nonce, sig = (headers.get(h, "") for h in ("x-device", "x-ts", "x-nonce", "x-sig"))
    if not (did and ts and nonce and sig):
        raise Denied(401, "unsigned", "This request is not signed.")
    dev = get_device(did)
    if not dev or dev.get("revoked"):
        raise Denied(401, "unknown_device", "This device is not enrolled (or was revoked).")
    try:
        t = int(ts)
    except ValueError:
        raise Denied(401, "bad_time", "Bad timestamp.")
    now = time.time()
    if abs(now - t) > SKEW:
        raise Denied(401, "clock", "This device's clock is too far from the studio's.")
    if t < STARTED - 1:
        raise Denied(401, "before_start", "Request made before the studio started.")
    if not re.fullmatch(r"[0-9a-f]{16,64}", nonce):
        raise Denied(401, "bad_nonce", "Bad nonce.")
    try:
        raw = _b64u(sig)
        if len(raw) != 64:
            raise ValueError
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        _public_key(dev["key"]).verify(der, canonical(method, target, body_hash(body, size), ts, nonce, did), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, Exception):  # noqa: BLE001 - anything that is not a clean pass is a refusal
        raise Denied(401, "bad_signature", "The signature is not valid.")
    with _lock:                                           # one-time number: only after the signature is good
        for k in [k for k, exp in _nonces.items() if exp < now]:
            _nonces.pop(k, None)
        if nonce in _nonces:
            raise Denied(401, "replay", "This request was already used.")
        if len(_nonces) > 200_000:
            raise Denied(503, "busy", "Too many requests to check right now.")
        _nonces[nonce] = now + NONCE_TTL
    _touch(did)
    return dev


# ------------------------------------------------------------------ what a request is

_ADMIN = [re.compile(p) for p in (
    r"^/api/settings", r"^/api/system", r"^/api/youtube/", r"^/api/channels/[^/]+/youtube", r"^/api/guidelines", r"^/api/skills",
    r"^/api/agents", r"^/api/tools/", r"^/api/bhim/tools", r"^/api/playbook",
    r"^/api/doctor/(undo|[^/]+/apply)$", r"^/api/fixes/[^/]+/(apply|undo)$", r"^/api/health/", r"^/api/library/music-default$")]
_SECURITY = re.compile(r"^/api/remote/(pairing|devices|pause|resume|config)")    # who may get in
_DESTRUCTIVE = [re.compile(p) for p in (
    r"^/api/library/(sounds/)?delete$", r"^/api/projects/[^/]+/back-to-script$", r"^/api/trash/[^/]+$", r"^/api/library/trash/[^/]+$")]
_SPEND = [re.compile(p) for p in (
    r"^/api/projects$", r"^/api/plan$", r"^/api/ideas$", r"^/api/stories/(discover|[^/]+/(approve|research))$",
    r"^/api/(demand/scan|grow/(analyze|sync|rescan|reviews)|selfcheck/run|voice-preview)$",
    r"^/api/projects/[^/]+/(research/(approve|revise)|script/(approve|revise)|review-script|voice/(all|approve|scene/\d+)|"
    r"test-image/(approve|reject)|images/(approve|draw-now|retry-failed)|test-video/(approve|reject)|clips/make-pending|"
    r"final/approve|titles|shorts|social-thumbnails|sounds/redesign|assistant|scenes|cast|assemble|preview|resume|parts/.+)$",
    r"^/api/projects/[^/]+/scenes/\d+$", r"^/api/sounds/missing/similar$", r"^/api/guidelines/[^/]+/draft$", r"^/api/bhim/sessions(/[^/]+/messages)?$")]
PUBLIC_GET = re.compile(r"^(/|/sw\.js|/static/.*|/fonts/.*|/assets/branding/.*|/api/remote/ping)$")
PUBLIC_POST = {"/api/remote/enroll"}


def classify(method: str, path: str) -> str:
    """public | read | write | spend | destructive | admin | security - decided here, from the method and the path."""
    m = method.upper()
    if (m == "GET" and PUBLIC_GET.match(path)) or (m == "POST" and path in PUBLIC_POST):
        return "public"
    if m in ("GET", "HEAD", "OPTIONS"):
        return "read"
    if path == "/api/telemetry/error":
        return "read"
    if _SECURITY.match(path):
        return "security"
    if m == "DELETE" or any(p.match(path) for p in _DESTRUCTIVE):
        return "destructive"
    if any(p.match(path) for p in _SPEND):
        return "spend"
    if any(p.match(path) for p in _ADMIN):
        return "admin"
    return "write"


def spent_today() -> float:
    from app.core import costs
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    return sum(e.get("usd", 0.0) for e in costs.entries(time.strftime("%Y-%m")) if e.get("at", 0) >= midnight)


def authorize(cls: str) -> None:
    """A verified device may do anything; only paid AI work from outside stops at the day's cap."""
    if cls == "spend":
        cap = float(config()["daily_spend_usd"])
        if cap and spent_today() >= cap:
            raise Denied(429, "spend_cap", f"The day's AI spending reached your remote limit (${cap:g}). Raise it under Remote access.")


# ------------------------------------------------------------------ audit

def audit(device: str, ip: str, method: str, path: str, cls: str, status: int, note: str = "") -> None:
    row = {"at": round(time.time(), 2), "device": device, "ip": ip, "method": method, "path": path[:200], "class": cls,
           "status": status, **({"note": note[:200]} if note else {})}
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        with (DIR / "audit.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        _private(DIR / "audit.jsonl")
    except OSError as e:
        log.warning("audit not written: %s", e)


def audit_tail(n: int = 200) -> List[dict]:
    try:
        lines = (DIR / "audit.jsonl").read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for ln in reversed(lines):
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


# ------------------------------------------------------------------ the guard (an HTTP middleware)

def is_remote(request) -> bool:
    srv = request.scope.get("server")
    return bool(_REMOTE_PORT and srv and srv[1] == _REMOTE_PORT)


def _json(status: int, code: str, message: str):
    return JSONResponse({"detail": message, "code": code}, status_code=status,
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


class RemoteGuard:
    """Runs first. Requests on the local port pass untouched; requests on the remote port must earn their way in."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        if not is_remote(request):
            return await self.app(scope, receive, send)
        c = config()
        ip = (request.client.host if request.client else "?")
        path, method = scope["path"], request.method
        if not c["enabled"] or c["paused"]:
            return await _json(503, "paused", "Remote access is switched off.")(scope, receive, send)
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in {c["host"].lower(), *[n.lower() for n in c["names"]]}:
            audit("-", ip, method, path, "?", 403, "wrong Host name")
            return await _json(403, "bad_host", "Wrong address.")(scope, receive, send)
        cls = classify(method, path)
        dev = None
        started = False
        downstream = receive

        def answer(message: dict) -> None:          # as the answer starts: its headers, and the audit line
            nonlocal started
            started = True
            status = message["status"]
            headers = MutableHeaders(scope=message)
            headers.setdefault("X-Content-Type-Options", "nosniff")
            if path.startswith("/api/"):
                headers["Cache-Control"] = "no-store"
            if cls in ("write", "spend", "destructive", "admin", "security") or status >= 400:
                audit(scope.get("remote_device", "-"), ip, method, path, cls, status)
        try:
            if locked_out(ip):
                raise Denied(429, "locked_out", "Too many failed attempts. Try again later.")
            if cls != "public":
                size = int(request.headers.get("content-length") or 0)
                signed_body = method not in ("GET", "HEAD") and size <= MAX_SIGNED_BODY
                body = await request.body() if signed_body else b""
                if signed_body:
                    downstream = _replay(body, receive)       # the app reads the very body that was checked
                target = path + (("?" + request.url.query) if request.url.query else "")
                try:
                    dev = verify(request.headers, method, target, body, size)
                except Denied:
                    _fail(ip)
                    raise
                authorize(cls)
                scope["remote_device"] = dev["id"]
            scope["remote_ok"] = True
            scope["remote_class"] = cls
            await self.app(scope, downstream, watch_start(send, answer))
        except Denied as e:
            if started:
                raise
            audit(dev["id"] if dev else "-", ip, method, path, cls, e.status, e.code)
            await _json(e.status, e.code, e.message)(scope, receive, send)


def _replay(body: bytes, receive):
    """A receive() that gives the body already read, once, then whatever comes next (e.g. the client leaving)."""
    given = False

    async def replay() -> dict:
        nonlocal given
        if not given:
            given = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()
    return replay


def refuse_if_remote(request) -> None:
    """For what only the studio's own computer may change: the connection every device depends on."""
    if request.scope.get("remote_ok") or is_remote(request):
        raise Denied(403, "admin_local_only", "The connection (on/off, address, port) is changed on the studio's own computer.")


# ------------------------------------------------------------------ the second listener

def start_listener(app) -> bool:
    """Start the remote listener if it is enabled, has a private bind address and a certificate. Safe to call at start-up."""
    global _REMOTE_PORT, _server
    c = config()
    if not c["enabled"]:
        return False
    if not valid_bind(c["host"]):
        log.warning("Remote access not started: '%s' is not a private address", c["host"])
        return False
    if not (c["cert"] and c["key"] and Path(c["cert"]).exists() and Path(c["key"]).exists()):
        log.warning("Remote access not started: no TLS certificate (run scripts/remote_setup.py)")
        return False
    _stop.clear()
    _REMOTE_PORT = int(c["port"])
    threading.Thread(target=_serve, args=(app, c), daemon=True, name="remote-listener").start()
    log.info("Remote access starting on %s:%s (private address, TLS)", c["host"], c["port"])
    return True


def _serve(app, c: dict) -> None:
    """Run the listener; if the WireGuard address isn't up yet (the tunnel starts after the studio), try again every 20 s."""
    global _server
    import uvicorn
    while not _stop.is_set():
        cfg = uvicorn.Config(app, host=c["host"], port=int(c["port"]), ssl_certfile=c["cert"], ssl_keyfile=c["key"],
                             lifespan="off", log_level="warning", access_log=False)
        _server = uvicorn.Server(cfg)
        try:
            _server.run()
        except (SystemExit, Exception) as e:  # noqa: BLE001 - uvicorn exits when it can't bind
            log.warning("Remote listener not running (%s) - trying again in 20 s", str(e)[:100] or "address not available")
        if _stop.wait(20):
            break


def stop_listener() -> None:
    global _REMOTE_PORT, _server
    _stop.set()
    if _server is not None:
        _server.should_exit = True
    _server, _REMOTE_PORT = None, None


def pause(on: bool) -> None:
    """The kill switch: while paused, every remote request is refused (the listener stays up and answers 'switched off')."""
    save_config(paused=bool(on))
    audit("-", "local", "PAUSE" if on else "RESUME", "/api/remote", "admin", 200)
