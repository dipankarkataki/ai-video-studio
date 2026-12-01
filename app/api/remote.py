"""Remote access: pairing and managing devices (on this computer only), and the few calls a paired device makes."""
import time
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core import remote

router = APIRouter()


def _local(request: Request) -> None:
    try:
        remote.refuse_if_remote(request)
    except remote.Denied as e:
        raise HTTPException(e.status, e.message)


def _wrap(fn, *a, **k):
    try:
        return fn(*a, **k)
    except remote.Denied as e:
        raise HTTPException(e.status, e.message)


class Enroll(BaseModel):
    code: str = Field(max_length=32)
    name: str = Field("", max_length=60)
    public_key: str = Field(max_length=400)           # the device's ECDSA P-256 public key, SPKI, base64


class Unlock(BaseModel):
    passphrase: str = Field(max_length=200)


class Passphrase(BaseModel):
    passphrase: str = Field(max_length=200)


class Config(BaseModel):
    enabled: Optional[bool] = None
    host: Optional[str] = Field(None, max_length=64)
    port: Optional[int] = Field(None, ge=1024, le=65535)
    daily_spend_usd: Optional[float] = Field(None, ge=0, le=1000)
    write_minutes: Optional[int] = Field(None, ge=1, le=240)
    names: Optional[List[str]] = None


# ------------------------------------------------------------------ what a paired device may call

@router.get("/api/remote/ping")
def ping():
    """Unsigned: the studio's clock, so a device with a wrong clock can still sign correctly."""
    return {"now": time.time()}


@router.post("/api/remote/enroll")
def enroll(body: Enroll, request: Request):
    """Pair a new device with the one-time code shown on the studio's own screen."""
    ip = request.client.host if request.client else "?"
    return _wrap(remote.enroll, body.code, body.name, body.public_key, request.headers.get("user-agent", ""), ip)


@router.get("/api/remote/me")
def me(request: Request):
    did = request.scope.get("remote_device")
    if not did:
        raise HTTPException(401, "Not a remote device")
    dev = remote.get_device(did) or {}
    s = remote.session(did)
    cap = float(remote.config()["daily_spend_usd"])
    spent = remote.spent_today()
    return {"device": dev.get("name"), "unlocked_until": s["until"] if s else None,
            "has_passphrase": bool(remote.config()["passphrase"]), "spend_cap_usd": cap, "spent_today_usd": round(spent, 2)}


@router.post("/api/remote/unlock")
def unlock(body: Unlock, request: Request):
    did = request.scope.get("remote_device")
    if not did:
        raise HTTPException(401, "Not a remote device")
    return _wrap(remote.unlock, did, body.passphrase, request.client.host if request.client else "")


@router.post("/api/remote/lock")
def lock(request: Request):
    did = request.scope.get("remote_device")
    if did:
        remote.lock(did)
    return {"ok": True}


# ------------------------------------------------------------------ managing it (this computer only)

@router.get("/api/remote/status")
def status(request: Request):
    _local(request)
    devs = [{k: d.get(k) for k in ("id", "name", "created", "last_seen", "ua", "revoked")} for d in remote.devices()]
    return {**remote.public_config(), "devices": devs, "pair_locked": time.time() < remote._pair["locked_until"]}


@router.post("/api/remote/config")
def set_config(body: Config, request: Request):
    _local(request)
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    if "host" in changes and changes["host"] and not remote.valid_bind(changes["host"]):
        raise HTTPException(422, "Use your private WireGuard address (like 10.77.0.1), never a public one or 0.0.0.0.")
    if changes.get("enabled") and not (changes.get("host") or remote.config()["host"]):
        raise HTTPException(422, "Set the WireGuard address first.")
    remote.save_config(**changes)
    return {**remote.public_config(), "restart_needed": True}


@router.post("/api/remote/pairing")
def pairing(request: Request):
    _local(request)
    return remote.new_pairing_code()


@router.post("/api/remote/devices/{did}/revoke")
def revoke(did: str, request: Request):
    _local(request)
    try:
        remote.revoke(did)
    except KeyError:
        raise HTTPException(404, "No such device")
    return {"ok": True}


@router.post("/api/remote/passphrase")
def passphrase(body: Passphrase, request: Request):
    _local(request)
    try:
        remote.set_passphrase(body.passphrase)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"ok": True}


@router.post("/api/remote/pause")
def pause(request: Request):
    _local(request)
    remote.pause(True)
    return {"paused": True}


@router.post("/api/remote/resume")
def resume(request: Request):
    _local(request)
    remote.pause(False)
    return {"paused": False}


@router.get("/api/remote/audit")
def audit(request: Request, n: int = 200):
    _local(request)
    return {"items": remote.audit_tail(max(1, min(n, 1000)))}
