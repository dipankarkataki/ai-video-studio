"""How BHIM gets smarter: an honest, measured look at what the studio knows, what it is missing, and what to add.

facts()  measured state - no AI: the data the agents can learn from (videos with retention / click-through,
         linked videos, post-mortems, prediction accuracy), what has been learned (playbook, inspector), how well
         production goes (auto-fixes, rejections, rewrites, spend per finished minute), the market data age,
         permissions the studio lacks, and this computer (disk, memory, processor, ffmpeg).
coach()  the AI coach turns the facts into ranked recommendations, each with its evidence (the exact facts), the
         steps, what it needs (data / a setting / money / hardware) and the expected impact.
"""
import os
import shutil
import time
from typing import Optional

from app.core import config, costs
from app.studio import growth, playbook, storage, youtube


def _size(path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def facts() -> dict:
    cid = growth.studio_channel()
    yt = youtube.data() if youtube.connected() else {}
    vids = yt.get("videos", [])
    rows = growth.video_rows() if vids else []
    rc = growth.report_card()
    lessons = playbook.active(cid, 200)
    by_src = {}
    for x in lessons:
        by_src[x["source"]] = by_src.get(x["source"], 0) + 1
    shots = fixed = 0
    finished_min = 0.0
    for p in storage.list_projects():
        if not growth._mine(p):
            continue
        try:
            d = storage.load(p["slug"])
        except FileNotFoundError:
            continue
        for sh in storage.all_shots(d) if d.get("script") else []:
            shots += 1
            fixed += bool((sh.get("qa") or {}).get("auto_fixed"))
        if d.get("stage") == "done":
            finished_min += float((d.get("final") or {}).get("duration") or 0) / 60
    spend = costs.summary()
    from app.studio import ideas, trends
    dm = trends.demand()
    du = shutil.disk_usage(config.PROJECTS_DIR)
    try:
        ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        ram = 0
    gb = 1024 ** 3
    return {
        "at": time.time(), "profile": cid,
        "data": {
            "youtube_connected": youtube.connected(), "videos_on_youtube": len(vids),
            "long_videos": sum(1 for v in vids if not v.get("short")),
            "with_retention_curve": sum(1 for v in vids if v.get("retention")),
            "with_click_through": sum(1 for v in vids if (v.get("reach") or {}).get("ctr") is not None),
            "linked_to_studio_videos": sum(1 for r in rows if r.get("slug")),
            "post_mortems": sum(1 for r in rows if r.get("postmortem")),
            "predictions_checked": rc.get("predictions_checked"), "prediction_bias_points": rc.get("prediction_bias"),
            "last_analysis_days_ago": round((time.time() - (growth.insights().get("at") or 0)) / 86400, 1)
            if growth.insights().get("at") else None,
            "demand_map_days_ago": round((time.time() - dm["at"]) / 86400, 1) if dm.get("at") else None,
            "story_ideas": len(ideas.load(cid)["ideas"]),
            "comments_readable": False,
            "declined_by_design": ["Reading YouTube comments: YouTube only allows it with the full 'manage your channel' "
                                   "permission (it can also edit and delete). The studio deliberately never asks for it."],
            "click_through_report": {"requested_days_ago": youtube.reach_requested_days_ago(),
                                     "arrives_by_itself": True, "note": "YouTube prepares it about 2 days after the request; "
                                     "the studio collects it on every sync. Nothing to import by hand."},
            "videos_not_made_in_the_studio": sum(1 for r in rows if not r.get("slug")),
        },
        "learned": {"playbook_lessons": len(lessons), "by_source": by_src,
                    "auto_fixed_pictures": fixed, "pictures_checked": shots,
                    "auto_fix_rate": round(fixed / shots, 3) if shots else None,
                    "pictures_rejected_by_you": rc.get("pictures_rejected_by_you"),
                    "script_rewrites": rc.get("script_rewrites"), "finished_videos": rc.get("finished_videos")},
        "cost": {"month_usd": spend.get("usd"), "calls": spend.get("calls"),
                 "per_finished_minute_usd": round(spend.get("usd", 0) / finished_min, 2) if finished_min else None,
                 "image_model": config.GEMINI_IMAGE_MODEL, "text_model": config.GEMINI_TEXT_MODEL,
                 "fast_model": config.GEMINI_FAST_MODEL, "stills_mode": config.STILLS_MODE},
        "system": {"cpu_cores": os.cpu_count(), "ram_gb": round(ram / gb, 1) if ram else None,
                   "disk_free_gb": round(du.free / gb, 1), "disk_total_gb": round(du.total / gb, 1),
                   "projects_gb": round(_size(config.PROJECTS_DIR) / gb, 2), "ffmpeg": bool(shutil.which(config.FFMPEG)),
                   "can_burn_subtitles": config.CAN_BURN_SUBTITLES, "ffmpeg_binary": config.FFMPEG},
    }


EVIDENCE = growth.EVIDENCE
COACH_SCHEMA = {"type": "object", "properties": {
    "stage": {"type": "object", "properties": {
        "level": {"type": "integer", "description": "1 = learning from best practice only … 5 = predicting from its own rich data"},
        "name": {"type": "string"}, "summary": {"type": "string"},
        "next_level_needs": {"type": "string", "description": "What exactly unlocks the next level (with numbers)"}},
        "required": ["level", "name", "summary", "next_level_needs"]},
    "recommendations": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "kind": {"type": "string", "enum": ["data", "learning", "quality", "cost", "system", "workflow"]},
        "priority": {"type": "string", "enum": ["now", "soon", "later"]},
        "steps": {"type": "array", "items": {"type": "string"}},
        "needs": {"type": "array", "items": {"type": "string"}, "description": "data / a setting / money / hardware / your time / code change (the studio itself must be built or changed)"},
        "expected_impact": {"type": "string"}, "evidence": EVIDENCE},
        "required": ["title", "kind", "priority", "steps", "needs", "expected_impact", "evidence"]}}},
    "required": ["stage", "recommendations"]}

COACH_SYSTEM = """You are the technical coach of an AI video studio for Hindi YouTube channels. It learns from real
results: YouTube analytics (views, % watched, retention curves, click-through), post-mortems comparing predicted
and real results, a playbook of lessons every AI step follows, a picture inspector, a demand map of what India
watches, and a story scout. Given the MEASURED facts, explain honestly how intelligent the studio can be right now
and what would make it smarter, cheaper and better - more data (and how much), settings, permissions, workflow,
hardware. Every recommendation must cite the exact facts that justify it (no invented numbers), give concrete
steps, say what it needs and the expected impact. Statistical honesty: patterns from fewer than ~10 published
videos are weak; a retention lesson needs retention curves; click-through needs the reach report.
Never recommend anything listed in declined_by_design, and never ask the creator to do by hand what
click_through_report says arrives by itself. A video on YouTube that was not made in this studio can't be linked; say that
once, and recommend linking only for studio videos that were uploaded.
Write everything in clear English."""


def coach(cid: Optional[str] = None) -> dict:
    import json

    from app.ai import llm
    costs.project.set("other")
    costs.step.set("self-check")
    f = facts()
    from app.studio import guidelines
    res = llm._json(guidelines.get("selfcheck.coach"), json.dumps(f, ensure_ascii=False), COACH_SCHEMA, effort="medium", max_tokens=12000)
    out = {"at": time.time(), "facts": f, **res}
    name = f"selfcheck-{f['profile']}.json" if f["profile"] else "selfcheck.json"
    growth._write(name, out)
    return out


def last() -> dict:
    cid = growth.studio_channel()
    return growth._read(f"selfcheck-{cid}.json" if cid else "selfcheck.json", {}) or {}
