"""Workspace-wide views: project cards, what needs the creator's attention, and the run queue.

One place decides "what is the next thing for the creator to do" for every project, so the Projects page,
Runs & queue and the sidebar counts always agree - and each item comes with the one-click action that does it.
"""
import time
from typing import List, Optional

from app.studio import genres, storage

STAGE_ORDER = ["research", "script", "voice", "test_image", "images", "test_video", "clips", "review", "done"]
READY = {  # stage → (what is waiting for the creator, button label, project tab to open)
    "research": ("Research is ready for your approval", "Review research", "overview"),
    "script": ("Script is ready for your approval", "Review script", "overview"),
    "voice": ("Voice-over is ready to check", "Listen", "overview"),
    "test_image": ("Test image is ready - approve the look", "Check image", "overview"),
    "images": ("All images are ready to approve", "Review images", "overview"),
    "test_video": ("Test clip is ready", "Check clip", "overview"),
    "clips": ("Clips are ready to approve", "Review clips", "overview"),
    "review": ("Final video is ready for review", "Watch & approve", "overview"),
}


def _thumb(d: dict) -> Optional[str]:
    slug = d["slug"]
    final = d.get("final") or {}
    for rel in (final.get("thumbnail"), d.get("style_ref")):
        if rel:
            return f"/files/{slug}/{rel.split('?')[0]}"
    for sc in (d.get("script") or {}).get("scenes", []):
        for sh in sc.get("shots", []):
            if sh.get("image") and sh.get("image_status") == "done":
                return f"/files/{slug}/{sh['image'].split('?')[0]}"
    return None


def attention(d: dict) -> Optional[dict]:
    """What the creator should do next for this project (None if nothing / it is working)."""
    slug, stage, job = d["slug"], d.get("stage"), d.get("job") or {}
    P = f"/api/projects/{slug}"
    if job.get("state") == "error":
        return {"kind": "failed", "text": f"Stopped with an error during {job.get('name', 'a step')}",
                "action": {"label": "Resume", "method": "POST", "url": f"{P}/resume"}}
    if job.get("state") == "stopped":
        return {"kind": "stopped", "text": f"Stopped by you during {job.get('name', 'a step')}",
                "action": {"label": "Resume", "method": "POST", "url": f"{P}/resume"}}
    if job.get("state") == "paused":
        return {"kind": "paused", "text": "Paused - the AI quota was reached",
                "action": {"label": "Resume", "method": "POST", "url": f"{P}/resume"}}
    if job.get("state") == "running" or d.get("queue"):
        return None
    if d.get("kind") == "series":
        if stage == "done":
            return None
        from app.studio import series
        if series.can_merge(d) is None and not series.is_episodes(d.get("series")):
            return {"kind": "merge", "text": "All parts are approved - you can create the full video",
                    "action": series.merge_action(d, "Create full video", "Create the full video? The parts are joined on your computer. Its upload title, description and thumbnail use a small paid AI call.")}
        nxt = next((p["k"] for p in d["series"]["parts"] if not p.get("slug")), None)
        if nxt and series.can_start(d, nxt) is None:
            return {"kind": "start", "text": f"Part {nxt} can be started (it continues from part {nxt - 1})",
                    "action": {"label": f"Start part {nxt}", "method": "POST", "url": f"{P}/parts/{nxt}/start",
                               "open_result": True}}
        return None
    if stage == "research" and not (d.get("research") or {}).get("facts"):
        return None  # still being written
    if stage in READY and not (stage == "script" and not d.get("script")):
        text, label, tab = READY[stage]
        return {"kind": "approve", "text": text, "action": {"label": label, "open": slug, "tab": tab}}
    return None


def card(d: dict) -> dict:
    s = d.get("settings") or {}
    final = d.get("final") or {}
    stage = d.get("stage")
    idx = STAGE_ORDER.index(stage) if stage in STAGE_ORDER else 0
    job = d.get("job") or {}
    out = {
        "slug": d["slug"], "topic": d.get("topic"), "title_hi": (d.get("script") or {}).get("title_hi"),
        "stage": stage, "kind": d.get("kind"), "part_of": d.get("part_of"), "job": job,
        "queue": d.get("queue") or [],
        "genre": s.get("genre"), "genre_label": genres.get(s.get("genre"))["label"] if s.get("genre") else "",
        "channel_id": s.get("channel_id"), "duration_min": s.get("duration_min"),
        "final_duration": final.get("duration"), "thumb": _thumb(d),
        "progress": round(idx / (len(STAGE_ORDER) - 1), 2),
        "created_at": d.get("created_at"), "updated": storage.project_dir(d["slug"]).stat().st_mtime,
        "attention": attention(d),
        "episode": {k: v for k, v in (d.get("episode") or {}).items() if k != "story"} or None,
    }
    if d.get("kind") == "series":
        from app.studio import series
        parts = d["series"]["parts"]
        out["full_video_skipped"] = series.full_video_skipped(d)
        # every part approved and no full video yet: you can say none is needed
        out["can_skip_full"] = stage != "done" and all(p["status"] in ("done", "joined") for p in parts)
        done = sum(1 for p in parts if p["status"] in ("done", "joined"))
        out["parts"] = [{"k": p["k"], "slug": p.get("slug"), "status": p["status"]} for p in parts]
        out["publish_as"] = d["series"].get("publish_as", "one")
        out["progress"] = 1.0 if stage == "done" else round(done / max(1, len(parts)) * 0.9, 2)
    return out


def in_channel(c: dict, by: dict, cid: Optional[str]) -> bool:
    """Does this card belong to channel `cid`? (None = every channel; a part follows its long video.)"""
    if not cid:
        return True
    ch = c.get("channel_id")
    if not ch and c.get("part_of"):
        ch = (by.get(c["part_of"]["id"]) or {}).get("channel_id")
    return ch == cid


def cards(channel: Optional[str] = None) -> List[dict]:
    """Every project card, or only the ones of one channel profile."""
    out = []
    for p in sorted(storage.PROJECTS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not (p / "project.json").exists() or not storage.valid_slug(p.name):
            continue
        try:
            out.append(card(storage.load(p.name)))
        except Exception:  # noqa: BLE001 - one broken project must not hide the others
            continue
    # a part's attention (e.g. "script ready") is shown on its own card; parts inherit their main's channel
    by = {c["slug"]: c for c in out}
    for c in out:
        if c.get("part_of") and c["part_of"]["id"] in by:
            c["series_title"] = by[c["part_of"]["id"]]["title_hi"] or by[c["part_of"]["id"]]["topic"]
    return [c for c in out if in_channel(c, by, channel)]


def runs(project_cards: List[dict], chats: List[dict], channel: Optional[str] = None) -> dict:
    today = time.strftime("%Y-%m-%d")
    rows = []
    for c in project_cards:
        j = c["job"] or {}
        state = j.get("state")
        if state == "running" or c["queue"]:
            status = "running" if state == "running" else "queued"
        elif state in ("error", "paused", "stopped"):
            status = {"error": "failed", "paused": "paused", "stopped": "stopped"}[state]
        elif c["attention"]:
            status = "waiting"
        else:
            continue
        rows.append({"type": "project", "id": c["slug"], "title": c["title_hi"] or c["topic"], "status": status,
                     "step": j.get("name") or c["stage"], "message": j.get("message") or (c["attention"] or {}).get("text", ""),
                     "progress": (j.get("done", 0) / j["total"]) if j.get("total") else None,
                     "queue": c["queue"], "attention": c["attention"]})
    for ch in chats:
        st = ch.get("state")
        if st in ("planning", "running", "delivering"):
            rows.append({"type": "chat", "id": ch["id"], "title": ch["title"], "status": "running", "step": "BHIM",
                         "message": st, "progress": None})
        elif st == "awaiting_user":
            rows.append({"type": "chat", "id": ch["id"], "title": ch["title"], "status": "waiting", "step": "BHIM",
                         "message": "BHIM needs your answer", "progress": None})
    from app.core import tasks             # the agents (sync, analysis, story scout, Doctor…) run side by side
    agents = tasks.listing(channel or "*")      # one channel: its own agents plus the shared ones
    for t in agents:
        if t["state"] in tasks.ACTIVE or (t["state"] in ("error", "stopped") and time.time() - (t["finished"] or 0) < 86400):
            rows.append({"type": "agent", "id": t["id"], "title": t["title"], "kind": t["kind"], "link": t["link"],
                         "status": {"queued": "queued", "running": "running", "stopped": "stopped"}.get(t["state"], "failed"),
                         "step": AGENT_NAMES.get(t["kind"], t["kind"]), "message": t["error"] or t["message"],
                         "progress": None, "started": t["started"]})
    count = {k: sum(1 for r in rows if r["status"] == k) for k in ("running", "waiting", "queued", "failed", "paused", "stopped")}
    return {"rows": rows, "count": count, "today": today, "agents": agents[:25]}


AGENT_NAMES = {"sync": "YouTube sync", "analyze": "Growth analysis", "stories": "Story scout", "story": "Story research",
               "demand": "Demand map", "selfcheck": "Self-check", "attention": "Attention model", "autopilot": "Autopilot",
               "doctor": "Studio Doctor", "reference": "Video study"}
