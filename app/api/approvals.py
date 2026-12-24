"""The approval steps: research → script → voice → test image → images → test video → clips → final."""
import json
import time
from typing import Optional

from pydantic import BaseModel, Field

from fastapi import HTTPException

from app.core import config, costs
from app.studio import assets
from app.studio import takes
from app.studio import dialogue
from app.studio import part_labels
from app.studio import genres
from app.studio import lessons
from app import pipeline
from app.pipeline import jobs
from app.studio import series
from app.studio import storage
from app.studio import narrator
from app.studio import talking
from fastapi import APIRouter
from app.api.deps import _busy, _load, _require_idle, _require_stage, _shot, _confirm_replace
from app.api.schemas import Feedback, NarratorClips, Rejection, ScriptEdit, ShotEdit, TalkClip, TalkUse

router = APIRouter()


def _require_no_batch(d: dict) -> None:
    """Nothing is thrown away while its replacement would have to wait for, or double, an outstanding batch."""
    if d.get("image_batch"):
        raise HTTPException(409, "An economy batch is still outstanding for this video. Collect it first (Resume), or "
                                 "choose Draw now.")


def _picture_hold() -> float:
    return costs.bound(config.GEMINI_IMAGE_MODEL)[0]


def _clip_hold() -> float:
    return 8 * config.VEO_PRICE_PER_SECOND


@router.post("/api/projects/{slug}/research/revise")
def revise_research(slug: str, body: Feedback):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "research")
    pipeline.submit(slug, "research", pipeline.Call("run_research", slug, body.feedback))
    return {"ok": True}


@router.post("/api/projects/{slug}/research/skip")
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
    pipeline.submit(slug, "script", pipeline.Call("write_script", slug))
    return {"ok": True}


@router.post("/api/projects/{slug}/research/approve")
def approve_research(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "research")
    if not (d.get("research") or {}).get("facts"):
        raise HTTPException(409, "No research yet")
    pipeline.approve(slug, "research")
    pipeline.submit(slug, "script", pipeline.Call("write_script", slug))
    return {"ok": True}


def _reviewed_text(sc: dict) -> str:
    """What the script check read: saving a script with none of this changed keeps its review."""
    keys = ("id", "narration_hi", "visual_en", "characters", "fact_ids", "space", "beats")
    return json.dumps([sc.get("title_hi"), sc.get("style_bible"), sc.get("characters"),
                       [[s.get(k) for k in keys] for s in sc.get("scenes", [])]], sort_keys=True, default=str)


@router.put("/api/projects/{slug}/script")
def edit_script(slug: str, body: ScriptEdit):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")

    def fn(data):
        sc = data["script"]
        before = _reviewed_text(sc)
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
        if _reviewed_text(sc) != before:
            data.pop("review", None)
    return storage.update(slug, fn)


@router.post("/api/projects/{slug}/script/revise")
def revise_script(slug: str, body: Feedback):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")
    ids = sorted({i for i in body.scenes if any(sc["id"] == i for sc in (d.get("script") or {}).get("scenes", []))})
    lessons.from_redo("script", slug, body.feedback)
    pipeline.submit(slug, "script", pipeline.Call("write_script", slug, body.feedback, ids or None))
    return {"ok": True}


@router.post("/api/projects/{slug}/script/approve")
def approve_script(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")
    if not d.get("script"):
        raise HTTPException(409, "No script yet")
    if part_labels.problem(d):
        raise HTTPException(409, part_labels.problem(d))
    d["script"]["title_hi"] = part_labels.title(d, d["script"].get("title_hi", ""))    # drafts written or edited without it
    storage.update(slug, lambda x: x["script"].update(title_hi=d["script"]["title_hi"]))
    pdir = storage.project_dir(slug)
    (pdir / "script" / "script-approved.md").write_text(
        pipeline.script_markdown(d["script"], d.get("research")), encoding="utf-8")
    pipeline.approve(slug, "script", f"(draft v{d.get('script_version', 1)} + your edits) → script/script-approved.md")
    pipeline.set_stage(slug, "voice")
    pipeline.submit(slug, "voice", pipeline.Call("record_voice", slug))
    if d.get("part_of"):  # a long video: the next part starts now (it inherits this part's characters and look)
        series.on_script_approved(slug)
    return {"ok": True}


@router.post("/api/projects/{slug}/voice/scene/{scene_id}")
def rerecord_scene(slug: str, scene_id: int):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice", "test_image", "images", "test_video", "clips", "review")
    takes.require(slug, [takes.scene_voice(scene_id)], f"Re-record scene {scene_id}")
    pipeline.submit(slug, "voice", pipeline.Call("record_voice", slug, [scene_id], fresh=True))  # new takes
    return {"ok": True}


@router.post("/api/projects/{slug}/voice/all")
def rerecord_all(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice", "test_image", "images", "test_video", "clips", "review")
    held = assets.locks(slug)
    ids = [sc["id"] for sc in d["script"]["scenes"] if takes.scene_voice(sc["id"]) not in held]     # locked ones stay
    if not ids:
        raise assets.Locked("Every scene's voice-over is locked. Nothing was recorded.")
    takes.require(slug, [takes.scene_voice(i) for i in ids], "Re-record all voices")
    pipeline.submit(slug, "voice", pipeline.Call("record_voice", slug, ids, fresh=True))
    return {"ok": True}


def _go_back(slug: str, stage: str, undone: tuple, note: str, more) -> None:
    """Return to an earlier step. No file is deleted. The stopped or failed step is forgotten too, so Resume can't
    run the step that was just left."""
    def fn(data):
        data.update(stage=stage, queue=[], job={"state": "idle"})
        data["settings"]["autopilot"] = False     # going back means you want to edit: it must not re-approve
        data.pop("autopilot_note", None)
        for key in undone:
            (data.get("approvals") or {}).pop(key, None)
        more(data)
        data.setdefault("log", []).append({"at": time.time(), "event": f"USER {note}"})
    storage.update(slug, fn)


@router.post("/api/projects/{slug}/back-to-script")
def back_to_script(slug: str):
    """From the voice or test-picture step. Approving the script again records only the lines that changed."""
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice", "test_image")
    takes.require(slug, [x["path"] for x in takes.slots(d)], "Go back to the script")

    def drop(data):
        data["test"] = {}
        for sc in data["script"]["scenes"]:
            for k in ("audio", "audio_v", "audio_duration", "scene_duration", "spoken_text", "shots"):
                sc.pop(k, None)
    _go_back(slug, "script", ("script", "voice"), "returned to the script", drop)
    return {"ok": True}


@router.post("/api/projects/{slug}/back-to-images")
def back_to_images(slug: str):
    """From the test video (AI-video mode): back to the pictures, where scenes can be edited."""
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "test_video")
    _go_back(slug, "images", ("images",), "returned to the pictures", lambda x: (x.get("test") or {}).pop("video", None))
    return {"ok": True}


@router.post("/api/projects/{slug}/voice/approve")
def approve_voice(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice")
    if not all(sc.get("audio") for sc in d["script"]["scenes"]):
        raise HTTPException(409, "Some scenes have no voice-over yet")
    pipeline.approve(slug, "voice", f"(voice {d['settings'].get('voice')})")
    pipeline.set_stage(slug, "test_image")
    pipeline.submit(slug, "test image", pipeline.Call("plan_and_test_image", slug))
    return {"ok": True}


@router.post("/api/projects/{slug}/test-image/reject")
def reject_test_image(slug: str, body: Rejection):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "test_image")
    _require_no_batch(d)
    costs.require_room(_picture_hold())   # nothing is thrown away when it couldn't be made again
    lessons.from_redo("pictures", slug, body.feedback)
    pipeline.delete_rejected(slug, ((d.get("test") or {}).get("image") or {}).get("file"), "test image")
    storage.update(slug, lambda x: x["test"]["image"].update(file=None, status="running"))
    pipeline.submit(slug, "test image", pipeline.Call("make_test_image", slug, body.feedback, body.prompt))
    return {"ok": True}


class DrawMode(BaseModel):
    economy: bool = False     # Gemini Batch mode: same pictures at half price, ready within minutes to hours


class Confirm(BaseModel):
    confirm: bool = False


@router.post("/api/projects/{slug}/images/draw-now")
def images_draw_now(slug: str, body: Optional[Confirm] = None):
    """Don't wait for the economy batch: draw the remaining pictures now at the normal price. With a batch outstanding
    this cancels it, so it needs your yes. Also draws any pictures still missing afterwards."""
    from app.pipeline import economy, images, jobs
    d = _load(slug)
    if economy.outstanding(slug):
        if not (body and body.confirm):
            raise HTTPException(409, "An economy batch is outstanding. Google may still bill it after it is cancelled, so "
                                     "these pictures could be paid twice. Confirm to cancel it and draw them now.")
        images.request_draw_now(slug)
        if not jobs.busy(slug):
            pending = pipeline.pending_images(slug)
            pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, pending))
        return {"switching": True}
    pending = pipeline.pending_images(slug)
    if not pending:
        raise HTTPException(409, "There are no pictures waiting to be drawn")
    _require_idle(d)
    storage.update(slug, lambda x: x["settings"].__setitem__("image_mode", "now"))
    pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, pending))
    return {"count": len(pending)}


class Unchecked(BaseModel):
    keep: bool
    confirm: bool = False


@router.post("/api/projects/{slug}/images/unchecked")
def images_unchecked(slug: str, body: Unchecked):
    """Your decision about batch pictures the studio can't be sure of."""
    from app.pipeline import economy
    d = _load(slug)
    _require_idle(d)
    if not d.get("unchecked_pictures"):
        raise HTTPException(409, "There are no unchecked pictures")
    if not body.confirm:
        raise HTTPException(409, "Confirm your choice")
    economy.decide(slug, body.keep)
    pending = pipeline.pending_images(slug)
    pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, pending))
    return {"count": len(pending)}


@router.post("/api/projects/{slug}/test-image/approve")
def approve_test_image(slug: str, body: Optional[DrawMode] = None):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "test_image")
    if ((d.get("test") or {}).get("image") or {}).get("status") != "ready":
        raise HTTPException(409, "No test image to approve yet")
    if body and body.economy and not config.ECONOMY_BATCHES:
        raise HTTPException(409, f"{config.ECONOMY_OFF} Choose draw now.")
    mode = "economy" if body and body.economy else "now"
    storage.update(slug, lambda x: x["settings"].__setitem__("image_mode", mode))
    rest = pipeline.approve_test_image(slug)
    pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, rest))
    return {"count": len(rest), "mode": mode}


@router.patch("/api/projects/{slug}/shots/{shot_id}")
def edit_shot(slug: str, shot_id: str, body: ShotEdit):
    d = _load(slug)
    _shot(d, shot_id)

    def fn(x):
        storage.find_shot(x, shot_id).update(body.model_dump(exclude_none=True))
    storage.update(slug, fn)
    return {"ok": True}


@router.post("/api/projects/{slug}/shots/{shot_id}/image/reject")
def reject_image(slug: str, shot_id: str, body: Rejection):
    d = _load(slug)
    _require_stage(d, "images", "clips", "review")
    sh = _shot(d, shot_id)
    if sh.get("image_status") == "running" or sh.get("clip_status") == "running":
        raise HTTPException(409, "This shot is being generated right now")
    _require_no_batch(d)
    costs.require_room(_picture_hold())   # nothing is thrown away when it couldn't be made again
    takes.require(slug, takes.shot_slots(sh), f"Redraw shot {shot_id}")
    with assets.writing(slug, takes.shot_slots(sh)):      # two clicks at once: one redraw, never two paid ones
        if _shot(_load(slug), shot_id).get("image_status") == "running":
            raise HTTPException(409, "This shot is being generated right now")
        pipeline.reject_image_now(slug, shot_id)  # out of use immediately; kept in takes/
    lessons.from_redo("pictures", slug, body.feedback)
    pipeline.submit(slug, f"image {shot_id}", pipeline.Call("regenerate_image", slug, shot_id, body.feedback, body.prompt))
    return {"ok": True}


@router.post("/api/projects/{slug}/images/retry-failed")
def retry_failed_images(slug: str):
    d = _load(slug)
    _require_idle(d)
    ids = pipeline.pending_images(slug)
    pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, ids))
    return {"count": len(ids)}


@router.post("/api/projects/{slug}/preview")
def preview(slug: str):
    d = _load(slug)
    _require_idle(d)
    if pipeline.pending_images(slug):
        raise HTTPException(409, "All images are needed for the preview")
    pipeline.submit(slug, "preview", pipeline.Call("assemble", slug, preview=True))
    return {"ok": True}


@router.post("/api/projects/{slug}/images/approve")
def approve_images(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "images")
    missing = pipeline.pending_images(slug)
    if missing:
        raise HTTPException(409, f"These shots have no image yet: {', '.join(missing)}")
    if not config.STILLS_MODE and (why := microdrama.video_block(slug, d)):     # the next step buys the test video
        raise HTTPException(409, why)
    storage.log(slug, f"{jobs.approver()} APPROVED: all images")
    assets.approved(slug, "images", by=jobs.approver())
    takes.note_step(slug, "images", by=jobs.approver())
    if config.STILLS_MODE:  # free mode: no AI video - straight to assembly with zoom/pan on each image
        _build_with_stills(slug, d)
        return {"ok": True}
    pipeline.set_stage(slug, "test_video")
    pipeline.submit(slug, "test video", pipeline.Call("start_test_video", slug))
    return {"ok": True}


def _build_with_stills(slug: str, d: dict, replace: bool = False) -> None:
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
    pipeline.submit(slug, "assemble", pipeline.Call("assemble", slug, replace=replace))


@router.post("/api/projects/{slug}/use-stills")
def use_stills(slug: str, replace: bool = False):
    """For a project already at the test-video/clips step: finish it free with zoom/pan stills."""
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "test_video", "clips")
    if not config.STILLS_MODE:
        raise HTTPException(409, "Choose still pictures in Settings → Video engine and restart the studio first.")
    if pipeline.pending_images(slug):
        raise HTTPException(409, "Some shots have no image yet")
    _confirm_replace(d, replace)
    _build_with_stills(slug, d, replace)
    return {"ok": True}


def _no_paid_video() -> None:
    if config.STILLS_MODE:
        raise HTTPException(409, "Free stills mode is on - AI video is disabled. Use 'Build video free' instead, or choose AI "
                                 "video clips in Settings → Video engine and restart the studio.")


@router.post("/api/projects/{slug}/test-video/reject")
def reject_test_video(slug: str, body: Rejection):
    d = _load(slug)
    _no_paid_video()
    _require_idle(d)
    _require_stage(d, "test_video")
    costs.require_room(_clip_hold())   # nothing is thrown away when it couldn't be made again
    pipeline.delete_rejected(slug, ((d.get("test") or {}).get("video") or {}).get("file"), "test video")
    storage.update(slug, lambda x: x["test"]["video"].update(file=None, status="running"))
    pipeline.submit(slug, "test video", pipeline.Call("make_test_video", slug, body.feedback, body.prompt))
    return {"ok": True}


@router.post("/api/projects/{slug}/test-video/approve")
def approve_test_video(slug: str):
    d = _load(slug)
    _no_paid_video()
    _require_idle(d)
    _require_stage(d, "test_video")
    if ((d.get("test") or {}).get("video") or {}).get("status") != "ready":
        raise HTTPException(409, "No test video to approve yet")
    rest = pipeline.approve_test_video(slug)
    pipeline.submit(slug, "videos", pipeline.Call("generate_clips", slug, rest))
    return {"count": len(rest)}


@router.post("/api/projects/{slug}/shots/{shot_id}/clip/reject")
def reject_clip(slug: str, shot_id: str, body: Rejection):
    d = _load(slug)
    _no_paid_video()
    _require_stage(d, "clips", "review")
    sh = _shot(d, shot_id)
    if sh.get("clip_status") == "running":
        raise HTTPException(409, "This clip is being generated right now")
    costs.require_room(_clip_hold())   # nothing is thrown away when it couldn't be made again
    takes.require(slug, takes.shot_slots(sh)[1:], f"Redo the clip of shot {shot_id}")
    with assets.writing(slug, takes.shot_slots(sh)[1:]):
        if _shot(_load(slug), shot_id).get("clip_status") == "running":
            raise HTTPException(409, "This clip is being generated right now")
        pipeline.reject_clip_now(slug, shot_id)  # out of use immediately; kept
    pipeline.submit(slug, f"clip {shot_id}", pipeline.Call("regenerate_clip", slug, shot_id, body.feedback, body.prompt))
    return {"ok": True}


@router.post("/api/projects/{slug}/shots/{shot_id}/talk")
def make_talking_clip(slug: str, shot_id: str, body: TalkClip):
    """Buy one talking clip. Works in still-picture mode too, but only with "Talking shots" switched on."""
    d = _load(slug)
    if not talking.enabled():
        raise HTTPException(409, "Talking shots are off - switch them on in Settings → Video defaults")
    _require_stage(d, "images", "clips", "review")
    from app.studio import microdrama
    if why := microdrama.video_block(slug, d):
        raise HTTPException(409, why)
    sh = _shot(d, shot_id)
    if (sh.get("talk") or {}).get("status") == "running":
        raise HTTPException(409, "This talking clip is being made right now")
    option = talking.options(slug, d).get(shot_id) or {}
    if "words" not in option:
        raise HTTPException(409, "This shot can't be a talking shot: " + option.get("why", "no character speaks in it"))
    if sh.get("image_status") != "done":
        raise HTTPException(409, "Wait for this shot's picture first")
    if abs(option["usd"] - body.usd) > 0.005:
        raise HTTPException(409, f"The price is now ${option['usd']:.2f} - reload the page and confirm again")
    costs.require_room(option["usd"])
    jobs._update_shot(slug, shot_id, talk={**{k: option[k] for k in ("speaker", "words", "beat")},
                                                    "status": "running", "before": sh.get("talk")})
    pipeline.submit(slug, f"talking clip {shot_id}", pipeline.Call("make_talking_clip", slug, shot_id))
    return {"ok": True, "usd": option["usd"]}


@router.post("/api/projects/{slug}/shots/{shot_id}/talk/use")
def use_talking_clip(slug: str, shot_id: str, body: TalkUse):
    d = _load(slug)
    if (_shot(d, shot_id).get("talk") or {}).get("status") != "done":
        raise HTTPException(409, "This shot has no talking clip")
    pipeline.use_talking_clip(slug, shot_id, body.use)
    return {"ok": True}


@router.post("/api/projects/{slug}/narrator/make")
def make_narrator_clips(slug: str, body: NarratorClips):
    """Buy the narrator's lip-synced clips (all not made yet, or the first ~20 seconds as a test), at the price shown."""
    d = _load(slug)
    if not talking.enabled():
        raise HTTPException(409, "Talking shots are off - switch them on in Settings → Video defaults")
    _require_stage(d, "images", "clips", "review", "done")
    shown = narrator.brief(slug, d)
    if not shown:
        raise HTTPException(409, "This video's channel has no narrator face - add one in Channels → Brand assets")
    if shown.get("error"):
        raise HTTPException(409, f"The narration can't be read: {shown['error']}")
    if shown["running"]:
        raise HTTPException(409, "The narrator clips are being made right now")
    if shown["no_narrator"]:
        raise HTTPException(409, "This video has no narrator (characters only)")
    if not config.VEO_MODEL.startswith("gemini-omni"):
        raise HTTPException(409, f"Narrator clips need a Gemini Omni video model (Settings → Models); it is {config.VEO_MODEL}")
    keys, usd = (shown["test"], shown["test_usd"]) if body.which == "test" else (shown["missing"], shown["missing_usd"])
    if not keys:
        raise HTTPException(409, "The test pieces already have their clips - make the rest" if body.which == "test"
                            else "Every narrator piece already has its clip")
    if abs(usd - body.usd) > 0.005:
        raise HTTPException(409, f"The price is now ${usd:.2f} - reload the page and confirm again")
    costs.require_room(usd)
    storage.update(slug, lambda x: x.setdefault("narrator", {}).__setitem__("running", True))
    pipeline.submit(slug, f"narrator clips ({len(keys)})", pipeline.Call("make_narrator_clips", slug, keys))
    return {"ok": True, "usd": usd, "pieces": len(keys)}


@router.post("/api/projects/{slug}/narrator/use")
def use_narrator_circle(slug: str, body: TalkUse):
    pipeline.use_narrator_circle(_load(slug)["slug"], body.use)
    return {"ok": True}


@router.post("/api/projects/{slug}/clips/make-pending")
def make_pending_clips(slug: str):
    d = _load(slug)
    _no_paid_video()
    _require_idle(d)
    _require_stage(d, "clips", "review")
    ids = pipeline.pending_clips(slug)
    pipeline.submit(slug, "videos", pipeline.Call("generate_clips", slug, ids))
    return {"count": len(ids)}


@router.post("/api/projects/{slug}/final/approve")
def approve_final(slug: str):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "review")
    if not d.get("final"):
        raise HTTPException(409, "No review copy yet")
    if d["final"].get("stale"):
        raise HTTPException(409, "The voice-over changed after this review copy was made - click Re-assemble first.")
    if part_labels.problem(d):
        raise HTTPException(409, part_labels.problem(d))
    pipeline.approve(slug, "final", f"(publish/{d['final']['video'].split('?')[0].split('/')[-1]})")
    pipeline.submit(slug, "finalize", pipeline.Call("finalize", slug))
    return {"ok": True}


class Rewrite(BaseModel):
    index: int = Field(ge=0, le=20)


@router.post("/api/projects/{slug}/review/rewrite")
def use_rewrite(slug: str, body: Rewrite):
    """Put one rewrite the script check suggested in place of its line. Only on your click; no AI call."""
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")
    if (d.get("settings") or {}).get("own_script"):
        raise HTTPException(409, "This is your own script - its words are only changed by you")
    review = d.get("review") or {}
    risks = (review.get("impact") or {}).get("drop_risks") or []
    if review.get("version") != d.get("script_version") or body.index >= len(risks):
        raise HTTPException(409, "That suggestion is for an earlier draft - run the check again")
    r = risks[body.index]
    old, new = str(r.get("line_hi") or "").strip(), str(r.get("rewrite_hi") or "").strip()
    scene = next((s for s in d["script"]["scenes"] if s["id"] == r.get("scene_id")), None)
    hits = [i for i, b in enumerate(dialogue.beats_of(scene or {"beats": []})) if b["kind"] == "line" and b["text_hi"].strip() == old]
    if not scene or not new or len(hits) != 1:
        raise HTTPException(409, "That line is no longer in the scene as it was - edit it yourself")

    def fn(x):
        sc = next(s for s in x["script"]["scenes"] if s["id"] == scene["id"])
        sc["beats"] = sc.get("beats") or dialogue.beats_of(sc)
        words = dialogue.clean([{**sc["beats"][hits[0]], "text_hi": new}], [c["id"] for c in x["script"].get("characters", [])])
        if not words:
            raise HTTPException(409, "The suggested line is empty")
        sc["beats"][hits[0]]["text_hi"] = words[0]["text_hi"]
        dialogue.sync(sc, genres.get(x["settings"].get("genre"))["wpm"])
        # The other suggestions stay usable, but the new words were never checked for release.
        x["review"]["release_issues"] = None
    storage.update(slug, fn)
    storage.log(slug, f"Scene {scene['id']}: a suggested line was used (your click)")
    return {"ok": True}
