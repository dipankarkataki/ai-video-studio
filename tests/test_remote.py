"""Remote access: only an enrolled device, signing every request, reaches the studio from outside - and only for what its class
allows. These tests act as the attacker too: unsigned, forged, tampered, replayed, stale, revoked, wrong address, locked out."""
import base64
import json
import secrets
import shutil
import subprocess
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from fastapi.testclient import TestClient

from app.core import costs, remote, remote_setup

LOCAL = "http://127.0.0.1:8000"
REMOTE = "https://10.77.0.1:8443"


def _spki(key) -> str:
    return base64.b64encode(key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()


def _sig(key, method, target, body, did, ts=None, nonce=None):
    ts, nonce = str(int(time.time()) if ts is None else ts), nonce or secrets.token_hex(16)
    msg = remote.canonical(method, target, remote.body_hash(body, len(body)), ts, nonce, did)
    r, s = decode_dss_signature(key.sign(msg, ec.ECDSA(hashes.SHA256())))
    raw = base64.urlsafe_b64encode(r.to_bytes(32, "big") + s.to_bytes(32, "big")).rstrip(b"=").decode()
    return {"X-Device": did, "X-Ts": ts, "X-Nonce": nonce, "X-Sig": raw}


class World:
    """The studio with remote access on: a local client (this computer) and a remote client (a device on the tunnel)."""

    def __init__(self, local, remote_c):
        self.local, self.remote = local, remote_c

    def enroll(self, name="Phone"):
        key = ec.generate_private_key(ec.SECP256R1())
        code = self.local.post("/api/remote/pairing").json()["code"]
        r = self.remote.post("/api/remote/enroll", json={"code": code, "name": name, "public_key": _spki(key)})
        assert r.status_code == 200, r.text
        return key, r.json()["id"]

    def call(self, key, did, method, path, body=None, headers=None, **sign):
        raw = json.dumps(body).encode() if body is not None else b""
        h = {**_sig(key, method, path, raw, did, **sign), "Content-Type": "application/json", **(headers or {})}
        return self.remote.request(method, path, content=raw, headers=h)

    def unlock(self, key, did, pw="correct horse battery"):
        return self.call(key, did, "POST", "/api/remote/unlock", {"passphrase": pw})


@pytest.fixture
def world(studio):
    import app.main as m
    remote.save_config(enabled=True, host="10.77.0.1", port=8443, daily_spend_usd=5.0)
    with TestClient(m.app, base_url=LOCAL) as local:
        remote._REMOTE_PORT = 8443              # as if the listener were up (the studio fixture starts none)
        w = World(local, TestClient(m.app, base_url=REMOTE))
        assert local.post("/api/remote/passphrase", json={"passphrase": "correct horse battery"}).status_code == 200
        yield w


# ---------------------------------------------------------------- where it listens, and what a request is

def test_it_only_ever_listens_on_a_private_address():
    for ok in ("10.77.0.1", "192.168.1.5", "fd00::1", "127.0.0.1"):
        assert remote.valid_bind(ok)
    for bad in ("0.0.0.0", "::", "8.8.8.8", "2405:201:a805::1", "studio.local", "", "10.77.0.1/24"):
        assert not remote.valid_bind(bad), bad


def test_each_request_is_classified_by_the_studio_not_by_the_app():
    c = remote.classify
    assert c("GET", "/") == "public" and c("GET", "/static/js/core.js") == "public" and c("POST", "/api/remote/enroll") == "public"
    assert c("GET", "/api/projects") == "read" and c("GET", "/files/x/final.mp4") == "read" and c("POST", "/api/telemetry/error") == "read"
    assert c("POST", "/api/projects/x/stop") == "write" and c("PUT", "/api/projects/x/script") == "write"
    assert c("POST", "/api/projects/x/script/approve") == "spend" and c("POST", "/api/projects") == "spend"
    assert c("POST", "/api/bhim/sessions/abc/messages") == "spend" and c("POST", "/api/projects/x/final/approve") == "spend"
    assert c("DELETE", "/api/projects/x") == "destructive" and c("POST", "/api/library/delete") == "destructive"
    for admin in (("PUT", "/api/settings"), ("POST", "/api/youtube/client"), ("POST", "/api/guidelines/x/undo"), ("PUT", "/api/guidelines/x"),
                  ("POST", "/api/skills/lessons/x"), ("POST", "/api/agents/promote/x"), ("DELETE", "/api/bhim/tools/x"),
                  ("POST", "/api/remote/pairing"), ("GET", "/api/remote/status") if False else ("POST", "/api/remote/pause"),
                  ("POST", "/api/doctor/x/apply"), ("POST", "/api/fixes/x/apply"), ("POST", "/api/playbook")):
        assert c(*admin) == "admin", admin
    assert c("POST", "/api/some/new/route") == "write"                 # anything unknown is treated as a change, never as a read


# ---------------------------------------------------------------- pairing

def test_pairing_needs_the_code_from_this_computers_screen_and_works_once(world):
    key = ec.generate_private_key(ec.SECP256R1())
    spki = _spki(key)
    assert world.remote.post("/api/remote/enroll", json={"code": "ABCD-EFGH", "name": "x", "public_key": spki}).status_code == 403
    code = world.local.post("/api/remote/pairing").json()["code"]
    ok = world.remote.post("/api/remote/enroll", json={"code": code, "name": "Phone", "public_key": spki})
    assert ok.status_code == 200 and ok.json()["name"] == "Phone"
    assert world.remote.post("/api/remote/enroll", json={"code": code, "name": "again", "public_key": spki}).status_code == 403   # used once
    stored = (remote.DIR / "devices.json").read_text()
    assert spki in stored and "PRIVATE" not in stored and oct((remote.DIR / "devices.json").stat().st_mode & 0o777) == "0o600"


def test_pairing_codes_expire_lock_after_wrong_guesses_and_refuse_bad_keys(world, monkeypatch):
    rsa_key = rsa.generate_private_key(65537, 2048)
    spki_rsa = base64.b64encode(rsa_key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
    code = world.local.post("/api/remote/pairing").json()["code"]
    assert world.remote.post("/api/remote/enroll", json={"code": code, "name": "x", "public_key": spki_rsa}).status_code == 422
    assert world.remote.post("/api/remote/enroll", json={"code": code, "name": "x", "public_key": "not-a-key"}).status_code == 422
    code = world.local.post("/api/remote/pairing").json()["code"]
    remote._pair["expires"] = time.time() - 1                                              # two minutes passed
    assert world.remote.post("/api/remote/enroll", json={"code": code, "name": "x", "public_key": _spki(ec.generate_private_key(ec.SECP256R1()))}).status_code == 403
    world.local.post("/api/remote/pairing")
    statuses = [world.remote.post("/api/remote/enroll", json={"code": f"WRONG{i:03}", "name": "x", "public_key": "k"}).status_code for i in range(6)]
    assert statuses[-1] == 429                                                              # five wrong guesses lock pairing
    fresh = world.local.post("/api/remote/pairing").json()["code"]
    assert world.remote.post("/api/remote/enroll", json={"code": fresh, "name": "x", "public_key": "k"}).status_code == 429


# ---------------------------------------------------------------- signatures

def test_a_signed_request_is_served_and_every_forgery_is_not(world):
    key, did = world.enroll()
    assert world.call(key, did, "GET", "/api/projects").status_code == 200
    assert world.remote.get("/api/projects").status_code == 401                              # unsigned
    other = ec.generate_private_key(ec.SECP256R1())
    forged = world.call(other, did, "GET", "/api/projects")                                  # right device id, someone else's key
    assert forged.status_code == 401 and forged.json()["code"] == "bad_signature"
    assert world.call(key, "0000000000000000", "GET", "/api/projects").json()["code"] == "unknown_device"
    h = _sig(key, "GET", "/api/projects", b"", did)
    assert world.remote.get("/api/projects", headers=h).status_code == 200
    assert world.remote.get("/api/projects", headers=h).json()["code"] == "replay"           # the same request again
    assert world.remote.get("/api/projects?x=1", headers=_sig(key, "GET", "/api/projects", b"", did)).json()["code"] == "bad_signature"   # another target
    old = world.call(key, did, "GET", "/api/projects", ts=int(time.time()) - 600)
    assert old.status_code == 401 and old.json()["code"] == "clock"
    future = world.call(key, did, "GET", "/api/projects", ts=int(time.time()) + 600)
    assert future.json()["code"] == "clock"
    stale = world.call(key, did, "GET", "/api/projects", ts=int(remote.STARTED) - 30)
    assert stale.json()["code"] in ("clock", "before_start")


def test_a_request_recorded_before_a_restart_cannot_be_replayed(world, monkeypatch):
    key, did = world.enroll()
    recorded = _sig(key, "GET", "/api/projects", b"", did, ts=int(time.time()) - 20)       # captured a moment ago, valid in time
    monkeypatch.setattr(remote, "STARTED", time.time() + 1)                                 # the studio restarted since
    r = world.remote.get("/api/projects", headers=recorded)
    assert r.status_code == 401 and r.json()["code"] == "before_start"


def test_a_changed_body_breaks_the_signature(world):
    key, did = world.enroll()
    world.unlock(key, did)
    good = _sig(key, "POST", "/api/projects/nope/stop", b'{"a": 1}', did)
    tampered = world.remote.post("/api/projects/nope/stop", content=b'{"a": 2}', headers={**good, "Content-Type": "application/json"})
    assert tampered.status_code == 401 and tampered.json()["code"] == "bad_signature"
    assert world.call(key, did, "POST", "/api/projects/nope/stop", {"a": 1}).status_code == 404       # the guard let it through


def test_a_revoked_device_is_cut_off_at_once(world):
    key, did = world.enroll()
    assert world.call(key, did, "GET", "/api/projects").status_code == 200
    assert world.local.post(f"/api/remote/devices/{did}/revoke").status_code == 200
    assert world.call(key, did, "GET", "/api/projects").json()["code"] == "unknown_device"


def test_repeated_bad_signatures_lock_the_source_out(world):
    key, did = world.enroll()
    other = ec.generate_private_key(ec.SECP256R1())
    codes = [world.call(other, did, "GET", "/api/projects").status_code for _ in range(remote.FAIL_LIMIT + 1)]
    assert codes[0] == 401 and codes[-1] == 429
    assert world.call(key, did, "GET", "/api/projects").status_code == 429                   # even the real device waits


def test_the_wrong_address_and_the_kill_switch_stop_everything(world):
    key, did = world.enroll()
    r = world.remote.get("/api/projects", headers={**_sig(key, "GET", "/api/projects", b"", did), "Host": "evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "bad_host"
    assert world.local.post("/api/remote/pause").status_code == 200
    r = world.call(key, did, "GET", "/api/projects")
    assert r.status_code == 503 and world.remote.get("/").status_code == 503
    assert world.local.get("/api/projects").status_code == 200                                # this computer is unaffected
    world.local.post("/api/remote/resume")
    assert world.call(key, did, "GET", "/api/projects").status_code == 200
    remote.save_config(enabled=False)
    assert world.call(key, did, "GET", "/api/projects").status_code == 503


# ---------------------------------------------------------------- what a device may do

def test_changes_need_the_passphrase_and_it_must_be_right(world):
    key, did = world.enroll()
    locked = world.call(key, did, "POST", "/api/projects/nope/stop")
    assert locked.status_code == 423 and locked.json()["code"] == "locked"
    assert world.unlock(key, did, "wrong passphrase").status_code == 403
    assert world.call(key, did, "POST", "/api/projects/nope/stop").status_code == 423
    assert world.unlock(key, did).status_code == 200
    assert world.call(key, did, "POST", "/api/projects/nope/stop").status_code == 404        # past the guard: the project just doesn't exist
    me = world.call(key, did, "GET", "/api/remote/me").json()
    assert me["unlocked_until"] and me["device"] == "Phone"
    world.call(key, did, "POST", "/api/remote/lock")
    assert world.call(key, did, "POST", "/api/projects/nope/stop").status_code == 423
    remote.save_config(passphrase=None)
    no_pw = world.unlock(key, did)
    assert no_pw.status_code == 403 and "No write passphrase" in no_pw.json()["detail"]      # no passphrase set = read-only for ever


def test_deleting_needs_the_passphrase_typed_recently(world):
    key, did = world.enroll()
    world.unlock(key, did)
    assert world.call(key, did, "DELETE", "/api/projects/nope").status_code == 404
    remote._sessions[did]["at"] = time.time() - remote.RECENT_UNLOCK - 5
    r = world.call(key, did, "DELETE", "/api/projects/nope")
    assert r.status_code == 423 and r.json()["code"] == "locked_recent"
    assert world.call(key, did, "POST", "/api/projects/nope/stop").status_code == 404        # an ordinary change still works


def test_admin_actions_are_never_possible_from_a_remote_device(world):
    key, did = world.enroll()
    world.unlock(key, did)
    for method, path, body in (("PUT", "/api/settings", {"x": 1}), ("POST", "/api/remote/pairing", None), ("POST", "/api/remote/pause", None),
                               ("POST", "/api/remote/passphrase", {"passphrase": "another long one"}), ("GET", "/api/remote/status", None),
                               ("GET", "/api/remote/audit", None), ("PUT", "/api/guidelines/safety.rule", {"text": "x" * 40, "confirm": True}),
                               ("POST", "/api/youtube/disconnect", None), ("POST", "/api/playbook", {"area": "hook", "lesson": "x"})):
        r = world.call(key, did, method, path, body)
        if method == "GET":                       # GET admin pages are plain reads of status: they must still refuse the management calls
            assert r.status_code in (403,), (path, r.status_code)
        else:
            assert r.status_code == 403 and r.json()["code"] == "admin_local_only", (path, r.status_code, r.text[:80])
    assert world.local.get("/api/remote/status").status_code == 200                          # this computer can


def test_spending_stops_at_the_daily_limit(world):
    key, did = world.enroll()
    world.unlock(key, did)
    remote.save_config(daily_spend_usd=1.0)
    assert world.call(key, did, "POST", "/api/projects/nope/titles", {"target": "script"}).status_code == 404      # under the limit: allowed
    costs.project.set("v1"); costs.step.set("script")
    costs.record("gemini-text", 1, 1, usd=1.5)
    r = world.call(key, did, "POST", "/api/projects/nope/titles", {"target": "script"})
    assert r.status_code == 429 and r.json()["code"] == "spend_cap"
    assert world.call(key, did, "POST", "/api/projects/nope/stop").status_code == 404        # a free change is not stopped by it
    assert world.call(key, did, "GET", "/api/projects").status_code == 200


def test_the_page_and_its_files_are_open_but_all_data_is_signed(world):
    assert world.remote.get("/").status_code == 200
    assert world.remote.get("/static/js/core.js").status_code == 200 and world.remote.get("/sw.js").status_code == 200
    assert world.remote.get("/api/remote/ping").json()["now"] > 0
    for path in ("/api/projects", "/api/spend", "/files/anything/project.json", "/api/publish", "/api/bhim/sessions"):
        assert world.remote.get(path).status_code == 401, path


def test_no_secret_leaves_in_any_answer_a_device_can_read(world, monkeypatch):
    import app.core.config as config
    monkeypatch.setattr(config, "GEMINI_API_KEY", "SENTINEL-KEY-123456789")
    monkeypatch.setenv("GEMINI_API_KEY", "SENTINEL-KEY-123456789")
    key, did = world.enroll()
    for path in ("/api/settings", "/api/system", "/api/health", "/api/projects", "/api/publish", "/api/spend", "/api/guidelines",
                 "/api/doctor", "/api/skills", "/api/agents", "/api/remote/me", "/api/youtube/status"):
        r = world.call(key, did, "GET", path)
        assert "SENTINEL-KEY" not in r.text, path
        assert "PRIVATE KEY" not in r.text, path
    assert world.local.get("/api/remote/status").json().get("devices")
    status = json.dumps(world.local.get("/api/remote/status").json())
    assert did in status and "key" not in json.loads(status)["devices"][0]                  # the public key is not even listed


def test_every_change_and_every_refusal_is_in_the_audit_log(world):
    key, did = world.enroll()
    world.call(key, did, "POST", "/api/projects/nope/stop")                                   # locked
    world.unlock(key, did)
    world.call(key, did, "POST", "/api/projects/nope/stop")                                   # allowed
    world.call(key, did, "PUT", "/api/settings", {"x": 1})                                    # admin
    world.remote.get("/api/projects")                                                         # unsigned
    rows = world.local.get("/api/remote/audit").json()["items"]
    seen = {(r["method"], r["path"], r["status"]) for r in rows}
    assert ("POST", "/api/projects/nope/stop", 423) in seen and ("POST", "/api/projects/nope/stop", 404) in seen
    assert ("PUT", "/api/settings", 403) in seen and ("GET", "/api/projects", 401) in seen and ("ENROLL", "/api/remote/enroll", 200) in seen
    assert all("body" not in r and "passphrase" not in json.dumps(r) for r in rows)


def test_this_computers_own_port_is_unchanged_and_cannot_borrow_remote_status(world):
    assert world.local.get("/api/projects").status_code == 200 and world.local.post("/api/projects/nope/stop").status_code == 404
    spoof = world.local.get("/api/projects", headers={"X-Device": "x"})
    assert spoof.status_code == 200                                                          # headers mean nothing on the local port
    from app.core.security import local_only  # noqa: F401
    foreign = world.local.get("/api/projects", headers={"Host": "10.77.0.1:8000"})
    assert foreign.status_code == 403                                                        # another Host on the local port is still refused


# ---------------------------------------------------------------- chat from a device

def test_a_chat_started_from_a_device_cannot_run_code_or_install_packages(world):
    from app.bhim import store, tools
    sid = world.local.post("/api/bhim/sessions").json()["id"]
    assert tools.remote_blocked(sid, "run_python") is None
    store.update(sid, lambda x: x.__setitem__("remote_turn", True))
    for name in ("run_python", "create_tool", "install_package", "request_tool"):
        assert tools.remote_blocked(sid, name)["ok"] is False
    assert tools.remote_blocked(sid, "any_made_tool", dynamic=True)["ok"] is False
    assert tools.remote_blocked(sid, "web_research") is None and tools.remote_blocked(sid, "generate_image") is None


# ---------------------------------------------------------------- the browser's signing matches the server

@pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the browser's signing code")
def test_a_browser_key_that_was_enrolled_signs_requests_the_studio_accepts(world):
    sw = (remote.ROOT / "static" / "sw.js").read_text()      # the service worker builds the very message the studio verifies
    assert '["studio-v1", method, url.pathname + url.search, bodyHash, ts, nonce, dev.id].join("\\n")' in sw
    js = r"""
    const hex = (b) => [...new Uint8Array(b)].map((x) => x.toString(16).padStart(2, '0')).join('');
    const b64u = (b) => Buffer.from(b).toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    (async () => {
      const [, , did, code, host] = process.argv;
      const kp = await crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, false, ['sign', 'verify']);
      const spki = Buffer.from(await crypto.subtle.exportKey('spki', kp.publicKey)).toString('base64');
      const sign = async (method, target, bodyText, id) => {
        const body = new TextEncoder().encode(bodyText);
        const bodyHash = hex(await crypto.subtle.digest('SHA-256', body));
        const ts = String(Math.floor(Date.now() / 1000)), nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
        const msg = new TextEncoder().encode(['studio-v1', method, target, bodyHash, ts, nonce, id].join('\n'));
        const sig = await crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, kp.privateKey, msg);
        return { 'X-Device': id, 'X-Ts': ts, 'X-Nonce': nonce, 'X-Sig': b64u(sig) };
      };
      // the page prints its public key; the test enrols it and gives back the device id; then the page signs requests
      console.log(JSON.stringify({ spki }));
      process.stdin.once('data', async (d) => {
        const id = String(d).trim();
        console.log(JSON.stringify({ get: await sign('GET', '/api/projects', '', id), post: await sign('POST', '/api/projects/nope/stop', '{"a":1}', id) }));
        process.exit(0);
      });
    })();
    """
    proc = subprocess.Popen(["node", "-e", js], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    spki = json.loads(proc.stdout.readline())["spki"]
    code = world.local.post("/api/remote/pairing").json()["code"]
    did = world.remote.post("/api/remote/enroll", json={"code": code, "name": "Browser", "public_key": spki}).json()["id"]
    proc.stdin.write(did + "\n")
    proc.stdin.flush()
    signed = json.loads(proc.stdout.readline())
    proc.wait(timeout=10)
    assert world.remote.get("/api/projects", headers=signed["get"]).status_code == 200      # a signature made by the browser's own code
    assert world.remote.post("/api/projects/nope/stop", content=b'{"a":1}',
                             headers={**signed["post"], "Content-Type": "application/json"}).status_code == 423   # verified, then locked: no passphrase yet


# ---------------------------------------------------------------- the setup tools

def test_setup_makes_a_usable_ca_certificate_and_wireguard_files(tmp_path):
    f = remote_setup.make_certificates(["10.77.0.1"], ["studio.local"], tmp_path / "tls")
    leaf = x509.load_pem_x509_certificate(open(f["cert"], "rb").read())
    ca = x509.load_pem_x509_certificate(open(f["ca"], "rb").read())
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(i) for i in san.get_values_for_type(x509.IPAddress)] == ["10.77.0.1"] and "studio.local" in san.get_values_for_type(x509.DNSName)
    leaf.verify_directly_issued_by(ca)
    assert (tmp_path / "tls" / "server.key").stat().st_mode & 0o777 == 0o600 and (tmp_path / "tls" / "ca.key").stat().st_mode & 0o777 == 0o600
    w = remote_setup.wireguard_configs("2405:201:a805::5", 51820, 2, tmp_path / "wg")
    studio, dev1 = open(w["studio"]).read(), open(w["device1"]).read()
    assert "ListenPort = 51820" in studio and studio.count("[Peer]") == 2 and "AllowedIPs = 10.77.0.2/32" in studio
    assert "Endpoint = [2405:201:a805::5]:51820" in dev1 and "AllowedIPs = 10.77.0.1/32" in dev1 and "0.0.0.0/0" not in dev1
    for line in dev1.splitlines():
        if line.startswith(("PrivateKey", "PublicKey")):
            assert len(base64.b64decode(line.split("= ", 1)[1])) == 32
    assert (tmp_path / "wg" / "studio.conf").stat().st_mode & 0o777 == 0o600
    assert "caffeinate" in remote_setup.launchd_plist(tmp_path) and "KeepAlive" in remote_setup.launchd_plist(tmp_path)
