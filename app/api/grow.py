"""Grow: YouTube connection, channel analytics, the growth agents' insights, ideas and the playbook."""
import threading
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.core import logs
from app.studio import channels, growth, playbook, storage, youtube

router = APIRouter()
log = logs.get("grow")
JOB = {"state": "idle", "message": "", "error": "", "at": 0.0}
_job_lock = threading.Lock()


def _run(name: str, fn) -> dict:
    """One growth job at a time, in the background (sync, analysis)."""
    with _job_lock:
        if JOB["state"] == "running":
            raise HTTPException(409, "BHIM is already working on the analytics - wait a moment")
        JOB.update(state="running", message=name, error="", at=time.time())

    def work():
        try:
            fn(lambda m: JOB.update(message=m))
            JOB.update(state="done", message="Up to date")
        except youtube.NotConnected as e:
            JOB.update(state="error", error=str(e))
        except Exception as e:  # noqa: BLE001
            JOB.update(state="error", error=str(e)[:300])
            log.warning("growth job failed: %s", e)
    threading.Thread(target=work, daemon=True).start()
    return {"ok": True}


def _sync_and_analyze(say):
    youtube.sync(say)
    say("BHIM is studying your channel: what works, what to make next…")
    growth.analyze()


@router.get("/api/grow")
def overview():
    st = youtube.status()
    cid = growth.studio_channel()
    return {"youtube": st, "job": JOB, "insights": growth.insights(), "videos": growth.video_rows() if st["connected"] else [],
            "channel": youtube.data().get("channel") if st["connected"] else None,
            "daily": youtube.data().get("daily", [])[-28:] if st["connected"] else [],
            "report": growth.report_card(), "studio_channel": cid,
            "channels": [{"id": c["id"], "name": c["name"]} for c in channels.list_all()],
            "playbook": playbook.load(cid)["lessons"], "studio_rules": playbook.load(None)["lessons"],
            "competitors": youtube.competitors(), "market": youtube.data().get("market", [])[:12] if st["connected"] else []}


# ------------------------------------------------------------------ connecting YouTube

class ClientBody(BaseModel):
    raw: dict = Field(default_factory=dict)       # Google's downloaded client JSON
    client_id: str = ""
    client_secret: str = ""


@router.post("/api/youtube/client")
def set_client(body: ClientBody):
    try:
        youtube.save_client(body.raw or {"client_id": body.client_id, "client_secret": body.client_secret})
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/api/youtube/connect")
def connect(request: Request):
    host = request.url.hostname
    if host not in ("127.0.0.1", "localhost"):
        raise HTTPException(400, "Open the studio at http://127.0.0.1 to connect YouTube")
    redirect = f"http://{host}:{request.url.port or 80}/api/youtube/callback"
    try:
        return RedirectResponse(youtube.auth_url(redirect))
    except youtube.NotConnected as e:
        raise HTTPException(400, str(e))


@router.get("/api/youtube/callback")
def callback(code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return HTMLResponse(f"<p>YouTube wasn't connected ({error or 'no code'}). <a href='/#grow'>Back to the studio</a></p>")
    try:
        youtube.finish(code, state)
    except Exception as e:  # noqa: BLE001
        return HTMLResponse(f"<p>YouTube wasn't connected: {str(e)[:300]}</p><p><a href='/#grow'>Back to the studio</a></p>")
    try:
        _run("Connected - pulling your channel's data…", _sync_and_analyze)
    except HTTPException:
        pass
    return RedirectResponse("/#grow")


@router.post("/api/youtube/disconnect")
def disconnect():
    youtube.disconnect()
    return {"ok": True}


# ------------------------------------------------------------------ jobs and links

@router.post("/api/grow/sync")
def sync():
    if not youtube.connected():
        raise HTTPException(400, "Connect YouTube first")
    return _run("Pulling your channel's data…", _sync_and_analyze)


@router.post("/api/grow/analyze")
def analyze():
    """Without YouTube it still works: trends + playbook + best practice → what to make next."""
    return _run("BHIM is studying trends and your channel…", lambda say: growth.analyze())


class LinkBody(BaseModel):
    slug: str
    video_id: Optional[str] = None


@router.post("/api/grow/link")
def link(body: LinkBody):
    if not storage.project_dir(body.slug).exists():
        raise HTTPException(404, "Project not found")
    growth.link(body.slug, body.video_id)
    return {"ok": True}


class Competitors(BaseModel):
    handles: list = Field(default_factory=list)


@router.post("/api/grow/competitors")
def set_competitors(body: Competitors):
    return {"handles": youtube.set_competitors([str(h) for h in body.handles][:10])}


class ChannelPick(BaseModel):
    channel_id: Optional[str] = None


@router.post("/api/grow/channel")
def pick_channel(body: ChannelPick):
    if body.channel_id and not channels.get(body.channel_id):
        raise HTTPException(400, "Unknown channel")
    growth.set_studio_channel(body.channel_id)
    return {"ok": True}


# ------------------------------------------------------------------ the playbook (lessons learned)

class Lesson(BaseModel):
    area: str = ""
    lesson: str = Field("", max_length=400)
    active: Optional[bool] = None
    scope: str = "channel"      # "channel" (this channel) or "studio" (every video)


def _cid(scope: str) -> Optional[str]:
    return None if scope == "studio" else growth.studio_channel()


@router.post("/api/playbook")
def add_lesson(body: Lesson):
    try:
        return playbook.add(_cid(body.scope), body.area, body.lesson, "added by you", 0.9, source="creator")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.patch("/api/playbook/{lid}")
def edit_lesson(lid: str, body: Lesson):
    try:
        return playbook.update(_cid(body.scope), lid, lesson=body.lesson or None, active=body.active,
                               area=body.area if body.area in playbook.AREAS else None)
    except KeyError:
        raise HTTPException(404, "Lesson not found")


@router.delete("/api/playbook/{lid}")
def delete_lesson(lid: str, scope: str = "channel"):
    playbook.remove(_cid(scope), lid)
    return {"ok": True}
