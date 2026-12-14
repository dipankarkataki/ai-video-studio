"""Picking up interrupted work at the recorded checkpoint."""

from app.studio import storage
from app.core import costs
from app.core.config import (STILLS_MODE)
from app.pipeline.assemble import assemble
from app.pipeline.clips import generate_clips, make_test_video, pending_clips, start_test_video
from app.pipeline.images import _resume_test_image, generate_images, pending_images, plan_and_test_image
from app.pipeline.jobs import _log, _set_job, submit
from app.pipeline.publish import finalize
from app.pipeline.research import run_research
from app.pipeline.saved import Call
from app.pipeline.script import write_script
from app.pipeline.voice import record_voice


WAITS_FOR_YOU = "waiting for you (paid video)"


def resume(slug: str, paid: bool = False) -> str:
    """Pick up at the recorded checkpoint, after reconciling the record with the files on disk.
    paid=True only when the creator pressed Resume: nothing else may start a step that buys video."""
    changes = []
    storage.update(slug, lambda d: changes.extend(storage.reconcile(d, slug)))
    if changes:
        _log(slug, "Resume: record reconciled with files - " + "; ".join(changes))
    d = storage.load(slug)
    stage = d.get("stage")
    if d.get("kind") == "series":       # the container of a long video has no script or pictures of its own: only the merge
        if (d.get("job") or {}).get("name") != "complete video":
            return "nothing to resume"
        _log(slug, "Resumed: joining the parts into the complete video")
        submit(slug, "complete video", Call("app.studio.series:build_complete", slug))
        return "complete video"
    test = d.get("test") or {}
    if stage in ("test_video", "clips") and not STILLS_MODE and (not paid or costs.automatic.get()):
        _set_job(slug, name="videos", state="paused", interrupted=False,
                 message="Paid AI video waits for you - press Resume to start it.")
        _log(slug, "Not resumed by itself: the next step makes paid AI video, so it waits for you to press Resume")
        return WAITS_FOR_YOU
    # research you turned off is never run by a resume: before its first script such a video still says "research"
    if stage == "research" and not (d.get("research") or {}).get("skipped"):
        name, fn = "research", lambda: run_research(slug)
    elif stage in ("research", "script") or not d.get("script"):
        name, fn = "script", lambda: write_script(slug)
    elif stage == "voice":
        missing = [sc["id"] for sc in d["script"]["scenes"] if not sc.get("audio")]
        name, fn = "voice", lambda: record_voice(slug, missing or None)
    elif stage == "test_image":
        if not storage.all_shots(d):
            name, fn = "test image", lambda: plan_and_test_image(slug)
        else:
            name, fn = "test image", lambda: _resume_test_image(slug)
    elif stage in ("test_video", "clips") and STILLS_MODE:
        name, fn = "assemble", lambda: assemble(slug)
    elif stage == "images":
        name, fn = "images", lambda: generate_images(slug, pending_images(slug))
    elif stage == "test_video":
        name, fn = "test video", lambda: (make_test_video(slug) if test.get("video") else start_test_video(slug))
    elif stage == "clips":
        name, fn = "videos", lambda: generate_clips(slug, pending_clips(slug))
    elif stage == "review":
        if (d.get("approvals") or {}).get("final", {}).get("status") == "approved":
            name, fn = "finalize", lambda: finalize(slug)
        else:
            name, fn = "assemble", lambda: assemble(slug)
    else:
        return "nothing to resume"
    _log(slug, f"Resumed at checkpoint: stage '{stage}' → {name}")
    submit(slug, name, fn)
    return name
