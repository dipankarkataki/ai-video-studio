"""Steps 6-7 - the optional AI video clips (Veo): test clip, all clips, cost estimate."""
from pathlib import Path
from typing import List, Optional

from app.ai import gemini
from app.ai import llm
from app.media import ffmpeg as media
from app.media import frame
from app.studio import assets, takes
from app.studio import storage
from app.core.config import (STILLS_MODE, VEO_CONCURRENCY, VEO_MAX_SECONDS, VEO_PRICE_PER_SECOND, VEO_USE_LAST_FRAME)
from app.core.errors import GenerationBlocked
from app.pipeline.assemble import assemble
from app.pipeline.images import _maybe_revise
from app.pipeline.jobs import _log, _p, _parallel, _progress, _update_shot, approve, delete_rejected, keep_clip


def start_test_video(slug: str) -> None:
    d = storage.load(slug)
    sid = (d.get("test") or {}).get("image", {}).get("shot_id") or storage.all_shots(d)[0]["id"]
    storage.update(slug, lambda x: x.setdefault("test", {}).__setitem__("video", {"shot_id": sid, "n": 0}))
    make_test_video(slug)


def make_test_video(slug: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    d = storage.load(slug)
    from app.studio import microdrama
    if why := microdrama.video_block(slug, d):      # the test clip is paid video too
        raise RuntimeError(why)
    t = d["test"]["video"]
    if t.get("file"):
        delete_rejected(slug, t["file"], f"test video #{t['n']}")
    _maybe_revise(slug, t["shot_id"], "video", feedback, prompt)
    n = t["n"] + 1
    out = _p(slug) / "video" / f"video-test-{n:02}.mp4"
    storage.update(slug, lambda x: x["test"]["video"].update(n=n, file=None, status="running"))
    keep_clip(slug, out)          # the numbering restarts after going back to the pictures
    _progress(slug, 0, 1, f"Veo is animating test video #{n} (shot {t['shot_id']}) - takes a few minutes…")
    try:
        _animate(slug, t["shot_id"], out)
    except Exception:
        storage.update(slug, lambda x: x["test"]["video"].update(status="failed"))
        raise
    storage.update(slug, lambda x: x["test"]["video"].update(file=storage.rel(out, slug), status="ready",
                                                              seconds=round(media.duration(out), 2)))
    _log(slug, f"Test video #{n} generated for shot {t['shot_id']}: video/{out.name}")


def approve_test_video(slug: str) -> List[str]:
    d = storage.load(slug)
    t = d["test"]["video"]
    shot = storage.find_shot(d, t["shot_id"])
    dst = storage.clip_file(slug, shot)
    test = _p(slug) / t["file"].split("?")[0]
    with assets.writing(slug, takes.shot_slots(shot)[1:]):
        keep_clip(slug, dst)
        assets.put(test, dst)                # copied first and removed last: a kill in between can be approved again
        assets.became(test, dst)
        _update_shot(slug, shot["id"], clip=storage.rel(dst, slug), clip_status="done", error=None,
                     clip_seconds=t.get("seconds"))

    def fn(x):
        x["test"]["video"].update(status="approved", file=None)
        x["stage"] = "clips"
    storage.update(slug, fn)
    assets.discard(test)
    approve(slug, "test_video", f"(shot {shot['id']}, attempt #{t['n']})")
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s.get("clip_status") != "done"]


def _animate(slug: str, shot_id: str, out: Path) -> None:
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    scene = storage.find_scene_of_shot(d, shot_id)
    start = storage.image_file(slug, shot)
    if not start.exists():
        raise RuntimeError(f"Shot {shot_id} has no approved image")
    last = None
    if VEO_USE_LAST_FRAME:
        ids = [s["id"] for s in scene["shots"]]
        k = ids.index(shot_id)
        if k + 1 < len(ids):
            nxt = storage.image_file(slug, scene["shots"][k + 1])
            last = nxt if nxt.exists() else None
    motion = shot["motion_prompt_en"]
    try:
        gemini.video(motion, start, shot["duration"], out, last_frame=last, shot_id=shot_id, aspect=frame.aspect(d))
    except GenerationBlocked as e:
        motion = llm.rewrite_prompt_safe(motion, str(e))
        _update_shot(slug, shot_id, motion_prompt_en=motion)
        _log(slug, f"Shot {shot_id}: motion prompt rewritten after a safety block")
        gemini.video(motion, start, shot["duration"], out, last_frame=last, shot_id=shot_id, aspect=frame.aspect(d))


def _render_clip(slug: str, shot_id: str) -> None:
    from app.studio import microdrama
    d = storage.load(slug)
    if why := microdrama.video_block(slug, d):      # a micro-drama buys no video before its storyboard is approved
        raise RuntimeError(why)
    shot = storage.find_shot(d, shot_id)
    out = storage.clip_file(slug, shot)
    with assets.writing(slug, takes.shot_slots(shot)[1:]):
        keep_clip(slug, out)
        _animate(slug, shot_id, out)
        if frame.of(storage.load(slug)) == frame.VERTICAL and media.is_wide(out):     # checked on the real file
            _log(slug, f"Shot {shot_id}: the AI clip came back wide for a vertical video - the still picture will be "
                       "used (the clip is kept)")
        _update_shot(slug, shot_id, clip=storage.rel(out, slug), clip_status="done", error=None,
                     clip_seconds=round(media.duration(out), 2))


def generate_clips(slug: str, shot_ids: List[str], then_assemble: bool = True) -> None:
    held = assets.locks(slug)
    locked = [s["id"] for s in storage.all_shots(storage.load(slug)) if s["id"] in shot_ids and takes.shot_slots(s)[1] in held]
    if locked:
        _log(slug, f"Clip(s) of shot(s) {', '.join(locked)} are locked - left as they are")
        shot_ids = [s for s in shot_ids if s not in locked]
    for sid in shot_ids:
        _update_shot(slug, sid, clip_status="running")
    _parallel(slug, shot_ids, _render_clip, VEO_CONCURRENCY, "Animating clips with Veo", "clip_status")
    _log(slug, f"Clips generated for {len(shot_ids)} shot(s)")
    if then_assemble:
        assemble(slug)


def reject_clip_now(slug: str, shot_id: str) -> None:
    shot = storage.find_shot(storage.load(slug), shot_id)
    assets.require_unlocked(slug, takes.shot_slots(shot)[1:], f"Shot {shot_id}")
    with assets.writing(slug, takes.shot_slots(shot)[1:]):
        kept = delete_rejected(slug, shot.get("clip"), f"clip of shot {shot_id}")
        _update_shot(slug, shot_id, **({"kept_clips": [*shot.get("kept_clips", []), kept]} if kept else {}), clip=None, clip_status="running", clip_seconds=None, error=None)


def regenerate_clip(slug: str, shot_id: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    assets.require_unlocked(slug, takes.shot_slots(storage.find_shot(storage.load(slug), shot_id))[1:], f"Shot {shot_id}")
    try:
        _maybe_revise(slug, shot_id, "video", feedback, prompt)
        _render_clip(slug, shot_id)
    except Exception as e:
        _update_shot(slug, shot_id, clip_status="failed", error=str(e)[:400])
        raise
    _log(slug, f"Shot {shot_id}: clip regenerated")


def pending_clips(slug: str) -> List[str]:
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s.get("clip_status") != "done"]


def cost_estimate(data: dict) -> dict:
    shots = storage.all_shots(data)
    todo = [s for s in shots if s.get("clip_status") != "done"]
    secs = sum(s["duration"] for s in todo)
    t = (data.get("test") or {})
    tid = ((t.get("video") or t.get("image")) or {}).get("shot_id")
    test = next((s for s in shots if s["id"] == tid), None)
    if STILLS_MODE:
        return {"shots": len(shots), "clips_to_make": 0, "veo_seconds": 0, "price_per_second": 0,
                "usd": 0, "test_usd": 0, "stills": True}
    return {"shots": len(shots), "clips_to_make": len(todo), "veo_seconds": secs,
            "price_per_second": VEO_PRICE_PER_SECOND, "usd": round(secs * VEO_PRICE_PER_SECOND, 2),
            "test_usd": round((test["duration"] if test else VEO_MAX_SECONDS) * VEO_PRICE_PER_SECOND, 2)}
