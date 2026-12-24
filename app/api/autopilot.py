"""Autopilot: for a video that has it switched on, approve each step by itself and start the next one.

Off by default, per video (settings.autopilot; the parts of a long video inherit it). It takes the same steps as the
approve buttons, and once per video presses "Find similar" for sound effects that weren't found. It never approves a
finished video: when the review copy is ready it switches itself off and the creator approves it. It stops and says why (autopilot_note) when a person is needed:
a failed or stopped step (nothing advances), thin research, a safety/facts/YouTube-policy finding, missing pictures,
paid AI video, a broken review copy, or a passed monthly budget. It never uploads to YouTube."""
import threading
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import pipeline
from app.api import approvals
from app.api.deps import _busy, _load
from app.core import cancel, config, costs, logs
from app.pipeline import jobs
from app.studio import missing_sounds, part_labels
from app.studio import autonomy, policy, prefs, series, storage

router = APIRouter()
_sound_search = threading.Lock()
log = logs.get("autopilot")

SERIOUS = ("safety", "facts", "youtube_policy")
# review-copy checks that mean the file is broken; the others (runtime, a held frame…) are advice
MUST_PASS = ("Plays / decodes", "Resolution / aspect ratio", "Audio/video sync", "All scenes present",
             "No audio clipping", "Narration loud enough")


def is_on(d: dict) -> bool:
    return bool((d.get("settings") or {}).get("autopilot"))


def _script_gate(d: dict) -> Optional[str]:
    review = d.get("review") or {}
    if not d.get("script") or not d.get("script_version") or review.get("version") != d["script_version"]:
        return "The current script draft needs a completed review."
    issues = review.get("release_issues", review.get("issues"))
    if issues is None or any(i.get("category") in SERIOUS and i.get("severity") in ("important", "required") for i in issues):
        return "The script check has unresolved safety, fact or YouTube-rule problems."
    from app.studio import microdrama
    return microdrama.gate(d)


def _picture_gate(shots: list) -> Optional[str]:
    failed = [s for s in shots if (s.get("qa") or {}).get("checked") is not True
              or (s.get("qa") or {}).get("ok") is not True or (s.get("qa") or {}).get("problems")]
    if not shots or failed:
        return f"Picture Inspector must pass every required image ({len(failed)} not passed)."
    return None


def evaluate_release_gate(project: dict) -> Optional[str]:
    """Return the first reason this project is not ready for an unattended draft."""
    research = project.get("research") or {}
    mode = project.get("settings", {}).get("story_mode")
    may_skip = mode in policy.MODES and not policy.MODES[mode]["research"]
    if not (research.get("skipped") is True and may_skip):
        if research.get("sufficient") is not True or not research.get("facts"):
            return "Sufficient research with facts is required for unattended release."
    if why := _script_gate(project):
        return why
    shots = storage.all_shots(project)
    if why := _picture_gate(shots):
        return why
    if any(s.get("image_status") != "done" for s in shots):
        return "Every required image must be ready."
    if why := part_labels.problem(project):
        return why
    final = project.get("final") or {}
    if not final.get("video") or final.get("stale"):
        return "A current verified render is required."
    checks = final.get("checks") or []
    for name in MUST_PASS:
        matches = [c for c in checks if c.get("name", "").startswith(name)]
        if not matches or any(c.get("ok") is not True for c in matches):
            return f"Required render verification did not pass: {name}."
    return None


def blocker(d: dict) -> Optional[str]:
    """Why this step needs a person (None = safe to approve)."""
    stage = d.get("stage")
    unattended = bool(d.get("autonomy_job"))
    hard_pictures = unattended and autonomy.AutonomyPolicy.current().require_hard_qa_gates
    if unattended and not autonomy.is_autonomy_enabled():
        return "Unattended work is disabled in Settings."
    budget = prefs.budget()
    if budget and costs.month_total() >= budget:
        return f"This month's spending has passed your ${budget:g} budget."
    stop = costs.video_blocker(d.get("slug"))        # with "Stop at the budget" on: your approval for this video
    if stop:
        return stop
    if stage in ("script", "review") and part_labels.problem(d):
        return part_labels.problem(d)
    if stage == "research":
        if (d.get("research") or {}).get("sufficient") is False:
            return "The research did not find enough reliable evidence."
    elif stage == "script":
        if unattended and (why := _script_gate(d)):
            return why
        review = d.get("review") or {}
        if prefs.for_video(d, "AUTO_SCRIPT_REVIEW"):
            if review.get("version") != d.get("script_version"):
                return "This script draft has not had its AI check."
            bad = [i for i in review.get("issues", []) if i.get("severity") == "important" and i.get("category") in SERIOUS]
            if bad:
                return f"The script check found {len(bad)} important safety, fact or YouTube-rule problem(s)."
    elif stage == "voice":
        if not all(sc.get("audio") for sc in d["script"]["scenes"]):
            return "Some scenes have no voice-over."
    elif stage == "test_image":
        test = ((d.get("test") or {}).get("image") or {})
        if test.get("status") != "ready":
            return "The test picture was not made."
        if hard_pictures:
            return _picture_gate([s for s in storage.all_shots(d) if s["id"] == test.get("shot_id")])
    elif stage == "images":
        missing = [s["id"] for s in storage.all_shots(d) if s.get("image_status") != "done"]
        if missing:
            return f"{len(missing)} picture(s) are missing."
        if hard_pictures and (why := _picture_gate(storage.all_shots(d))):
            return why
        if not config.STILLS_MODE:
            return "AI video clips are paid, so you approve them yourself."
    elif stage in ("test_video", "clips"):
        return "AI video clips are paid, so you approve them yourself."
    elif stage == "review":
        if unattended:
            return evaluate_release_gate(d)
        final = d.get("final") or {}
        if not final or final.get("stale"):
            return "The review copy is out of date - re-assemble it."
        failed = [c["name"] for c in final.get("checks", []) if not c["ok"] and c["name"].startswith(MUST_PASS)]
        if failed:
            return "The review copy failed: " + ", ".join(failed) + "."
    return None


def _off(slug: str, event: str) -> None:
    def fn(x):
        x["settings"]["autopilot"] = False
        x.pop("autopilot_note", None)
    storage.update(slug, fn)
    storage.log(slug, event)


def _a_part_to_join(d: dict) -> bool:
    """A part of one long video: its review copy is not a finished video, so Autopilot goes on to the next step."""
    part = d.get("part_of")
    if not part or not storage.project_dir(part["id"]).exists():
        return False
    return (storage.load(part["id"]).get("series") or {}).get("publish_as", "one") == "one"


def _finished(slug: str, d: dict) -> None:
    why = blocker({**d, "stage": "review"})
    _off(slug, "Autopilot finished: the video is ready for you to watch and approve. Autopilot is now off."
               + (f" Check this first - {why}" if why else ""))


def search_sounds(slug: str, wanted: list) -> None:
    try:
        with _sound_search:     # one at a time: what one video finds is not looked up again for another
            storage.log(slug, "Autopilot, missing sounds: " + missing_sounds.find_similar(wanted))
    except Exception as e:  # noqa: BLE001 - a sound effect never holds up the video
        storage.log(slug, f"Autopilot could not search for the missing sounds: {str(e)[:150]}")


def _find_sounds(slug: str, d: dict) -> bool:
    """Once per video: look for stand-ins for the effects that weren't found. True = a step was started."""
    if d.get("autopilot_sounds") or not d.get("script"):
        return False
    wanted = [r["sound"] for r in missing_sounds.listing() if any(v["slug"] == slug for v in r["videos"])]
    if not wanted:
        return False

    storage.update(slug, lambda x: x.__setitem__("autopilot_sounds", True))
    jobs.submit(slug, "sounds", pipeline.Call("app.api.autopilot:search_sounds", slug, wanted))
    return True


def _redraw_missing(slug: str, d: dict) -> bool:
    """Once per video: draw the pictures that failed. True = a step was started."""
    if d.get("stage") != "images" or d.get("autopilot_pictures"):
        return False
    if (d.get("job") or {}).get("state") == "paused":      # it stopped to wait for you (a limit, or a batch)
        return False
    missing = pipeline.pending_images(slug)
    if not missing:
        return False
    storage.update(slug, lambda x: x.__setitem__("autopilot_pictures", True))
    pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, missing))
    return True


def _next(slug: str, d: dict) -> None:
    stage = d.get("stage")
    if d.get("autonomy_job") and not autonomy.is_autonomy_enabled():
        note(slug, "Unattended work is disabled in Settings.")
        return
    if d.get("kind") == "series":
        if stage == "review":
            _finished(slug, d)
        elif stage != "done":
            _series(slug)
        return
    if stage == "done":
        part = d.get("part_of")
        if part and storage.project_dir(part["id"]).exists():
            _series(part["id"])
        return
    if stage == "research" and not (d.get("research") or {}).get("facts"):
        return
    if stage == "script" and not d.get("script"):
        return
    if stage == "review" and not d.get("autonomy_job") and not _a_part_to_join(d):
        _finished(slug, d)
        if d.get("part_of"):
            _series(d["part_of"]["id"])
        return
    if _redraw_missing(slug, d):
        return
    if stage in ("voice", "images") and not blocker(d) and _find_sounds(slug, d):
        return
    step = {"research": approvals.approve_research, "script": approvals.approve_script, "voice": approvals.approve_voice,
            "test_image": _test_image, "images": approvals.approve_images, "review": approvals.approve_final}.get(stage)
    if stage == "review" and (d.get("approvals") or {}).get("final", {}).get("status") == "approved":
        return
    _approve(slug, d, step)
    if stage == "script" and d.get("part_of"):
        _series(d["part_of"]["id"])


def _approve(slug: str, d: dict, step) -> None:
    why = blocker(d)
    if not why and d.get("autopilot_last") == d.get("stage"):   # never twice in a row: a loop would keep spending
        why = "This step was approved but the video did not move on - check it."
    if why:
        note(slug, why)
    elif step:
        storage.update(slug, lambda x: x.__setitem__("autopilot_last", d["stage"]))
        step(slug)


def _test_image(slug: str) -> None:
    approvals.approve_test_image(slug, approvals.DrawMode(
        economy=config.ECONOMY_BATCHES and prefs.value("IMAGE_MODE_DEFAULT") == "economy"))


def _series(slug: str) -> None:
    """The long video itself: start the next part. The full video is only ever made when you click for it."""
    m = storage.load(slug)
    if not is_on(m) or _busy(m) or m.get("stage") == "done":
        return
    if m.get("series", {}).get("publish_as", "one") == "one" and series.can_merge(m) is None:
        _off(slug, "All parts are approved. Click 'Create full video' when you want them joined. Autopilot is now off.")
        return
    k = next((p["k"] for p in m["series"]["parts"] if not p.get("slug")), None)
    if not k and m["series"].get("publish_as", "one") != "one":
        _off(slug, "Autopilot started every episode - each one waits for your approval. Autopilot is now off.")
    elif k and series.can_start(m, k) is None:
        series.start_part(slug, k)


def note(slug: str, why: Optional[str]) -> None:
    if storage.load(slug).get("autopilot_note") == why:
        return
    storage.update(slug, lambda x: x.__setitem__("autopilot_note", why))
    if why:
        storage.log(slug, f"Autopilot is waiting for you: {why}")


def advance(slug: str) -> None:
    """Take the next step if this video's Autopilot is on and nothing is running. Never raises."""
    try:
        d = storage.load(slug)
    except FileNotFoundError:
        return
    if not is_on(d) or d.get("queue") or (d.get("job") or {}).get("state") in ("running", "error", "paused", "stopped"):
        return
    tok = cancel.token.get()
    if tok and cancel.stale(tok):
        return
    by, own = jobs.BY.set("autopilot"), costs.own_accord.set(True)
    try:
        note(slug, None)
        _next(slug, d)
    except Exception as e:  # noqa: BLE001 - the finished step stays finished; the creator can approve by hand
        log.warning("[%s] autopilot could not continue: %s", slug, e)
        note(slug, str(getattr(e, "detail", e))[:200])
    finally:
        jobs.BY.reset(by)
        costs.own_accord.reset(own)


jobs.AFTER_STEP.append(advance)


class Switch(BaseModel):
    on: bool


@router.post("/api/projects/{slug}/autopilot")
def switch(slug: str, body: Switch):
    d = _load(slug)
    slugs = [slug]
    if d.get("part_of") and storage.project_dir(d["part_of"]["id"]).exists():
        raise HTTPException(409, "Switch Autopilot on the whole video - it covers every part.")
    if d.get("kind") == "series":
        slugs += [p["slug"] for p in d["series"]["parts"] if p.get("slug") and storage.project_dir(p["slug"]).exists()]

    def fn(x):
        x["settings"]["autopilot"] = body.on
        x.pop("autopilot_note", None)
        x.pop("autopilot_last", None)
        x.pop("autopilot_sounds", None)
        x.pop("autopilot_pictures", None)
    for s in slugs:
        storage.update(s, fn)
        storage.log(s, f"USER switched Autopilot {'ON - steps are approved automatically' if body.on else 'off'}")
    if body.on:
        for s in slugs:
            advance(s)
    return {"on": body.on}
