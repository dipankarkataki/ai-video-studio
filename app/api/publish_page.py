"""The Publish page: every video of the active channel that is ready to go out, waiting for its final approval,
scheduled or already published - with its destination YouTube channel and upload state."""
import time

from fastapi import APIRouter

from app.studio import cost_review, growth, series, storage, uploader

router = APIRouter()


def _status(d: dict) -> dict:
    up = (d.get("uploads") or {}).get("video") or {}
    job = d.get("job") or {}
    if (job.get("state") == "running" and job.get("name") == "upload") or "upload" in (d.get("queue") or []):
        return {"state": "uploading", "label": job.get("message") or "Uploading…"}
    if up.get("video_id"):
        when = up.get("publish_at")
        if when and when > time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()):
            return {"state": "scheduled", "label": "Scheduled", "at": when, "url": up["url"]}
        return {"state": "published", "label": up.get("privacy", "uploaded").capitalize(), "url": up["url"],
                "privacy": up.get("privacy")}
    if up.get("session"):
        return {"state": "paused", "label": "Upload interrupted - continue"}
    return {"state": "ready", "label": "Ready"}


@router.get("/api/publish")
def publish_list():
    cid = growth.studio_channel()
    ready, almost, out = [], [], []
    for p in storage.list_projects():
        if cid and p.get("channel_id") != cid:
            continue
        try:
            d = storage.load(p["slug"])
        except FileNotFoundError:
            continue
        main = None
        if d.get("part_of") and storage.project_dir(d["part_of"]["id"]).exists():
            main = storage.load(d["part_of"]["id"])
            if not series.is_episodes(main.get("series")) and not series.full_video_skipped(main):
                continue                       # joined parts are published as the complete video
        if d.get("kind") == "series" and d.get("stage") != "done":
            continue                           # listed once its full video is made; episodes are also listed one by one
        f = d.get("final") or {}
        title = (f.get("youtube") or {}).get("title") or (d.get("script") or {}).get("title_hi") or d.get("topic")
        item = {"slug": d["slug"], "title": title, "duration": f.get("duration"), "stage": d.get("stage"),
                "thumb": f"/files/{d['slug']}/{f['thumbnail_title']}" if f.get("thumbnail_title") else None,
                "launch": (f.get("launch") or {}).get("score"), "part": d.get("part_of"),
                "series_title": (main or {}).get("topic"), "updated": p.get("updated", 0), "cost": cost_review.brief(d),
                "shorts": [{"n": i + 1, "title": s["title_hi"], "seconds": s["seconds"],
                            "uploaded": ((d.get("uploads") or {}).get(f"short-{i + 1}") or {}).get("url")}
                           for i, s in enumerate(f.get("shorts") or [])]}
        if d.get("stage") == "done" and f.get("youtube"):
            dest = uploader.destination(d)
            item.update(status=_status(d), destination=(dest or {}).get("title"),
                        can_upload=bool(dest and dest.get("can_upload")),
                        kids=uploader.genres.has(d["settings"].get("genre", ""), "kids"))
            (out if item["status"]["state"] in ("scheduled", "published") else ready).append(item)
        elif d.get("stage") == "review" and f.get("video"):
            almost.append(item)
    by_part = lambda x: ((x.get("series_title") or ""), (x.get("part") or {}).get("k", 0))  # noqa: E731
    return {"channel": cid, "ready": sorted(ready, key=by_part), "almost": almost,
            "done": sorted(out, key=lambda x: -x["updated"]), "cost_total": cost_review.overview()}
