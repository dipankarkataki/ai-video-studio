"""The Monitor (PE4.3): every video with its parts, scenes and shots - what is running, waiting, failed or needs you -
and what it has cost by the ledger. Read-only; it shows on the Runs & queue page.

Money is added up the same way the spending limits count it (costs.video_counted): every ledger line of the video and
its parts, with calls of unknown outcome counted at what they may have cost.
"""
import time
from typing import List, Optional

from app.core import costs
from app.studio import growth, preflight, storage, youtube

APPROVAL_STAGES = {"research": "the research", "script": "the script", "voice": "the voice-over", "test_image": "the test picture",
                   "images": "the pictures", "test_video": "the test clip", "clips": "the clips", "review": "the finished video"}


def _money() -> dict:
    """{video: {"spent", "uncertain", "uncertain_count"}} from one reading of the ledger."""
    out: dict = {}
    main: dict = {}

    def row(e) -> Optional[dict]:
        video = e.get("video")
        if not video:
            project = e.get("project") or ""
            if project not in main:
                main[project] = costs.video_of(project)
            video = main[project]
        return out.setdefault(video, {"spent": 0.0, "uncertain": 0.0, "uncertain_count": 0}) if video else None
    for e in costs.lines():
        got = row(e)
        if got:
            got["spent"] += e.get("usd", 0.0)
    for e in costs.uncertain():
        got = row(e)
        if got:
            got["uncertain"] += e.get("usd", 0.0)
            got["uncertain_count"] += 1
    return {k: {**v, "spent": round(v["spent"], 4), "uncertain": round(v["uncertain"], 4)} for k, v in out.items()}


def _counts(d: dict) -> dict:
    scenes = (d.get("script") or {}).get("scenes", [])
    shots = [sh for sc in scenes for sh in sc.get("shots") or []]
    by = {k: sum(sh.get("image_status") == k for sh in shots) for k in ("done", "running", "failed")}
    return {"scenes": len(scenes), "voiced": sum(bool(sc.get("audio")) for sc in scenes), "shots": len(shots), **by,
            "waiting": len(shots) - sum(by.values())}


def state_of(d: dict) -> tuple:
    """(one word, the sentence that goes with it) for a video or part."""
    job = d.get("job") or {}
    queued = d.get("saved_queue") or []
    if job.get("state") == "running":
        return "running", job.get("message") or job.get("name") or ""
    if d.get("queue_paused") and queued:
        return "paused", "The queue is paused"
    if d.get("queue"):
        return "queued", "Waiting to start: " + ", ".join(d["queue"])
    if job.get("state") == "error":
        return "failed", job.get("message") or ""
    if job.get("state") in ("paused", "stopped"):
        return job["state"], job.get("message") or ""
    if d.get("stage") == "done":
        return "done", "Approved"
    what = APPROVAL_STAGES.get(d.get("stage"))
    if what and (d.get("stage") != "research" or d.get("research") and not d["research"].get("skipped")):
        return "needs you", f"Needs your approval of {what}"
    return "waiting", job.get("message") or ""


def _video(d: dict, money: dict) -> dict:
    state, message = state_of(d)
    slug = d["slug"]
    return {"slug": slug, "title": (d.get("script") or {}).get("title_hi") or d.get("topic") or slug, "stage": d.get("stage"),
            "state": state, "message": message, "paused": bool(d.get("queue_paused")),
            "steps": [{k: e.get(k) for k in ("id", "name", "state", "attempts")} for e in d.get("saved_queue") or []],
            "counts": _counts(d), "money": money.get(slug),
            "approved_usd": ((d.get("approvals") or {}).get("spend") or {}).get("max_usd")}


def _channel(projects: dict, channel_id: Optional[str]) -> dict:
    """The command centre's top line (T22): how fresh YouTube's figures are and what waits for you. Real data only."""
    with growth.scope(channel_id):
        data = youtube.data()
        connected = youtube.connected()
    days = data.get("daily", [])[-28:]
    synced = data.get("synced_at")
    return {"connected": connected, "synced_at": synced, "age_hours": round((time.time() - synced) / 3600, 1) if synced else None,
            "problems": len(data.get("problems") or []),
            "views_28d": sum(int(x.get("views") or 0) for x in days) if days else None,
            "subs_28d": sum(int(x.get("subscribersGained") or 0) for x in days) if days else None,
            "published": sum(bool(d.get("youtube_id")) for d in projects.values()),
            "ready_to_upload": sum(d.get("stage") == "done" and not d.get("youtube_id") and not d.get("part_of")
                                   for d in projects.values())}


def overview(channel_id: Optional[str] = None, limit: int = 40) -> dict:
    """The videos, parts under their long video, the ones needing something first."""
    projects = {}
    for row in storage.list_projects():
        try:
            d = storage.load(row["slug"])
        except (OSError, ValueError):
            continue
        cid = (d.get("settings") or {}).get("channel_id")
        if not channel_id or cid == channel_id:
            projects[d["slug"]] = d
    money = _money()
    videos: List[dict] = []
    for d in projects.values():
        if d.get("part_of") and d["part_of"]["id"] in projects:
            continue
        item = _video(d, money)
        parts = [p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug") in projects]
        item["parts"] = [{**_video(projects[p], {}), "money": None, "k": k} for k, p in enumerate(parts, 1)]
        videos.append(item)
    urgency = {"failed": 0, "running": 1, "needs you": 2, "paused": 3, "stopped": 3, "queued": 4, "waiting": 5, "done": 6}

    def rank(v):
        return min(urgency.get(x["state"], 5) for x in [v, *v["parts"]])
    videos.sort(key=rank)
    total = {"spent": round(sum((v["money"] or {}).get("spent", 0) for v in videos), 4),
             "uncertain": round(sum((v["money"] or {}).get("uncertain", 0) for v in videos), 4)}
    return {"videos": videos[:limit], "more": max(0, len(videos) - limit), "total": total, "channel": _channel(projects, channel_id)}


def detail(slug: str) -> dict:
    """One video's scenes and shots, and the estimate of what is left."""
    d = storage.load(slug)
    scenes = []
    for sc in (d.get("script") or {}).get("scenes", []):
        scenes.append({"id": sc["id"], "voice": bool(sc.get("audio")),
                       "shots": [{"id": sh["id"], "picture": sh.get("image_status") or "pending",
                                  "clip": sh.get("clip_status") or "pending", "error": sh.get("error")} for sh in sc.get("shots") or []]})
    try:
        left = preflight.estimate(slug).get("remaining")
    except Exception:  # noqa: BLE001 - an estimate that can't be made is shown as none, not guessed
        left = None
    return {"slug": slug, "scenes": scenes, "remaining_usd": left}
