"""Projects: create, list, open, settings, delete (to the trash), resume; long videos made in parts."""
import time

from fastapi import HTTPException

from app.studio import branding
from app.studio import channels
from app.core import config
from app.studio import genres
from app import pipeline
from app.studio import series
from app.studio import storage
from app.ai import voices
from fastapi import APIRouter
from app.studio import trash
from app.api.deps import _load, _require_idle
from app.api.schemas import NewProject, Settings

router = APIRouter()


@router.get("/api/projects")
def projects():
    return storage.list_projects()


@router.post("/api/projects")
def create(body: NewProject):
    if body.genre not in genres.GENRES:
        raise HTTPException(400, "Unknown genre")
    if not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    g = genres.get(body.genre)
    own = (body.script_text or "").strip()
    if own:  # the length comes from the script itself
        words = len(own.split())
        est = words / g["wpm"] + len(own.split("\n\n")) * 0.02
        if est > series.MAX_TOTAL_MIN:
            raise HTTPException(400, f"Your script is about {est:.0f} minutes ({words} words at this genre's pace). "
                                     f"The longest video is {series.MAX_TOTAL_MIN} minutes - please shorten it.")
        body.duration_min = round(max(0.5, est), 1)
        if body.research is None:
            body.research = False  # your words are used as written - nothing to rewrite from research
    elif not body.duration_min:
        raise HTTPException(400, "Please enter the final video length in minutes")
    do_research = (not g["fiction"]) if body.research is None else body.research
    ch = channels.get(body.channel_id) if body.channel_id else None
    if body.channel_id and not ch:
        raise HTTPException(400, "Unknown channel")
    if body.duration_min > config.MAX_VIDEO_MIN:  # long video: made in parts, one after another, then joined
        base = {"topic": body.topic.strip(), "settings": {
            "language_style": body.language_style, "audience": body.audience, "notes": body.notes, "voice": body.voice,
            "pronunciations": {}, "burn_subtitles": True, "music_volume": 0.18, "title_card": True,
            "intro_mode": "channel" if ch and ch.get("intro") else "default",
            "outro_mode": "channel" if ch and ch.get("outro") else "default",
            "genre": body.genre, "ambience_volume": g["bed"], "channel_id": ch["id"] if ch else None}}
        return {"slug": series.create(base, body.duration_min, own or None, do_research), "series": True}
    slug = storage.unique_slug(body.topic)
    storage.create_project(slug, {
        "topic": body.topic.strip(),
        "stage": "research",
        "settings": {"duration_min": body.duration_min, "language_style": body.language_style,
                     "audience": body.audience, "notes": body.notes, "voice": body.voice,
                     "pronunciations": {}, "burn_subtitles": True, "music_volume": 0.18,
                     "intro_mode": "channel" if ch and ch.get("intro") else "default",
                     "outro_mode": "channel" if ch and ch.get("outro") else "default",
                     "genre": body.genre, "ambience_volume": g["bed"], "channel_id": ch["id"] if ch else None},
        "approvals": {},
        "job": {"state": "idle"},
    })
    if own:
        (storage.project_dir(slug) / "script").mkdir(exist_ok=True)
        (storage.project_dir(slug) / "script" / "source-script.md").write_text(own, encoding="utf-8")
        storage.update(slug, lambda x: x["settings"].__setitem__("own_script", True))
        storage.log(slug, f"Your own script received ({len(own.split())} words, about {body.duration_min} min) - "
                          "saved to script/source-script.md; it is used as written")
    storage.log(slug, (f"Channel: {ch['name']} (its brief, intro/ending and defaults are used)" if ch
                       else "No channel selected - content written for a broad general audience"))
    storage.log(slug, f"Requirements confirmed: genre {g['label']}, duration {body.duration_min} min, "
                      f"style {body.language_style}, voice {body.voice}, audience '{body.audience or 'general'}'")
    if do_research:
        pipeline.submit(slug, "research", lambda: pipeline.run_research(slug))
    else:
        def fn(x):
            x["research"] = {"skipped": True, "reason": "fiction genre" if g["fiction"] else "creator's choice"}
            x.setdefault("approvals", {})["research"] = {"status": "skipped", "at": time.time(),
                                                         "note": "fiction - no factual research needed" if g["fiction"] else "by user"}
        storage.update(slug, fn)
        storage.log(slug, "Research skipped: " + ("original fiction, nothing to fact-check" if g["fiction"] else "creator's choice"))
        pipeline.submit(slug, "script", lambda: pipeline.write_script(slug))
    return {"slug": slug}


@router.get("/api/projects/{slug}")
def get(slug: str):
    d = _load(slug)
    if storage.all_shots(d) and not d.get("cleaned"):
        d["cost"] = pipeline.cost_estimate(d)
    d["branding"] = branding.project_status(d)
    return d


@router.delete("/api/projects/{slug}")
def delete(slug: str):
    d = _load(slug)
    _require_idle(d)
    if d.get("part_of") and storage.project_dir(d["part_of"]["id"]).exists():
        raise HTTPException(409, "This is one part of a long video - delete the whole video from its main project.")
    parts = [p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug")]
    tid = trash.move(slug, parts=parts)  # recoverable for trash.TRASH_DAYS days
    return {"ok": True, "trash_id": tid, "restore_days": trash.TRASH_DAYS}


@router.get("/api/trash")
def trash_list():
    return {"items": trash.items(), "days": trash.TRASH_DAYS}


@router.post("/api/trash/{tid}/restore")
def trash_restore(tid: str):
    try:
        return {"slug": trash.restore(tid)}
    except FileNotFoundError:
        raise HTTPException(404, "Not in the trash")


@router.delete("/api/trash/{tid}")
def trash_purge(tid: str):
    try:
        trash.purge(tid)
    except FileNotFoundError:
        raise HTTPException(404, "Not in the trash")
    return {"ok": True}


@router.patch("/api/projects/{slug}/settings")
def update_settings(slug: str, body: Settings):
    _load(slug)

    vals = body.model_dump(exclude_none=True)
    if "voice" in vals and not voices.is_valid(vals["voice"]):
        raise HTTPException(400, "Unknown voice")
    if vals.get("genre") not in (None, *genres.GENRES):
        raise HTTPException(400, "Unknown genre")
    if "ambience_volume" in vals:
        vals["ambience_volume"] = max(0.0, min(0.8, vals["ambience_volume"]))
    if "title_card" in vals or "title_card_text" in vals:
        cur = _load(slug)["settings"]
        if any(cur.get(k, True if k == "title_card" else "") != vals[k] for k in ("title_card", "title_card_text") if k in vals):
            storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    if "sfx_volume" in vals:
        vals["sfx_volume"] = max(0.0, min(1.5, vals["sfx_volume"]))
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    if "channel_id" in vals:
        ch = channels.get(vals["channel_id"]) if vals["channel_id"] else None
        if vals["channel_id"] and not ch:
            raise HTTPException(400, "Unknown channel")
        vals["channel_id"] = ch["id"] if ch else None   # "" = no channel
        cur = _load(slug)["settings"]
        for k in ("intro", "outro"):  # the channel's intro/ending replace the previous choice
            if f"{k}_mode" in vals:
                continue
            if ch and ch.get(k):
                vals[f"{k}_mode"] = "channel"
            elif cur.get(f"{k}_mode") == "channel":
                vals[f"{k}_mode"] = "default"
    if vals.get("intro_mode") not in (None, "default", "custom", "channel", "none") or \
            vals.get("outro_mode") not in (None, "default", "custom", "channel", "none", "same_as_intro"):
        raise HTTPException(400, "Invalid intro/ending option")

    def fn(d):
        for k, v in vals.items():
            d["settings"][k] = v
    return storage.update(slug, fn)["settings"]


@router.post("/api/projects/{slug}/resume")
def resume(slug: str):
    d = _load(slug)
    _require_idle(d)
    return {"resumed": pipeline.resume(slug)}


@router.post("/api/projects/{slug}/parts/{k}/start")
def start_part(slug: str, k: int):
    d = _load(slug)
    if d.get("kind") != "series":
        raise HTTPException(409, "This video is not made in parts.")
    why = series.can_start(d, k)
    if why:
        raise HTTPException(409, why)
    return {"slug": series.start_part(slug, k)}


@router.post("/api/projects/{slug}/parts/merge")
def merge_parts(slug: str):
    d = _load(slug)
    _require_idle(d)
    if d.get("kind") != "series":
        raise HTTPException(409, "This video is not made in parts.")
    why = series.can_merge(d)
    if why:
        raise HTTPException(409, why)
    pipeline.submit(slug, "complete video", lambda: series.build_complete(slug))
    return {"ok": True}
