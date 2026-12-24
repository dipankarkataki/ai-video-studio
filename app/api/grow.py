"""Grow: YouTube connection, channel analytics, the growth agents' insights, ideas and the playbook."""
import time
from html import escape
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.studio import genres
from app.media import frame
from app.intelligence import advisor, autopsy, calibration, evidence, knowledge, models, planner, retrieval, topics
from app.core import logs, tasks
from app.db.autonomy import AutonomyStore
from app.studio import channels, growth, playbook, storage, youtube
from app.studio import ideas as story_ideas

router = APIRouter()
log = logs.get("grow")
GROW_AGENTS = ("sync", "analyze", "stories", "demand", "selfcheck", "attention", "autopilot", "story")


@router.get("/api/grow/upgrades")
def upgrade_proposals():
    from app.core import provider_health

    rows = [r for r in AutonomyStore().list("upgrade_proposals") if r["source"] in ("doctor", "operator")]
    return {"providers": provider_health.status(), "proposals": [
        {**{k: row[k] for k in ("id", "source", "category", "title", "status", "branch_name", "updated_at")},
         "gates": [{k: gate[k] for k in ("gate", "ok", "exit_code")}
                   for gate in (row["eval_json"] or {}).get("gates", [])]}
        for row in rows]}


@router.get("/api/grow/forecast")
def impact_forecast(title: str = "", short: bool = False):
    from app.intelligence.predictor import ImpactPredictor

    cid = growth.studio_channel()
    channel = growth.yt_for(cid)
    return ImpactPredictor().predict(channel or cid or "", {"title": title[:100], "format": "short" if short else "long"})


@router.get("/api/grow/experiments")
def growth_experiments():
    channel = growth.yt_for(growth.studio_channel())
    rows = AutonomyStore().list("experiments", channel_id=channel) if channel else []
    return [{"id": r["id"], "name": r["name"], "treatment_type": r["treatment_type"], "status": r["status"],
             "evaluation": (r["result_json"] or {}).get("evaluation"),
             "exposures": [{k: x[k] for k in ("at", "status")} for x in (r["result_json"] or {}).get("exposures", [])]}
            for r in rows]


@router.get("/api/grow/learning")
def learning_status():
    from app.intelligence.self_learn import SelfLearningController

    channel = growth.yt_for(growth.studio_channel())
    learner = SelfLearningController()
    rows = learner.status(channel) if channel else []
    return {"enabled": learner.enabled(), "trials": [{k: row[k] for k in ("id", "title", "category", "status", "updated_at")}
                                                      for row in rows]}


def _run(kind: str) -> dict:
    """Start (or join) a studio agent for the active channel profile - defined once in app/studio/hub.py."""
    from app.studio import hub
    try:
        return {"ok": True, "task": hub.start(kind, growth.studio_channel())}
    except hub.NotConnected as e:
        raise HTTPException(400, str(e))


def _job_view(cid) -> dict:
    """The Grow page's activity: every agent task for this profile (and studio-wide ones), plus a summary."""
    rows = [t for t in tasks.listing(cid, GROW_AGENTS)][:12]
    active = [t for t in rows if t["state"] in tasks.ACTIVE]
    recent_err = next((t for t in rows if t["state"] == "error" and time.time() - (t["finished"] or 0) < 900), None)
    if active:
        return {"state": "running", "message": " · ".join(f"{t['title']}: {t['message']}" for t in active[:3]),
                "error": "", "tasks": rows}
    if recent_err:
        return {"state": "error", "message": "", "error": f"{recent_err['title']}: {recent_err['error']}", "tasks": rows}
    return {"state": "idle", "message": "", "error": "", "tasks": rows}


def _demand_summary() -> dict:
    from app.studio import trends
    d = trends.demand()
    return {"at": d.get("at"), "analysis": d.get("analysis"),
            "genres": {g: {k: v for k, v in s.items()} for g, s in (d.get("genres") or {}).items()},
            "formats": d.get("formats") or {}}


@router.get("/api/attention")
def attention_get(genre: str = "", channel_id: str = "", shape: str = ""):
    """The timing model for one video shape (default: what the channel makes now)."""
    from app.studio import attention
    if genre:
        shape = shape if shape in frame.ORIENTATIONS else channels.orientation(channel_id or growth.active())
        return attention.cached(genre, channel_id, shape)
    with growth.scope(growth.studio_channel()):
        prof = growth.studio_channel() or ""
        shape = shape if shape in frame.ORIENTATIONS else channels.orientation(prof or None)
        c = growth._read(f"attention-{prof or 'all'}.json", {}) or {}
        got = c.get("vertical" if shape == frame.VERTICAL else "genres")
        if not got:
            got = {g["id"]: attention.compute(g["id"], shape) for g in genres.public()}
        return {"at": c.get("at"), "shape": shape, "genres": got}


@router.post("/api/attention/recompute")
def attention_recompute():
    return _run("attention")


@router.get("/api/active-channel")
def get_active():
    cid = growth.active()
    return {"channel_id": cid, "name": (channels.get(cid) or {}).get("name")}


class ActiveBody(BaseModel):
    channel_id: Optional[str] = None


def _remember(request: Request, response: Response, cid: Optional[str]) -> None:
    """The choice belongs to this browser (a cookie), so another browser or a private window keeps its own channel.
    The saved default only decides what a browser that has not chosen yet starts with."""
    growth.set_active(cid)
    response.set_cookie(growth.COOKIE, cid or "all", max_age=365 * 86400, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https", path="/")
    growth._browser.set(cid or "")


@router.post("/api/active-channel")
def set_active(body: ActiveBody, request: Request, response: Response):
    """The profile switcher: this browser now shows this channel (None = all channels)."""
    if body.channel_id and not channels.get(body.channel_id):
        raise HTTPException(400, "Unknown channel")
    _remember(request, response, body.channel_id)
    return get_active()


def _reviews() -> dict:
    n = len(growth.due_reviews())
    return {"due": n, "usd_at_most": growth.review_estimate(n)}


@router.get("/api/grow")
def overview():
    cid = growth.studio_channel()
    with growth.scope(cid):
        return _overview(cid)


def _scored_stories(cid) -> dict:
    """The found stories with their opportunity score, best first (counted now, nothing stored)."""
    data = story_ideas.load(cid)
    return {**data, "ideas": topics.scored(data.get("ideas") or [], cid)}


def _overview(cid):
    if not growth.fixes() and growth.insights().get("fixes"):   # fixes from before they were kept: import once
        growth.merge_fixes(growth.insights()["fixes"])
    st = youtube.status()
    linked = growth.yt_for(cid)
    prof = channels.get(cid) if cid else None
    return {"youtube": st, "job": _job_view(cid), "insights": growth.insights(), "videos": growth.video_rows() if st["connected"] else [],
            "channel": youtube.data().get("channel") if st["connected"] else None,
            "daily": youtube.data().get("daily", [])[-28:] if st["connected"] else [],
            "report": growth.report_card(), "studio_channel": cid,
            "suggestions": growth.link_suggestions() if st["connected"] else [],
            "reviews": _reviews(),
            "profile": {"id": cid, "name": (prof or {}).get("name"), "youtube": linked,
                        "needs_link": bool(cid and not linked and youtube.accounts())},
            "channels": [{"id": c["id"], "name": c["name"]} for c in channels.list_all()],
            "playbook": playbook.load(cid)["lessons"], "studio_rules": playbook.load(None)["lessons"],
            "lesson_use": _lesson_use(cid),
            "stories": _scored_stories(cid),
            "evidence": evidence.by_genre(cid),
            "fixes": [{**f, "plan": _plan_flags(f)} for f in growth.fixes() if f["status"] == "open"],
            "fixed_recent": [f for f in growth.fixes() if f["status"] == "fixed" and f.get("applied")][:8],
            "demand": _demand_summary(),
            "competitors": youtube.competitors(), "tracking": youtube.competitor_tracking(), "market": youtube.data().get("market", [])[:12] if st["connected"] else []}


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
def connect(request: Request, channel: str = ""):
    host = request.url.hostname
    if host not in ("127.0.0.1", "localhost"):
        raise HTTPException(400, "Open the studio at http://127.0.0.1 to connect YouTube")
    redirect = f"http://{host}:{request.url.port or 80}/api/youtube/callback"
    try:
        return RedirectResponse(youtube.auth_url(redirect, channel or None))
    except youtube.NotConnected as e:
        raise HTTPException(400, str(e))


@router.get("/api/youtube/callback")
def callback(code: str = "", state: str = "", error: str = ""):
    if error or not code:
        why = ("The sign-in was cancelled or Google blocked this account. A <b>Personal</b> OAuth client only works for "
               "the Google login that created it: on the Grow page choose <b>Add a channel</b> and paste a client made "
               "while signed in as this login."
               if error == "access_denied" else f"Google said: {escape(error or 'no sign-in code')}.")
        return HTMLResponse(f"<div style='font:16px system-ui;max-width:640px;margin:60px auto;line-height:1.6'>"
                            f"<h2>YouTube wasn't connected</h2><p>{why}</p><p><a href='/#grow'>← Back to the studio</a></p></div>")
    try:
        youtube.finish(code, state)
    except Exception as e:  # noqa: BLE001
        return HTMLResponse(f"<p>YouTube wasn't connected: {escape(str(e)[:300])}</p><p><a href='/#grow'>Back to the studio</a></p>")
    try:
        _run("sync")
    except HTTPException:            # this profile isn't linked to the new channel yet: the page says how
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
    resume: bool = False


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
    from app.studio import uploader
    d = _load(slug)
    _require_idle(d)
    if d.get("stage") != "done":
        raise HTTPException(409, "Approve the final video first")
    if body.privacy not in ("private", "unlisted", "public"):
        raise HTTPException(400, "Privacy must be private, unlisted or public")
    if body.short and not 0 < body.short <= len((d.get("final") or {}).get("shorts") or []):
        raise HTTPException(400, "No such Short")
    privacy, publish_at, kids = body.privacy, body.publish_at, body.made_for_kids
    if body.resume:
        key = f"short-{body.short}" if body.short else "video"
        record = (d.get("uploads") or {}).get(key) or {}
        if not record.get("session"):
            raise HTTPException(409, "There is no interrupted upload to continue")
        status = record.get("status") or {}
        privacy = status.get("privacyStatus", "private")
        publish_at = status.get("publishAt")
        kids = status.get("selfDeclaredMadeForKids")
    dest = uploader.destination(d)
    if not dest:
        raise HTTPException(409, "Choose which YouTube channel this video goes to (Channels page → YouTube channel), "
                                 "or connect exactly one channel on the Grow page")
    if not dest["can_upload"]:
        raise HTTPException(409, f"Reconnect '{dest['title']}' on the Grow page to allow uploading")
    final = d.get("final") or {}
    video = final["shorts"][body.short - 1].get("file") if body.short else final.get("video")
    if not video:
        raise HTTPException(409, "The approved video is no longer ready to upload")
    pipeline.submit(slug, "upload", pipeline.Call("app.studio.uploader:run_upload",
                    slug, privacy, publish_at, kids, body.short,
                    expected_channel=dest["id"], expected_video=video))
    return {"ok": True, "destination": dest["title"]}


# ------------------------------------------------------------------ jobs and links

@router.post("/api/grow/sync")
def sync():
    return _run("sync")


@router.post("/api/grow/analyze")
def analyze():
    """Without YouTube it still works: trends + playbook + best practice → what to make next."""
    return _run("analyze")    # joins a running sync (it already ends with the analysis)


class LinkBody(BaseModel):
    slug: str
    video_id: Optional[str] = None
    reject: bool = False          # "not this video": stop suggesting it


class ReviewBody(BaseModel):
    count: int = Field(ge=1, le=200)     # how many the creator was shown, with their cost


@router.post("/api/grow/link")
def link(body: LinkBody):
    if not storage.project_dir(body.slug).exists():
        raise HTTPException(404, "Project not found")
    if body.reject and body.video_id:
        growth.reject_link(body.slug, body.video_id)
        return {"ok": True}
    try:
        growth.link(body.slug, body.video_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    with growth.scope(growth.studio_channel()):
        from app.studio import warehouse
        try:
            warehouse.backfill_links()          # free: fill what the link tells us (database on)
        except Exception as e:  # noqa: BLE001
            log.warning("warehouse after linking: %s", e)
    return {"ok": True}


@router.post("/api/grow/reviews")
def run_reviews(body: ReviewBody):
    """Compare prediction and result for the due videos - paid, so only from this button."""
    cid = growth.studio_channel()

    def work(say):
        with growth.scope(cid):
            return growth.run_reviews(body.count, say)
    tasks.submit("reviews", "Compare predictions with results", work, key=f"reviews:{cid or 'all'}", link="#grow")
    return {"ok": True}


class Competitors(BaseModel):
    handles: list = Field(default_factory=list)


@router.post("/api/grow/competitors")
def set_competitors(body: Competitors):
    return {"handles": youtube.set_competitors([str(h) for h in body.handles][:10])}


class ChannelPick(BaseModel):
    channel_id: Optional[str] = None


@router.post("/api/grow/channel")
def pick_channel(body: ChannelPick, request: Request, response: Response):
    if body.channel_id and not channels.get(body.channel_id):
        raise HTTPException(400, "Unknown channel")
    _remember(request, response, body.channel_id)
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
    return _run("stories")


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


def _lesson_use(cid) -> dict:
    """Which lessons reach the AI (id → "used") and which wait, with the reason (id → why)."""
    sel = playbook.selection(cid, channels.orientation(cid))
    return {**{x["id"]: "used" for x in sel["used"]}, **{x["id"]: x["why"] for x in sel["left_out"]}}


def _plan_flags(f: dict) -> dict:
    p = growth.fix_plan(f)
    return {"auto_fixable": p["auto_fixable"], "needs_code": p["needs_code"], "rules": len(p["rules"]),
            "settings": len(p["settings"])}


@router.get("/api/fixes/{fid}/plan")
def fix_plan(fid: str):
    """Exactly what Fix will do (rules, settings with their current values, manual steps, the Claude Code brief)."""
    with growth.scope(growth.studio_channel()):
        try:
            return growth.fix_plan(growth._find_fix(fid))
        except KeyError:
            raise HTTPException(404, "Fix not found - rescan")


class FixApply(BaseModel):
    rules: bool = True
    settings: bool = True


@router.post("/api/fixes/{fid}/apply")
def fix_apply(fid: str, body: FixApply):
    with growth.scope(growth.studio_channel()):
        try:
            return growth.apply_fix(fid, rules=body.rules, settings=body.settings)
        except KeyError:
            raise HTTPException(404, "Fix not found - rescan")
        except ValueError as e:
            raise HTTPException(409, str(e))


@router.post("/api/fixes/{fid}/undo")
def fix_undo(fid: str):
    with growth.scope(growth.studio_channel()):
        try:
            return growth.undo_fix(fid)
        except KeyError:
            raise HTTPException(404, "Fix not found")


@router.post("/api/health/{kind}/{i}/fix")
def health_fix(kind: str, i: int):
    """The fix for a Channel health point (the linked one, the closest open one, or a new rule)."""
    if kind not in ("w", "n"):
        raise HTTPException(400, "Unknown point")
    with growth.scope(growth.studio_channel()):
        try:
            f = growth.health_fix(kind, i)
        except KeyError:
            raise HTTPException(404, "That point is gone - rescan")
        return {**f, "plan": growth.fix_plan(f)}


@router.post("/api/grow/rescan")
def rescan():
    """Fresh data and a fresh analysis: Fix next and Channel health are rebuilt (sync first when YouTube is linked)."""
    with growth.scope(growth.studio_channel()):
        ok = youtube.connected()
    if ok:
        return _run("sync")
    return analyze()


@router.post("/api/demand/scan")
def demand_scan():
    return _run("demand")


# ------------------------------------------------------------------ how BHIM gets smarter (self-check)

@router.get("/api/selfcheck")
def selfcheck_get():
    from app.studio import selfcheck
    with growth.scope(growth.studio_channel()):
        return {"facts": selfcheck.facts(), "last": selfcheck.last()}


@router.post("/api/selfcheck/run")
def selfcheck_run():
    return _run("selfcheck")


class Plan(BaseModel):
    date: Optional[str] = Field(None, max_length=10)
    title: Optional[str] = Field(None, max_length=200)
    genre: Optional[str] = Field(None, max_length=40)
    minutes: Optional[float] = None
    note: Optional[str] = Field(None, max_length=600)
    slug: Optional[str] = Field(None, max_length=120, pattern=r"^$|^[\w\-]+$")


class Suggest(BaseModel):
    count: int = Field(4, ge=1, le=12)
    every_days: int = Field(7, ge=1, le=60)


class Question(BaseModel):
    question: str = Field(max_length=600)
    earlier: str = Field("", max_length=600)


def _plan(action):
    try:
        return action()
    except ValueError as e:
        raise HTTPException(422, str(e))
    except KeyError:
        raise HTTPException(404, "No such entry")


@router.get("/api/calendar")
def calendar():
    return {"entries": planner.view(growth.active())}


@router.post("/api/calendar")
def plan_add(body: Plan):
    _plan(lambda: planner.add(growth.active(), body.model_dump(exclude_none=True)))
    return calendar()


@router.post("/api/calendar/suggest")
def plan_suggest(body: Suggest):
    added = _plan(lambda: planner.suggest(growth.active(), body.count, body.every_days))
    return {**calendar(), "added": len(added)}


@router.patch("/api/calendar/{eid}")
def plan_update(eid: str, body: Plan):
    _plan(lambda: planner.update(growth.active(), eid, body.model_dump(exclude_none=True)))
    return calendar()


@router.delete("/api/calendar/{eid}")
def plan_remove(eid: str):
    _plan(lambda: planner.remove(growth.active(), eid))
    return calendar()


@router.post("/api/strategy/ask")
def strategy_ask(body: Question):
    """One AI call per question, only when you ask; none if nothing stored is about it."""
    try:
        return advisor.ask(body.question, growth.active(), body.earlier)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # noqa: BLE001 - say why instead of a blank failure
        raise HTTPException(502, f"The question could not be answered: {str(e)[:200]}")


@router.get("/api/calibration")
def prediction_calibration(channel: str = "", shape: str = ""):
    """Predictions against results, and whether the ranking model is in use. Counted in code, per video shape
    (default: the shape the channel makes now)."""
    cid = channel or growth.active()
    shape = shape if shape in frame.ORIENTATIONS else calibration.shape_to_show(cid, channels.orientation(cid))
    got = calibration.report(cid, shape)
    calibration.raise_concern(got)
    return {**got, "model": models.report(cid, shape)}


@router.get("/api/knowledge/search")
def knowledge_search(q: str = "", k: int = 5):
    return retrieval.search(q[:200], max(1, min(k, 20)), growth.active())


@router.get("/api/production")
def production_learning():
    """How finished videos were made and how they did. Counted from what the studio holds; no AI."""
    from app.intelligence import production
    return production.report(growth.active())


@router.get("/api/autopsy/{video_id}")
def video_autopsy(video_id: str):
    """One published video against your others, every claim with its number. No AI."""
    with growth.scope(growth.studio_channel()):
        try:
            return autopsy.build(video_id)
        except KeyError:
            raise HTTPException(404, "YouTube data has no such video - sync first")


@router.get("/api/guidance")
def youtube_guidance():
    """The official YouTube points the studio relies on, with their pages and the day they were read."""
    return {"items": knowledge.guidance(), "review_days": knowledge.REVIEW_DAYS}
