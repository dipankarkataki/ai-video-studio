"""Grow: YouTube connection, channel analytics, the growth agents' insights, ideas and the playbook."""
import threading
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.core import logs
from app.studio import channels, growth, playbook, storage, youtube
from app.studio import ideas as story_ideas

router = APIRouter()
log = logs.get("grow")
JOB = {"state": "idle", "message": "", "error": "", "at": 0.0}
_job_lock = threading.Lock()


def _run(name: str, fn) -> dict:
    """One growth job at a time, in the background (sync, analysis), for the active channel profile."""
    profile = growth.studio_channel()
    with _job_lock:
        if JOB["state"] == "running":
            raise HTTPException(409, "BHIM is already working on the analytics - wait a moment")
        JOB.update(state="running", message=name, error="", at=time.time())

    def work():
        try:
            with growth.scope(profile):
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
    say("Saving the history and updating the attention model…")
    _learn()
    say("BHIM is studying your channel: what works, what to make next…")
    growth.analyze()


def _demand_summary() -> dict:
    from app.studio import trends
    d = trends.demand()
    return {"at": d.get("at"), "analysis": d.get("analysis"),
            "genres": {g: {k: v for k, v in s.items()} for g, s in (d.get("genres") or {}).items()},
            "formats": d.get("formats") or {}}


def _learn() -> None:
    """Warehouse + attention model for the profile in scope (never fails a sync)."""
    from app.studio import attention, warehouse
    try:
        warehouse.sync_all()
        attention.model(save=True)
    except Exception as e:  # noqa: BLE001
        log.warning("learning step skipped: %s", e)


@router.get("/api/attention")
def attention_get(genre: str = "", channel_id: str = ""):
    from app.studio import attention
    if genre:
        return attention.cached(genre, channel_id)
    with growth.scope(growth.studio_channel()):
        prof = growth.studio_channel() or ""
        c = growth._read(f"attention-{prof or 'all'}.json", {}) or {}
        return c if c.get("genres") else {"at": None, "genres": attention.model()}


@router.post("/api/attention/recompute")
def attention_recompute():
    return _run("Updating the attention model from your data…", lambda say: _learn())


@router.get("/api/active-channel")
def get_active():
    cid = growth.active()
    return {"channel_id": cid, "name": (channels.get(cid) or {}).get("name")}


class ActiveBody(BaseModel):
    channel_id: Optional[str] = None


@router.post("/api/active-channel")
def set_active(body: ActiveBody):
    """The profile switcher: the whole studio now shows this channel (None = all channels)."""
    if body.channel_id and not channels.get(body.channel_id):
        raise HTTPException(400, "Unknown channel")
    growth.set_active(body.channel_id)
    return get_active()


@router.get("/api/grow")
def overview():
    cid = growth.studio_channel()
    with growth.scope(cid):
        return _overview(cid)


def _overview(cid):
    if not growth.fixes() and growth.insights().get("fixes"):   # fixes from before they were kept: import once
        growth.merge_fixes(growth.insights()["fixes"])
    st = youtube.status()
    linked = growth.yt_for(cid)
    prof = channels.get(cid) if cid else None
    return {"youtube": st, "job": JOB, "insights": growth.insights(), "videos": growth.video_rows() if st["connected"] else [],
            "channel": youtube.data().get("channel") if st["connected"] else None,
            "daily": youtube.data().get("daily", [])[-28:] if st["connected"] else [],
            "report": growth.report_card(), "studio_channel": cid,
            "profile": {"id": cid, "name": (prof or {}).get("name"), "youtube": linked,
                        "needs_link": bool(cid and not linked and youtube.accounts())},
            "channels": [{"id": c["id"], "name": c["name"]} for c in channels.list_all()],
            "playbook": playbook.load(cid)["lessons"], "studio_rules": playbook.load(None)["lessons"],
            "stories": story_ideas.load(cid),
            "fixes": [f for f in growth.fixes() if f["status"] == "open"],
            "demand": _demand_summary(),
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
        why = ("Google blocked this Google account: while your sign-in app is in <b>Testing</b> mode, only the accounts "
               "listed as <b>test users</b> can connect. Add this account in Google Cloud → Google Auth Platform → "
               "<a href='https://console.cloud.google.com/auth/audience' target='_blank'>Audience → Test users</a> "
               "(or click <b>Publish app</b> there), then connect again."
               if error == "access_denied" else f"Google said: {error or 'no sign-in code'}.")
        return HTMLResponse(f"<div style='font:16px system-ui;max-width:640px;margin:60px auto;line-height:1.6'>"
                            f"<h2>YouTube wasn't connected</h2><p>{why}</p><p><a href='/#grow'>← Back to the studio</a></p></div>")
    try:
        youtube.finish(code, state)
    except Exception as e:  # noqa: BLE001
        return HTMLResponse(f"<p>YouTube wasn't connected: {str(e)[:300]}</p><p><a href='/#grow'>Back to the studio</a></p>")
    try:
        _run("Connected - pulling your channel's data…", _sync_and_analyze)
    except HTTPException:
        pass
    return RedirectResponse("/#grow")


class AccountPick(BaseModel):
    channel_id: Optional[str] = None


@router.post("/api/youtube/disconnect")
def disconnect(body: Optional[AccountPick] = None):
    youtube.disconnect((body or AccountPick()).channel_id)
    return {"ok": True}


@router.post("/api/youtube/primary")
def primary(body: AccountPick):
    try:
        youtube.set_primary(body.channel_id or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


class ProfileLink(BaseModel):
    youtube_channel_id: Optional[str] = None


@router.post("/api/channels/{cid}/youtube")
def link_profile(cid: str, body: ProfileLink):
    """A studio channel profile → the YouTube channel its videos upload to."""
    if body.youtube_channel_id and body.youtube_channel_id not in {a["id"] for a in youtube.accounts()}:
        raise HTTPException(400, "That YouTube channel isn't connected")
    try:
        return channels.set_youtube(cid, body.youtube_channel_id)
    except FileNotFoundError:
        raise HTTPException(404, "Channel not found")


# ------------------------------------------------------------------ uploading

class UploadBody(BaseModel):
    privacy: str = "private"                     # private | unlisted | public
    publish_at: Optional[str] = None             # ISO date-time → scheduled (uploaded private, goes public then)
    made_for_kids: Optional[bool] = None
    short: Optional[int] = None                  # upload Short number N instead of the video


@router.get("/api/projects/{slug}/upload")
def upload_target(slug: str):
    from app.studio import uploader
    if not storage.project_dir(slug).exists():
        raise HTTPException(404, "Project not found")
    d = storage.load(slug)
    return {"destination": uploader.destination(d), "accounts": youtube.accounts(), "uploads": d.get("uploads") or {},
            "kids": uploader.genres.has(d["settings"].get("genre", ""), "kids")}


@router.post("/api/projects/{slug}/upload")
def upload(slug: str, body: UploadBody):
    """Upload to the project's YouTube channel. Only ever on the creator's click (never by an agent)."""
    from app import pipeline
    from app.api.deps import _load, _require_idle
    from app.pipeline.jobs import _progress
    from app.studio import uploader
    d = _load(slug)
    _require_idle(d)
    if d.get("stage") != "done":
        raise HTTPException(409, "Approve the final video first")
    if body.privacy not in ("private", "unlisted", "public"):
        raise HTTPException(400, "Privacy must be private, unlisted or public")
    if body.short and not 0 < body.short <= len((d.get("final") or {}).get("shorts") or []):
        raise HTTPException(400, "No such Short")
    dest = uploader.destination(d)
    if not dest:
        raise HTTPException(409, "Choose which YouTube channel this video goes to (Channels page → YouTube channel), "
                                 "or connect exactly one channel on the Grow page")
    if not dest["can_upload"]:
        raise HTTPException(409, f"Reconnect '{dest['title']}' on the Grow page to allow uploading")
    pipeline.submit(slug, "upload", lambda: uploader.upload(
        slug, body.privacy, body.publish_at, body.made_for_kids, body.short,
        progress=lambda done, total, msg: _progress(slug, done, max(1, total), msg)))
    return {"ok": True, "destination": dest["title"]}


# ------------------------------------------------------------------ jobs and links

@router.post("/api/grow/sync")
def sync():
    with growth.scope(growth.studio_channel()):
        ok = youtube.connected()
    if not ok:
        raise HTTPException(400, "Connect this channel's YouTube first (or link the profile to a connected channel)")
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
    growth.set_active(body.channel_id)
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


# ------------------------------------------------------------------ the story scout (unique, researched ideas)

@router.post("/api/stories/discover")
def stories_discover():
    from app.studio import ideas
    return _run("Searching the web for little-known stories…", lambda say: ideas.discover(say))


@router.get("/api/stories/{iid}")
def story(iid: str):
    from app.studio import ideas
    d = ideas.get(iid)
    if not d:
        idea = next((x for x in ideas.load(growth.studio_channel())["ideas"] if x["id"] == iid), None)
        if not idea:
            raise HTTPException(404, "Idea not found")
        return {"id": iid, "state": "new", "idea": idea}
    return d


@router.post("/api/stories/{iid}/research")
def story_research(iid: str):
    from app.studio import ideas
    cid = growth.studio_channel()
    if not any(x["id"] == iid for x in ideas.load(cid)["ideas"]):
        raise HTTPException(404, "Idea not found")
    return ideas.start_deep_dive(iid, cid)


class StoryApprove(BaseModel):
    minutes: Optional[float] = Field(None, ge=0.5, le=120)


@router.post("/api/stories/{iid}/approve")
def story_approve(iid: str, body: StoryApprove):
    from app.studio import ideas
    try:
        with growth.scope(growth.studio_channel()):
            return {"slug": ideas.approve(iid, body.minutes)}
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/api/stories/{iid}/dismiss")
def story_dismiss(iid: str):
    from app.studio import ideas
    cid = growth.studio_channel()
    data = ideas.load(cid)
    data["ideas"] = [x for x in data["ideas"] if x["id"] != iid]
    growth._write(ideas._name(cid), data)
    return {"ok": True}



# ------------------------------------------------------------------ Fix next + the demand map

class FixStatus(BaseModel):
    status: str      # fixed | dismissed | open


@router.post("/api/fixes/{fid}")
def fix_status(fid: str, body: FixStatus):
    if body.status not in ("fixed", "dismissed", "open"):
        raise HTTPException(400, "Unknown status")
    with growth.scope(growth.studio_channel()):
        try:
            return growth.set_fix(fid, body.status)
        except KeyError:
            raise HTTPException(404, "Fix not found")


@router.post("/api/demand/scan")
def demand_scan():
    from app.studio import trends
    return _run("Reading YouTube: what Hindi viewers watch right now…", lambda say: trends.scan(say))


# ------------------------------------------------------------------ how BHIM gets smarter (self-check)

@router.get("/api/selfcheck")
def selfcheck_get():
    from app.studio import selfcheck
    with growth.scope(growth.studio_channel()):
        return {"facts": selfcheck.facts(), "last": selfcheck.last()}


@router.post("/api/selfcheck/run")
def selfcheck_run():
    from app.studio import selfcheck
    return _run("BHIM is checking how to get smarter…", lambda say: selfcheck.coach())
