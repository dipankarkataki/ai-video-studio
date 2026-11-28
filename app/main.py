"""Hindi Video Studio - FastAPI server. Run: ./run.sh  → http://localhost:8000

Approval gates (nothing expensive runs before the gate before it is approved):
research → script → voice → test image → all images → test video → all clips → review → done
"""
import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import (assistant, branding, channels, config, dialogue, gemini, genres, pipeline, series, sounds,
               storage, titlecard, voices)
from .errors import QuotaExhausted

app = FastAPI(title="BHIM Studio")

LOCAL_HOSTS = {"127.0.0.1", "localhost"}


@app.middleware("http")
async def local_only(request, call_next):
    from fastapi.responses import JSONResponse
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
    if host not in LOCAL_HOSTS:
        return JSONResponse({"detail": "This app only accepts requests from this computer"}, status_code=403)
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD", "OPTIONS"):
        from urllib.parse import urlparse
        if (urlparse(origin).hostname or "") not in LOCAL_HOSTS:
            return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)
    return await call_next(request)


# ---------------------------------------------------------------- startup: resume rules

@app.on_event("startup")
def load_voice_library() -> None:
    voices.refresh_in_background()  # fetches/refreshes Google's voice library weekly


@app.post("/api/voices/refresh")
def refresh_voices():
    try:
        d = voices.refresh(force=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't load the voice library: {str(e)[:200]}")
    return {"voices": len(d["voices"])}


@app.on_event("startup")
def recover_bhim() -> None:
    from .bhim import orchestrator
    orchestrator.recover_on_startup()


@app.on_event("startup")
def recover_interrupted_jobs() -> None:
    """If the server stopped mid-job, mark unfinished work and reconcile the record with the files."""
    for p in storage.list_projects():
        def fn(d):
            if (d.get("job") or {}).get("state") == "running":
                d["job"].update(state="error", message="Interrupted (server restarted). Click Resume.")
                d.setdefault("log", []).append({"at": time.time(), "event": "Server restarted mid-step; marked for resume"})
            d["queue"] = []
            for s in storage.all_shots(d):
                for k in ("image_status", "clip_status"):
                    if s.get(k) == "running":
                        s[k] = "failed"
                        s["error"] = "Interrupted"
            for t in (d.get("test") or {}).values():
                if t.get("status") == "running":
                    t["status"] = "failed"
            if not d.get("cleaned"):
                for change in storage.reconcile(d, d["slug"]):
                    d.setdefault("log", []).append({"at": time.time(), "event": f"Reconciled on startup: {change}"})
        storage.update(p["slug"], fn)


# ---------------------------------------------------------------- models

class NewProject(BaseModel):
    topic: str = Field(min_length=3)
    channel_id: Optional[str] = None
    genre: str = genres.DEFAULT_GENRE
    research: Optional[bool] = None  # None = genre default (facts: yes, fiction: no)
    duration_min: Optional[float] = Field(None, ge=0.5, le=series.MAX_TOTAL_MIN)  # over 30 min → made in parts   # not needed with script_text (measured from it)
    script_text: Optional[str] = Field(None, max_length=300_000)  # the creator's own finished script
    language_style: str = "conversational"
    audience: str = ""
    notes: str = ""
    voice: str = config.DEFAULT_VOICE


class ScriptEdit(BaseModel):
    title_hi: Optional[str] = None
    style_bible: Optional[str] = None
    characters: Optional[List[dict]] = None
    scenes: List[dict]


class Feedback(BaseModel):
    feedback: str = Field(min_length=2)


class Rejection(BaseModel):
    feedback: str = ""
    prompt: Optional[str] = None  # the creator's own edited prompt (optional)


class Settings(BaseModel):
    voice: Optional[str] = None
    pronunciations: Optional[Dict[str, str]] = None
    burn_subtitles: Optional[bool] = None
    music_volume: Optional[float] = None
    genre: Optional[str] = None
    ambience_volume: Optional[float] = None  # background sounds level, 0 = off
    sfx_volume: Optional[float] = None       # sound effects level, 0 = off
    title_card: Optional[bool] = None        # cinematic title over the opening of the story
    title_card_text: Optional[str] = Field(None, max_length=120)  # "" = the script's Hindi title
    channel_id: Optional[str] = None
    intro_mode: Optional[str] = None   # default | custom | channel | none
    outro_mode: Optional[str] = None   # default | custom | none | same_as_intro


class ShotEdit(BaseModel):
    image_prompt_en: Optional[str] = None
    motion_prompt_en: Optional[str] = None


class VoicePreview(BaseModel):
    voice: str
    text: str = "नमस्ते दोस्तों! आज हम एक बहुत ही दिलचस्प विषय के बारे में बात करेंगे।"


# ---------------------------------------------------------------- helpers

def _load(slug: str) -> dict:
    try:
        return storage.load(slug)
    except FileNotFoundError:
        raise HTTPException(404, "Project not found")


def _busy(d: dict) -> bool:
    return (d.get("job") or {}).get("state") == "running" or bool(d.get("queue"))


def _require_idle(d: dict) -> None:
    if _busy(d):
        raise HTTPException(409, "A step is already running for this project - wait for it to finish.")


def _require_stage(d: dict, *stages: str) -> None:
    if d.get("stage") not in stages:
        raise HTTPException(409, f"Not possible at this stage ({d.get('stage')}).")


def _shot(d: dict, shot_id: str) -> dict:
    try:
        return storage.find_shot(d, shot_id)
    except KeyError:
        raise HTTPException(404, "Shot not found")


# ---------------------------------------------------------------- system

@app.get("/api/system")
def system():
    return {
        "gemini_key": bool(config.GEMINI_API_KEY),
        "models": {"text": config.GEMINI_TEXT_MODEL, "tts": config.GEMINI_TTS_MODEL,
                   "image": config.GEMINI_IMAGE_MODEL, "video": config.VEO_MODEL},
        "voices": voices.public(),
        "default_voice": config.DEFAULT_VOICE,
        "can_burn_subtitles": config.CAN_BURN_SUBTITLES,
        "veo_max_seconds": config.VEO_MAX_SECONDS,
        "veo_price_per_second": config.VEO_PRICE_PER_SECOND,
        "stills_mode": config.STILLS_MODE,
        "genres": genres.public(),
        "dialogue": dialogue.public(),
        "max_video_min": config.MAX_VIDEO_MIN, "max_total_min": series.MAX_TOTAL_MIN,
        "freesound": bool(config.FREESOUND_API_KEY),
    }


@app.post("/api/voice-preview")
def voice_preview(body: VoicePreview):
    if not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    out = config.PROJECTS_DIR / "_voice_previews" / f"{body.voice}.wav"
    try:
        gemini.tts(body.text, body.voice, out)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"TTS failed: {e}")
    return {"url": f"/files/_voice_previews/{out.name}?v={int(time.time())}"}


# ---------------------------------------------------------------- projects

@app.get("/api/projects")
def projects():
    return storage.list_projects()


@app.post("/api/projects")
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


@app.get("/api/projects/{slug}")
def get(slug: str):
    d = _load(slug)
    if storage.all_shots(d) and not d.get("cleaned"):
        d["cost"] = pipeline.cost_estimate(d)
    d["branding"] = branding.project_status(d)
    return d


@app.delete("/api/projects/{slug}")
def delete(slug: str):
    d = _load(slug)
    _require_idle(d)
    if d.get("part_of") and storage.project_dir(d["part_of"]["id"]).exists():
        raise HTTPException(409, "This is one part of a long video - delete the whole video from its main project.")
    for p in (d.get("series") or {}).get("parts", []):  # a long video: its parts go too
        if p.get("slug"):
            shutil.rmtree(storage.project_dir(p["slug"]), ignore_errors=True)
    shutil.rmtree(storage.project_dir(slug))
    return {"ok": True}


@app.patch("/api/projects/{slug}/settings")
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


@app.post("/api/projects/{slug}/resume")
def resume(slug: str):
    d = _load(slug)
    _require_idle(d)
    return {"resumed": pipeline.resume(slug)}


# ---------------------------------------------------------------- long video: parts

@app.post("/api/projects/{slug}/parts/{k}/start")
def start_part(slug: str, k: int):
    d = _load(slug)
    if d.get("kind") != "series":
        raise HTTPException(409, "This video is not made in parts.")
    why = series.can_start(d, k)
    if why:
        raise HTTPException(409, why)
    return {"slug": series.start_part(slug, k)}


@app.post("/api/projects/{slug}/parts/merge")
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


# ---------------------------------------------------------------- 1. research

@app.post("/api/projects/{slug}/research/revise")
def revise_research(slug: str, body: Feedback):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "research")
    pipeline.submit(slug, "research", lambda: pipeline.run_research(slug, body.feedback))
    return {"ok": True}


@app.post("/api/projects/{slug}/research/skip")
def skip_research(slug: str):
    d = _load(slug)
    _require_stage(d, "research")
    if _busy(d):  # research is running: stop using it - the script starts as soon as the current web call returns
        if (d.get("job") or {}).get("name") != "research" or "script" in (d.get("queue") or []):
            raise HTTPException(409, "A step is already running for this project - wait for it to finish.")

    def fn(x):
        x["research_skip"] = True
        x["research"] = {"skipped": True}
        x.setdefault("approvals", {})["research"] = {"status": "skipped", "at": time.time(), "note": "by user"}
        x.setdefault("log", []).append({"at": time.time(), "event": "USER SKIPPED research - script facts are not web-verified"})
    storage.update(slug, fn)
    pipeline.submit(slug, "script", lambda: pipeline.write_script(slug))
    return {"ok": True}


@app.post("/api/projects/{slug}/research/approve")
def approve_research(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "research")
    if not (d.get("research") or {}).get("facts"):
        raise HTTPException(409, "No research yet")
    pipeline.approve(slug, "research")
    pipeline.submit(slug, "script", lambda: pipeline.write_script(slug))
    return {"ok": True}


# ---------------------------------------------------------------- 2. script

@app.put("/api/projects/{slug}/script")
def edit_script(slug: str, body: ScriptEdit):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")

    def fn(data):
        sc = data["script"]
        if body.title_hi is not None:
            sc["title_hi"] = body.title_hi
        if body.style_bible is not None:
            sc["style_bible"] = body.style_bible
        if body.characters is not None:
            sc["characters"] = body.characters
        char_ids = [c["id"] for c in sc.get("characters", [])]
        wpm = genres.get(data["settings"].get("genre"))["wpm"]
        scenes = []
        for s in body.scenes:
            item = {"narration_hi": s.get("narration_hi", "").strip(), "visual_en": s.get("visual_en", "").strip(),
                    "characters": [c for c in s.get("characters", []) if c in char_ids],
                    "est_seconds": s.get("est_seconds") or round(len(s.get("narration_hi", "").split()) / 140 * 60, 1),
                    "fact_ids": s.get("fact_ids", []),
                    "space": s.get("space") if s.get("space") in dialogue.SPACES else "none"}
            if s.get("beats") is not None:
                item["beats"] = dialogue.clean(s["beats"], char_ids)
                dialogue.sync(item, wpm)
            if item["narration_hi"]:
                scenes.append(item)
        sc["scenes"] = [{"id": i, **s} for i, s in enumerate(scenes, 1)]
    return storage.update(slug, fn)


@app.post("/api/projects/{slug}/script/revise")
def revise_script(slug: str, body: Feedback):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")
    pipeline.submit(slug, "script", lambda: pipeline.write_script(slug, body.feedback))
    return {"ok": True}


@app.post("/api/projects/{slug}/script/approve")
def approve_script(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")
    if not d.get("script"):
        raise HTTPException(409, "No script yet")
    pdir = storage.project_dir(slug)
    (pdir / "script" / "script-approved.md").write_text(
        pipeline.script_markdown(d["script"], d.get("research")), encoding="utf-8")
    pipeline.approve(slug, "script", f"(draft v{d.get('script_version', 1)} + your edits) → script/script-approved.md")
    pipeline.set_stage(slug, "voice")
    pipeline.submit(slug, "voice", lambda: pipeline.record_voice(slug))
    if d.get("part_of"):  # a long video: the next part starts now (it inherits this part's characters and look)
        series.on_script_approved(slug)
    return {"ok": True}


# ---------------------------------------------------------------- 3. voice

@app.post("/api/projects/{slug}/voice/scene/{scene_id}")
def rerecord_scene(slug: str, scene_id: int):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice", "test_image", "images", "test_video", "clips", "review")
    pipeline.submit(slug, "voice", lambda: pipeline.record_voice(slug, [scene_id]))
    return {"ok": True}


@app.post("/api/projects/{slug}/voice/all")
def rerecord_all(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice", "test_image", "images", "test_video", "clips", "review")
    ids = [sc["id"] for sc in d["script"]["scenes"]]
    pipeline.submit(slug, "voice", lambda: pipeline.record_voice(slug, ids))
    return {"ok": True}


@app.post("/api/projects/{slug}/back-to-script")
def back_to_script(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice")

    def fn(data):
        data["stage"] = "script"
        data.get("approvals", {}).pop("script", None)
        for sc in data["script"]["scenes"]:
            if sc.get("audio"):
                (storage.project_dir(slug) / sc["audio"]).unlink(missing_ok=True)
            for k in ("audio", "audio_v", "audio_duration", "scene_duration", "spoken_text"):
                sc.pop(k, None)
        data.setdefault("log", []).append({"at": time.time(), "event": "USER returned to script; voice-over deleted"})
    storage.update(slug, fn)
    return {"ok": True}


@app.post("/api/projects/{slug}/voice/approve")
def approve_voice(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice")
    if not all(sc.get("audio") for sc in d["script"]["scenes"]):
        raise HTTPException(409, "Some scenes have no voice-over yet")
    pipeline.approve(slug, "voice", f"(voice {d['settings'].get('voice')})")
    pipeline.set_stage(slug, "test_image")
    pipeline.submit(slug, "test image", lambda: pipeline.plan_and_test_image(slug))
    return {"ok": True}


# ---------------------------------------------------------------- 4. test image

@app.post("/api/projects/{slug}/test-image/reject")
def reject_test_image(slug: str, body: Rejection):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "test_image")
    pipeline.delete_rejected(slug, ((d.get("test") or {}).get("image") or {}).get("file"), "test image")
    storage.update(slug, lambda x: x["test"]["image"].update(file=None, status="running"))
    pipeline.submit(slug, "test image", lambda: pipeline.make_test_image(slug, body.feedback, body.prompt))
    return {"ok": True}


@app.post("/api/projects/{slug}/test-image/approve")
def approve_test_image(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "test_image")
    if ((d.get("test") or {}).get("image") or {}).get("status") != "ready":
        raise HTTPException(409, "No test image to approve yet")
    rest = pipeline.approve_test_image(slug)
    pipeline.submit(slug, "images", lambda: pipeline.generate_images(slug, rest))
    return {"count": len(rest)}


# ---------------------------------------------------------------- 5. all images

@app.patch("/api/projects/{slug}/shots/{shot_id}")
def edit_shot(slug: str, shot_id: str, body: ShotEdit):
    d = _load(slug)
    _shot(d, shot_id)

    def fn(x):
        storage.find_shot(x, shot_id).update(body.model_dump(exclude_none=True))
    storage.update(slug, fn)
    return {"ok": True}


@app.post("/api/projects/{slug}/shots/{shot_id}/image/reject")
def reject_image(slug: str, shot_id: str, body: Rejection):
    d = _load(slug)
    _require_stage(d, "images", "clips", "review")
    sh = _shot(d, shot_id)
    if sh.get("image_status") == "running" or sh.get("clip_status") == "running":
        raise HTTPException(409, "This shot is being generated right now")
    pipeline.reject_image_now(slug, shot_id)  # deleted immediately
    pipeline.submit(slug, f"image {shot_id}", lambda: pipeline.regenerate_image(slug, shot_id, body.feedback, body.prompt))
    return {"ok": True}


@app.post("/api/projects/{slug}/images/retry-failed")
def retry_failed_images(slug: str):
    d = _load(slug)
    _require_idle(d)
    ids = pipeline.pending_images(slug)
    pipeline.submit(slug, "images", lambda: pipeline.generate_images(slug, ids))
    return {"count": len(ids)}


@app.post("/api/projects/{slug}/preview")
def preview(slug: str):
    d = _load(slug)
    _require_idle(d)
    if pipeline.pending_images(slug):
        raise HTTPException(409, "All images are needed for the preview")
    pipeline.submit(slug, "preview", lambda: pipeline.assemble(slug, preview=True))
    return {"ok": True}


@app.post("/api/projects/{slug}/images/approve")
def approve_images(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "images")
    missing = pipeline.pending_images(slug)
    if missing:
        raise HTTPException(409, f"These shots have no image yet: {', '.join(missing)}")
    storage.log(slug, "USER APPROVED: all images")
    if config.STILLS_MODE:  # free mode: no AI video - straight to assembly with zoom/pan on each image
        _build_with_stills(slug, d)
        return {"ok": True}
    pipeline.set_stage(slug, "test_video")
    pipeline.submit(slug, "test video", lambda: pipeline.start_test_video(slug))
    return {"ok": True}


def _build_with_stills(slug: str, d: dict) -> None:
    """Skip AI video: delete any unused test video, then assemble with zoom/pan on every image."""
    t = (d.get("test") or {}).get("video") or {}
    pipeline.delete_rejected(slug, t.get("file"), "test video (unused - switched to free stills mode)")

    def fn(x):
        if (x.get("test") or {}).get("video"):
            x["test"]["video"].update(file=None, status="skipped")
        x.setdefault("approvals", {})["test_video"] = {"status": "skipped", "at": time.time(),
                                                       "note": "stills mode (no AI video)"}
        x.setdefault("log", []).append({"at": time.time(), "event": "Stills mode: AI video skipped; images "
                                        "animated with zoom/pan (no cost)"})
        x["stage"] = "clips"
    storage.update(slug, fn)
    pipeline.submit(slug, "assemble", lambda: pipeline.assemble(slug))


@app.post("/api/projects/{slug}/use-stills")
def use_stills(slug: str):
    """For a project already at the test-video/clips step: finish it free with zoom/pan stills."""
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "test_video", "clips")
    if not config.STILLS_MODE:
        raise HTTPException(409, "Set VIDEO_MODE=stills in .env and restart the app first.")
    if pipeline.pending_images(slug):
        raise HTTPException(409, "Some shots have no image yet")
    _build_with_stills(slug, d)
    return {"ok": True}


def _no_paid_video() -> None:
    if config.STILLS_MODE:
        raise HTTPException(409, "Free stills mode is on (VIDEO_MODE=stills) - AI video is disabled. "
                                 "Use 'Build video free' instead, or set VIDEO_MODE=ai to pay for AI clips.")


# ---------------------------------------------------------------- 6. test video

@app.post("/api/projects/{slug}/test-video/reject")
def reject_test_video(slug: str, body: Rejection):
    d = _load(slug)
    _no_paid_video()
    _require_idle(d)
    _require_stage(d, "test_video")
    pipeline.delete_rejected(slug, ((d.get("test") or {}).get("video") or {}).get("file"), "test video")
    storage.update(slug, lambda x: x["test"]["video"].update(file=None, status="running"))
    pipeline.submit(slug, "test video", lambda: pipeline.make_test_video(slug, body.feedback, body.prompt))
    return {"ok": True}


@app.post("/api/projects/{slug}/test-video/approve")
def approve_test_video(slug: str):
    d = _load(slug)
    _no_paid_video()
    _require_idle(d)
    _require_stage(d, "test_video")
    if ((d.get("test") or {}).get("video") or {}).get("status") != "ready":
        raise HTTPException(409, "No test video to approve yet")
    rest = pipeline.approve_test_video(slug)
    pipeline.submit(slug, "videos", lambda: pipeline.generate_clips(slug, rest))
    return {"count": len(rest)}


# ---------------------------------------------------------------- 7. clips

@app.post("/api/projects/{slug}/shots/{shot_id}/clip/reject")
def reject_clip(slug: str, shot_id: str, body: Rejection):
    d = _load(slug)
    _no_paid_video()
    _require_stage(d, "clips", "review")
    sh = _shot(d, shot_id)
    if sh.get("clip_status") == "running":
        raise HTTPException(409, "This clip is being generated right now")
    pipeline.reject_clip_now(slug, shot_id)  # deleted immediately
    pipeline.submit(slug, f"clip {shot_id}", lambda: pipeline.regenerate_clip(slug, shot_id, body.feedback, body.prompt))
    return {"ok": True}


@app.post("/api/projects/{slug}/clips/make-pending")
def make_pending_clips(slug: str):
    d = _load(slug)
    _no_paid_video()
    _require_idle(d)
    _require_stage(d, "clips", "review")
    ids = pipeline.pending_clips(slug)
    pipeline.submit(slug, "videos", lambda: pipeline.generate_clips(slug, ids))
    return {"count": len(ids)}


class CharacterEdit(BaseModel):
    voice: Optional[str] = None
    gender: Optional[str] = None
    age: Optional[str] = None
    personality: Optional[str] = Field(None, max_length=300)
    rerecord: bool = False   # re-record the scenes where this character speaks


@app.patch("/api/projects/{slug}/characters/{cid}")
def edit_character(slug: str, cid: str, body: CharacterEdit):
    d = _load(slug)
    if not any(c["id"] == cid for c in (d.get("script") or {}).get("characters", [])):
        raise HTTPException(404, "Character not found")
    if body.voice and not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    if body.rerecord:
        _require_idle(d)
        if d.get("stage") not in pipeline.EDITABLE_STAGES:
            raise HTTPException(409, "Voices can be re-recorded from the voice step on")

    def fn(x):
        c = next(c for c in x["script"]["characters"] if c["id"] == cid)
        for k, v in body.model_dump(exclude_none=True, exclude={"rerecord"}).items():
            c[k] = v
        if body.voice:
            c["voice_why"] = "chosen by you"
    storage.update(slug, fn)
    ids = dialogue.scenes_with(_load(slug)["script"], cid)
    if body.rerecord and ids:
        pipeline.submit(slug, "voice", lambda: pipeline.record_voice(slug, ids))
    return {"scenes": ids}


@app.post("/api/projects/{slug}/cast")
def recast(slug: str):
    d = _load(slug)
    _require_idle(d)
    pipeline.submit(slug, "casting", lambda: pipeline.cast_characters(slug, only_missing=False))
    return {"ok": True}


class SceneEdit(BaseModel):
    narration_hi: Optional[str] = Field(None, max_length=5000)
    visual_en: Optional[str] = Field(None, max_length=3000)
    redraw_images: bool = False
    beats: Optional[List[dict]] = Field(None, max_length=80)
    space: Optional[str] = None


class NewScene(BaseModel):
    after_id: Optional[int] = None   # None = at the start
    narration_hi: str = Field("", max_length=5000)
    visual_en: str = Field("", max_length=3000)
    beats: Optional[List[dict]] = Field(None, max_length=80)
    space: Optional[str] = None


def _editable(slug: str, scene_id: Optional[int] = None) -> dict:
    d = _load(slug)
    _require_idle(d)
    if d.get("stage") not in pipeline.EDITABLE_STAGES:
        raise HTTPException(409, "Scenes can be changed in the voice, images, clips and review steps "
                                 "(finish the current test step first).")
    if scene_id is not None and not any(s["id"] == scene_id for s in d["script"]["scenes"]):
        raise HTTPException(404, "Scene not found")
    return d


@app.put("/api/projects/{slug}/scenes/{scene_id}")
def change_scene(slug: str, scene_id: int, body: SceneEdit):
    _editable(slug, scene_id)
    if body.narration_hi is not None and not body.narration_hi.strip() and body.beats is None:
        raise HTTPException(400, "The narration can't be empty - remove the scene instead")
    if body.beats is not None and not any(b.get("kind", "line") == "line" and str(b.get("text_hi") or "").strip()
                                          for b in body.beats):
        raise HTTPException(400, "A scene needs at least one spoken line - remove the scene instead")
    pipeline.submit(slug, f"scene {scene_id}", lambda: pipeline.edit_scene(
        slug, scene_id, body.narration_hi, body.visual_en, body.redraw_images, body.beats, body.space))
    return {"ok": True}


@app.delete("/api/projects/{slug}/scenes/{scene_id}")
def remove_scene(slug: str, scene_id: int):
    _editable(slug, scene_id)
    try:
        pipeline.delete_scene(slug, scene_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/projects/{slug}/scenes")
def new_scene(slug: str, body: NewScene):
    _editable(slug, body.after_id)
    text = body.narration_hi.strip() or " ".join(str(b.get("text_hi") or "") for b in body.beats or []).strip()
    if not text:
        raise HTTPException(400, "Write at least one spoken line for the new scene")
    sid = pipeline.add_scene(slug, body.after_id, text, body.visual_en, body.beats, body.space)
    pipeline.submit(slug, f"scene {sid}", lambda: pipeline.fill_new_scene(slug, sid))
    return {"id": sid}


class TitlePreview(BaseModel):
    text: str = Field("", max_length=120)


@app.post("/api/projects/{slug}/title-card/preview")
def title_card_preview(slug: str, body: TitlePreview):
    d = _load(slug)
    if not titlecard.available():
        raise HTTPException(409, "Hindi text can't be drawn on this computer - install FriBiDi: brew install fribidi")
    sc = d.get("script") or {}
    shots = storage.all_shots(d) if sc else []
    bg = next((storage.project_dir(slug) / s["image"].split("?")[0] for s in shots if s.get("image")), None)
    out = titlecard.preview(body.text.strip() or sc.get("title_hi") or d["topic"], sc.get("title_en", ""),
                            d["settings"].get("genre", ""), bg, storage.project_dir(slug) / "work")
    return {"url": f"/files/{slug}/work/{out.name}?v={int(time.time())}",
            "font": titlecard.style(d["settings"].get("genre", ""))["font_name"]}


@app.post("/api/projects/{slug}/assemble")
def assemble(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "clips", "review")
    if pipeline.pending_images(slug):
        raise HTTPException(409, "Some shots have no image yet - wait for them or redraw the failed ones")
    pipeline.submit(slug, "assemble", lambda: pipeline.assemble(slug))
    return {"ok": True}


# ---------------------------------------------------------------- 8. final approval → publish kit + cleanup

@app.post("/api/projects/{slug}/final/approve")
def approve_final(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "review")
    if not d.get("final"):
        raise HTTPException(409, "No review copy yet")
    if d["final"].get("stale"):
        raise HTTPException(409, "The voice-over changed after this review copy was made - click Re-assemble first.")
    pipeline.approve(slug, "final", f"(publish/{d['final']['video'].split('?')[0].split('/')[-1]})")
    pipeline.submit(slug, "finalize", lambda: pipeline.finalize(slug))
    return {"ok": True}


# ---------------------------------------------------------------- Video Assistant (chat panel)

class AssistantUpload(BaseModel):
    name: str
    mime: str
    data: str  # base64 (a data: URL is fine)


class AssistantMessage(BaseModel):
    message: str = ""
    upload_ids: List[str] = []


@app.post("/api/projects/{slug}/assistant/upload")
def assistant_upload(slug: str, body: AssistantUpload):
    _load(slug)
    try:
        return assistant.save_upload(slug, body.name, body.mime, body.data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{slug}/assistant")
def assistant_chat(slug: str, body: AssistantMessage):
    _load(slug)
    if not body.message.strip() and not body.upload_ids:
        raise HTTPException(400, "Type a message or attach a file")
    try:
        return assistant.chat(slug, body.message.strip(), body.upload_ids)
    except QuotaExhausted as e:
        raise HTTPException(429, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _run_proposal(slug: str, p: dict):
    a, args = p["action"], p.get("args", {})
    fb = args.get("feedback") or ""
    runs = {
        "approve_research": lambda: approve_research(slug),
        "revise_research": lambda: revise_research(slug, Feedback(feedback=fb or "Research this topic more thoroughly")),
        "skip_research": lambda: skip_research(slug),
        "revise_script": lambda: revise_script(slug, Feedback(feedback=fb or "Improve the script")),
        "approve_script": lambda: approve_script(slug),
        "back_to_script": lambda: back_to_script(slug),
        "rerecord_scene": lambda: rerecord_scene(slug, int(args["scene_id"])),
        "rerecord_all": lambda: rerecord_all(slug),
        "approve_voice": lambda: approve_voice(slug),
        "reject_test_image": lambda: reject_test_image(slug, Rejection(feedback=fb)),
        "approve_test_image": lambda: approve_test_image(slug),
        "reject_image": lambda: reject_image(slug, args["shot_id"], Rejection(feedback=fb)),
        "retry_failed_images": lambda: retry_failed_images(slug),
        "approve_images": lambda: approve_images(slug),
        "preview": lambda: preview(slug),
        "use_stills": lambda: use_stills(slug),
        "assemble": lambda: assemble(slug),
        "approve_final": lambda: approve_final(slug),
        "resume": lambda: resume(slug),
    }
    if a not in runs:
        raise HTTPException(400, f"Unknown action {a}")
    return runs[a]()


@app.post("/api/projects/{slug}/assistant/proposals/{pid}/{decision}")
def assistant_decide(slug: str, pid: str, decision: str):
    d = _load(slug)
    p = assistant.find_proposal(d, pid)
    if not p:
        raise HTTPException(404, "Proposal not found")
    if p["status"] != "pending":
        raise HTTPException(409, f"Already {p['status']}")
    if decision == "dismiss":
        assistant.mark_proposal(slug, pid, "dismissed")
        return {"ok": True}
    if decision != "confirm":
        raise HTTPException(400, "decision must be confirm or dismiss")
    result = _run_proposal(slug, p)  # the normal endpoint: all stage checks and gates apply
    assistant.mark_proposal(slug, pid, "done")
    storage.log(slug, f"USER CONFIRMED via Video Assistant: {p['label']}"
                + (f" (feedback: {p['args'].get('feedback', '')[:120]})" if p["args"].get("feedback") else ""))
    return {"ok": True, "result": result}


# ---------------------------------------------------------------- background sounds

class SceneSound(BaseModel):
    layers: List[dict]  # [{"id": "builtin:wind", "volume": 0.6}]
    mood: str = ""


@app.get("/api/sounds")
def list_sounds():
    return {"catalog": sounds.catalog(), "library_folder": str(sounds.LIB_DIR)}


@app.post("/api/projects/{slug}/sounds/redesign")
def redesign_sounds(slug: str):
    d = _load(slug)
    _require_idle(d)
    if not d.get("script") or d.get("cleaned"):
        raise HTTPException(409, "Not possible at this stage")

    def job():
        pipeline.design_sound(slug)
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    pipeline.submit(slug, "sounds", job)
    return {"ok": True}


@app.put("/api/projects/{slug}/scenes/{scene_id}/sound")
def set_scene_sound(slug: str, scene_id: int, body: SceneSound):
    _load(slug)
    try:
        pipeline.set_scene_sound(slug, scene_id, body.layers, body.mood)
    except (ValueError, StopIteration) as e:
        raise HTTPException(400, str(e) or "No such scene")
    return {"ok": True}


# ---------------------------------------------------------------- channels

class ChannelBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    handle: str = ""
    about: str = ""
    audience: str = ""
    tone: str = ""
    language_style: str = "conversational"
    genre: str = genres.DEFAULT_GENRE
    voice: str = ""
    duration_min: float = 3
    visual_style: str = ""
    cta: str = ""
    hashtags: str = ""
    avoid: str = ""


class ChannelDraft(BaseModel):
    name: str = Field(min_length=1)
    handle: str = ""
    notes: str = ""


def _ch(cid: str) -> dict:
    c = channels.get(cid)
    if not c:
        raise HTTPException(404, "Channel not found")
    return c


@app.get("/api/channels")
def list_channels():
    return channels.list_all()


@app.post("/api/channels")
def create_channel(body: ChannelBody):
    if body.voice and not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    return channels.save(body.model_dump())


@app.get("/api/channels/{cid}")
def get_channel(cid: str):
    return _ch(cid)


@app.put("/api/channels/{cid}")
def update_channel(cid: str, body: ChannelBody):
    _ch(cid)
    if body.voice and not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    return channels.save(body.model_dump(), cid)


@app.delete("/api/channels/{cid}")
def delete_channel(cid: str):
    _ch(cid)
    channels.delete(cid)
    return {"ok": True}


@app.post("/api/channels/{cid}/media/{kind}")
def channel_media(cid: str, kind: str, file: UploadFile = File(...)):
    _ch(cid)
    try:
        return channels.save_media(cid, kind, file.file, file.filename or "file")
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e)[:200])


@app.delete("/api/channels/{cid}/media/{kind}")
def channel_media_remove(cid: str, kind: str):
    _ch(cid)
    return channels.remove_media(cid, kind)


@app.post("/api/channels/draft")
def draft_channel(body: ChannelDraft):
    try:
        return channels.draft_with_ai(body.name, body.handle, body.notes)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't draft the profile: {str(e)[:200]}")


# ---------------------------------------------------------------- intro & ending videos

def _kind(kind: str) -> str:
    if kind not in branding.KINDS:
        raise HTTPException(404, "Use intro or outro")
    return kind


@app.get("/api/branding")
def get_branding():
    return branding.defaults()


@app.post("/api/branding/{kind}")
def set_default_branding(kind: str, file: UploadFile = File(...)):
    try:
        branding.save(file.file, file.filename or "video.mp4", branding.DEFAULT_DIR, _kind(kind))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return branding.defaults()


@app.delete("/api/branding/{kind}")
def delete_default_branding(kind: str):
    branding.remove_default(_kind(kind))
    return branding.defaults()


@app.post("/api/projects/{slug}/branding/{kind}")
def set_project_branding(slug: str, kind: str, file: UploadFile = File(...), make_default: bool = Form(False)):
    d = _load(slug)
    if d.get("cleaned"):
        raise HTTPException(409, "This project is finished")
    try:
        f = branding.save(file.file, file.filename or "video.mp4", storage.project_dir(slug) / "branding", _kind(kind))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if make_default:
        branding.copy_to_default(f, kind)
    storage.update(slug, lambda x: x["settings"].__setitem__(f"{kind}_mode", "custom"))
    storage.log(slug, f"{'Intro' if kind == 'intro' else 'Ending'} video uploaded: {file.filename}"
                + (" (also saved as the default)" if make_default else ""))
    return branding.project_status(_load(slug))


@app.post("/api/projects/{slug}/branding/{kind}/make-default")
def make_project_branding_default(slug: str, kind: str):
    _load(slug)
    f = branding.project_file(slug, _kind(kind))
    if not f:
        raise HTTPException(404, "No uploaded video for this project")
    branding.copy_to_default(f, kind)
    return branding.defaults()


# ---------------------------------------------------------------- thumbnails

class ThumbText(BaseModel):
    text: str = Field(min_length=1, max_length=120)


@app.post("/api/projects/{slug}/thumbnail-title")
def redo_thumbnail_title(slug: str, body: ThumbText):
    d = _load(slug)
    _require_idle(d)
    if not (storage.project_dir(slug) / "publish" / "thumbnail.jpg").exists():
        raise HTTPException(409, "Thumbnails are made when you approve the final video")
    pipeline.submit(slug, "thumbnail", lambda: pipeline.redo_title_thumbnail(slug, body.text.strip()))
    return {"ok": True}


@app.post("/api/projects/{slug}/social-thumbnails")
def redo_social_thumbnails(slug: str):
    d = _load(slug)
    _require_idle(d)
    if not (storage.project_dir(slug) / "publish" / "thumbnail.jpg").exists():
        raise HTTPException(409, "Thumbnails are made when you approve the final video")
    pipeline.submit(slug, "thumbnail", lambda: pipeline.redo_social(slug))
    return {"ok": True}


# ---------------------------------------------------------------- downloads

def _downloadable(slug: str):
    root = storage.project_dir(slug)
    for f in sorted(root.rglob("*")):
        rel_ = f.relative_to(root)
        if f.is_file() and not f.is_symlink() and not any(part.startswith(".") for part in rel_.parts) \
                and rel_.parts[0] != "work" and not f.name.endswith(".tmp"):
            yield f, rel_


@app.get("/api/projects/{slug}/files")
def list_files(slug: str):
    _load(slug)
    groups: Dict[str, list] = {}
    for f, rel_ in _downloadable(slug):
        folder = rel_.parts[0] if len(rel_.parts) > 1 else "project"
        groups.setdefault(folder, []).append({"path": str(rel_), "name": f.name, "size": f.stat().st_size})
    return groups


@app.get("/api/projects/{slug}/download.zip")
def download_zip(slug: str, background: BackgroundTasks, folder: Optional[str] = None):
    import tempfile
    import zipfile
    _load(slug)
    tmp = Path(tempfile.mkstemp(suffix=".zip")[1])
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f, rel_ in _downloadable(slug):
            if folder and (rel_.parts[0] if len(rel_.parts) > 1 else "project") != folder:
                continue
            # videos/images are already compressed - store them as-is (much faster)
            ctype = zipfile.ZIP_STORED if f.suffix.lower() in (".mp4", ".mov", ".png", ".jpg", ".wav", ".mp3") else zipfile.ZIP_DEFLATED
            z.write(f, f"{slug}/{rel_}", compress_type=ctype)
    background.add_task(tmp.unlink, missing_ok=True)
    return FileResponse(tmp, media_type="application/zip",
                        filename=f"{slug}{'-' + folder if folder else ''}.zip")


# ---------------------------------------------------------------- BHIM Studio (studio manager + agents)

from .bhim import agents as bhim_agents  # noqa: E402
from .bhim import orchestrator as bhim  # noqa: E402
from .bhim import store as bstore  # noqa: E402
from .bhim import tools as btools  # noqa: E402


class BhimMessage(BaseModel):
    text: str = Field(min_length=1, max_length=500_000)   # long scripts are also saved as a file in the chat
    files: List[str] = []


def _bs(sid: str) -> dict:
    try:
        return bstore.load(sid)
    except FileNotFoundError:
        raise HTTPException(404, "Chat not found")


@app.get("/api/bhim/sessions")
def bhim_sessions():
    return bstore.list_sessions()


@app.post("/api/bhim/sessions")
def bhim_new_session():
    return bstore.new_session()


@app.get("/api/bhim/sessions/{sid}")
def bhim_session(sid: str):
    return _bs(sid)


@app.delete("/api/bhim/sessions/{sid}")
def bhim_delete_session(sid: str):
    d = _bs(sid)
    if bhim.busy(d):
        raise HTTPException(409, "BHIM is still working on this chat - stop it first")
    shutil.rmtree(bstore.sdir(sid))
    return {"ok": True}


@app.post("/api/bhim/sessions/{sid}/messages")
def bhim_message(sid: str, body: BhimMessage):
    _bs(sid)
    if not config.GEMINI_API_KEY:
        raise HTTPException(400, "Add GEMINI_API_KEY to .env first")
    return bhim.post_message(sid, body.text.strip(), body.files)


@app.post("/api/bhim/sessions/{sid}/upload")
def bhim_upload(sid: str, file: UploadFile = File(...)):
    _bs(sid)
    dst = bstore.unique_path(sid, file.filename or "upload")
    size = 0
    with dst.open("wb") as f:
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > 500 * 1024 * 1024:
                f.close()
                dst.unlink()
                raise HTTPException(400, "File is larger than 500 MB")
            f.write(chunk)
    return bstore.register_file(sid, dst, "user", "uploaded by you")


@app.post("/api/bhim/sessions/{sid}/cancel")
def bhim_cancel(sid: str):
    _bs(sid)
    bhim.cancel(sid)
    return {"ok": True}


@app.get("/api/bhim/sessions/{sid}/download.zip")
def bhim_zip(sid: str, background: BackgroundTasks):
    import tempfile
    import zipfile
    d = _bs(sid)
    tmp = Path(tempfile.mkstemp(suffix=".zip")[1])
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in d["files"]:
            src = bstore.fdir(sid) / f["path"]
            if btools.sandbox.inside(bstore.fdir(sid), src):
                z.write(src, f["path"])
    background.add_task(tmp.unlink, missing_ok=True)
    return FileResponse(tmp, media_type="application/zip", filename=f"bhim-{d['title'][:40]}.zip")


@app.get("/api/bhim/agents")
def bhim_agent_list():
    return [{"id": k, "name": v["name"], "emoji": v["emoji"], "about": bhim.AGENT_CAPS.get(k, ""),
             "tools": v["tools"] + v.get("extra", [])} for k, v in bhim_agents.AGENTS.items()]


@app.get("/api/bhim/tools")
def bhim_tool_list():
    return btools.tool_list()


@app.get("/api/bhim/packages")
def bhim_packages():
    from .bhim import packages
    return {"installed": packages.installed(), "vetted": packages.VETTED}


@app.post("/api/bhim/sessions/{sid}/approvals/{aid}/{decision}")
def bhim_approval(sid: str, aid: str, decision: str):
    from .bhim import packages
    _bs(sid)
    if decision not in ("approve", "decline"):
        raise HTTPException(400, "decision must be approve or decline")
    try:
        return packages.decide(sid, aid, decision == "approve")
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.delete("/api/bhim/tools/{name}")
def bhim_remove_tool(name: str):
    t = btools.REGISTRY.get(name)
    if not t or not t.dynamic:
        raise HTTPException(400, "Only tools created by the Tools Manager can be removed")
    btools.REGISTRY.pop(name)
    shutil.rmtree(btools.TOOLS_DIR / name, ignore_errors=True)
    return {"ok": True}


# ---------------------------------------------------------------- files + UI

app.mount("/files", StaticFiles(directory=str(config.PROJECTS_DIR)), name="files")
app.mount("/channel-files", StaticFiles(directory=str(channels.DIR)), name="channel-files")
app.mount("/bhim-files", StaticFiles(directory=str(bstore.SESSIONS)), name="bhim-files")
branding.DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/assets/branding", StaticFiles(directory=str(branding.DEFAULT_DIR)), name="branding")
app.mount("/fonts", StaticFiles(directory=str(config.FONTS_DIR)), name="fonts")
app.mount("/static", StaticFiles(directory=str(config.ROOT / "static")), name="static")


@app.get("/")
def index():
    return FileResponse(config.ROOT / "static" / "index.html")
