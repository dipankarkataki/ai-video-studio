"""Renders PROGRESS.md (the spec's production log) from project.json.

project.json is what the app reads; PROGRESS.md is written from it on every save, so the two can
never disagree. Free-form events come from data["log"]."""
import time
from typing import List

from app.core import language
from app.media import frame
from app.core import config
from app.studio import genres

STAGE_ORDER = ["research", "script", "voice", "test_image", "images", "test_video", "clips", "review", "done"]

# what the user must do at each stage when no job is running
WAITING_FOR = {
    "research": "You: review the research brief and sources, then approve (or ask for more research).",
    "script": "You: review the Hindi script, then approve or request changes.",
    "voice": "You: listen to the Hindi voice-over, fix pronunciations if needed, then approve.",
    "test_image": "You: approve the test image, or reject it with feedback.",
    "images": "You: check every image, reject any that are wrong, then approve all images.",
    "test_video": "You: approve the test video, or reject it with feedback.",
    "clips": "Clips are being made. Reject any bad clip, then assemble.",
    "review": "You: watch the review copy and approve the final video (or fix shots and re-assemble).",
    "done": "Nothing. Production is complete.",
}


def _ts(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else ""


def _stage_at_least(d: dict, stage: str) -> bool:
    cur = d.get("stage") or "research"
    return cur in STAGE_ORDER and STAGE_ORDER.index(cur) >= STAGE_ORDER.index(stage)


def _approved(d: dict, key: str) -> bool:
    return (d.get("approvals") or {}).get(key, {}).get("status") == "approved"


def status(d: dict) -> str:
    j = d.get("job") or {}
    if d.get("stage") == "done":
        return "COMPLETE"
    if j.get("state") in ("paused", "stopped"):
        return "PAUSED" if j["state"] == "paused" else "STOPPED"
    if j.get("state") == "running" or d.get("queue"):
        return "IN_PROGRESS"
    return "AWAITING_APPROVAL"


def render(d: dict) -> str:
    s = d.get("settings") or {}
    lang = language.NAMES[language.of_settings(s)]          # EN: "Hindi" or "English"
    script = d.get("script") or {}
    shots = [sh for sc in script.get("scenes", []) for sh in sc.get("shots", [])]
    j = d.get("job") or {}
    research = d.get("research") or {}

    def box(ok: bool, text: str) -> str:
        return f"- [{'x' if ok else ' '}] {text}"

    images_done = bool(shots) and all(x.get("image_status") == "done" for x in shots)
    clips_done = bool(shots) and all(x.get("clip_status") == "done" for x in shots)
    voice_done = bool(script.get("scenes")) and all(sc.get("audio") for sc in script["scenes"])
    checklist = [
        box(True, "Project folder created"),
        box(bool(s.get("duration_min")), "Requirements confirmed; duration captured"),
        box(_approved(d, "research") or research.get("skipped", False), "Research completed and sources recorded"
            + (" (SKIPPED by user - facts not web-verified)" if research.get("skipped") else "")),
        box(bool(script), "Script draft generated"),
        box(_approved(d, "script"), "Script approved by user"),
        box(voice_done, f"{lang} voice-over generated (recorded first: its length sets the clip timing)"),
        box(_approved(d, "voice"), f"{lang} voice-over approved by user"),
        box(bool(shots), "Scene plan completed (production/scene-plan.md)"),
        box(bool((d.get("test") or {}).get("image")) or _approved(d, "test_image"), "Test image generated"),
        box(_approved(d, "test_image"), "Test image approved by user"),
        box(images_done and _stage_at_least(d, "test_video"), "Remaining images generated and checked"),
        *([box(_stage_at_least(d, "clips"), "Test video / AI clips - SKIPPED (free stills mode: zoom/pan on each image)")]
          if config.STILLS_MODE else [
            box(bool((d.get("test") or {}).get("video")) or _approved(d, "test_video"), "Test video generated"),
            box(_approved(d, "test_video"), "Test video approved by user"),
            box(clips_done, "All video scenes/clips generated and checked")]),
        box(bool(d.get("final")), "Video and voice-over assembled"),
        box(bool(d.get("final")) and all(c.get("ok") for c in (d.get("final") or {}).get("checks", [])),
            "Final quality checks passed"),
        box(_approved(d, "final"), "Final video approved by user"),
        box(bool((d.get("final") or {}).get("youtube")), "YouTube title, thumbnail, description, and SEO tags prepared"),
        box(d.get("stage") == "done", "Video complete (working files kept for re-editing)"),
    ]

    appr = d.get("approvals") or {}
    appr_rows = []
    for key, label in [("research", "Research"), ("script", "Script"), ("voice", "Voice-over"),
                       ("test_image", "Test image"), ("test_video", "Test video"), ("final", "Final video")]:
        a = appr.get(key) or {}
        appr_rows.append(f"| {label} | {a.get('status', 'Pending').title()} | {_ts(a.get('at'))} {a.get('note', '')} |")

    assets: List[str] = []
    for c in script.get("characters", []):
        if c.get("ref_image"):
            assets.append(f"| Character sheet: {c['name']} | {c['ref_image']} | intermediate | deleted after final approval |")
    for sc in script.get("scenes", []):
        if sc.get("audio"):
            assets.append(f"| Voice scene {sc['id']} | {sc['audio']} | {sc.get('audio_duration', '?')}s | |")
    for x in shots:
        if x.get("image"):
            assets.append(f"| Image shot {x['id']} | {x['image'].split('?')[0]} | {x.get('image_status')} | "
                          f"{x.get('error') or ''} |")
        if x.get("clip"):
            assets.append(f"| Clip shot {x['id']} | {x['clip'].split('?')[0]} | {x.get('clip_status')} | "
                          f"{'actual ' + str(x.get('clip_seconds')) + 's' if x.get('clip_seconds') else ''} |")
    if d.get("final"):
        assets.append(f"| Review/final video | {d['final']['video'].split('?')[0]} | {d['final'].get('duration')}s | |")

    stage = d.get("stage") or "research"
    if j.get("state") == "running":
        current, waiting = j.get("message", ""), "The app (a step is running)."
    elif j.get("state") == "paused":
        current, waiting = f"PAUSED during '{j.get('name')}'", "Quota/service to recover, then click Resume."
    elif j.get("state") == "stopped":
        current, waiting = f"STOPPED by you during '{j.get('name')}'", "You: click Resume to continue."
    elif j.get("state") == "error":
        current, waiting = f"FAILED during '{j.get('name')}'", "You: retry the step (Resume)."
    else:
        current, waiting = stage, WAITING_FOR.get(stage, "").replace("Hindi", lang)

    log_lines = [f"- {_ts(e['at'])} - {e['event']}" for e in (d.get("log") or [])[-300:]]

    return "\n".join([
        "# Production Progress",
        "",
        f"- Topic: {d.get('topic', '')}",
        f"- Target audience: {s.get('audience') or ('general English-speaking YouTube audience' if lang == 'English' else 'general Indian YouTube audience')}",
        f"- Requested final duration: {s.get('duration_min')} min",
        f"- Aspect ratio / resolution: {frame.aspect(d)} / {'x'.join(map(str, frame.size(frame.aspect(d))))} @ {config.FPS}fps "
        f"(Veo clips at {config.VEO_RESOLUTION}, upscaled)",
        f"- Genre: {genres.get(s.get('genre'))['label']}",
        f"- Channel: {_channel_name(s.get('channel_id'))}",
        f"- Language: {lang} voice-over ({s.get('language_style', 'conversational')} style)",
        f"- Voice preference: {s.get('voice', '')}",
        f"- Primary providers: research + script + image prompts = Gemini ({config.GEMINI_TEXT_MODEL}, Google Search) [user chose Gemini for all work instead of Claude]; "
        f"images = Gemini ({config.GEMINI_IMAGE_MODEL}); "
        f"voice = Gemini ({config.GEMINI_TTS_MODEL}); video = "
        + ("FFmpeg zoom/pan on stills (free mode)" if config.STILLS_MODE else f"Gemini ({config.VEO_MODEL})")
        + "; assembly = FFmpeg",
        f"- Project status: {status(d)}",
        "",
        "## Workflow checklist",
        "",
        *checklist,
        "",
        "## Current checkpoint",
        "",
        f"- Stage: {stage}",
        f"- Current step: {current}",
        f"- Waiting for: {waiting}",
        f"- Quota or error details: {j.get('message', '') if j.get('state') in ('paused', 'error') else 'none'}",
        "",
        "## Approvals",
        "",
        "| Item | Status | Date / notes |",
        "|---|---|---|",
        *appr_rows,
        "",
        "## Generated assets",
        "",
        "| Asset | File path | Status | Notes |",
        "|---|---|---|---|",
        *assets,
        "",
        "## Log",
        "",
        *log_lines,
        "",
    ])


def _channel_name(cid) -> str:
    from app.studio import channels
    c = channels.get(cid) if cid else None
    return c["name"] if c else "none (broad general audience)"
