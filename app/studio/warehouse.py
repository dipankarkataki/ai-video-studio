"""Fills the studio database from what the studio already knows: YouTube syncs (per channel), every studio video's
scene timings and pacing, per-scene retention of linked uploads, demand-map snapshots and the AI cost ledger.
Idempotent (upserts) - safe to run after every sync. Does nothing when the database is off."""
import json
import time
from datetime import date

from app import db
from app.core import costs, logs
from app.studio import growth, storage, youtube

log = logs.get("warehouse")


def ingest_channel() -> int:
    """The YouTube data of the channel in scope (growth.scope) + per-scene retention of linked uploads."""
    if not db.enabled() or not youtube.connected():
        return 0
    data = youtube.data()
    ch = (data.get("channel") or {}).get("id")
    if not ch:
        return 0
    today = date.today()
    for d in growth._owned():               # a link removed while the database was off
        for vid in d.get("youtube_rejected") or []:
            unlink(vid, d["slug"])
    links = growth.link_projects()
    vids = data.get("videos", [])
    db.executemany(
        """INSERT INTO yt_videos (video_id, channel_id, title, published, duration_s, is_short, project_slug, genre)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (video_id) DO UPDATE SET title=EXCLUDED.title, duration_s=EXCLUDED.duration_s, is_short=EXCLUDED.is_short,
             project_slug=COALESCE(EXCLUDED.project_slug, yt_videos.project_slug), genre=COALESCE(EXCLUDED.genre, yt_videos.genre)""",
        [(v["id"], ch, v["title"], v.get("published") or None, v.get("duration"), bool(v.get("short")), links.get(v["id"]),
          _genre(links.get(v["id"]))) for v in vids])
    db.executemany(
        """INSERT INTO yt_video_stats (video_id, day, views, minutes, avg_view_s, avg_pct, subs, likes, comments, impressions, ctr)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (video_id, day) DO UPDATE SET views=EXCLUDED.views, minutes=EXCLUDED.minutes, avg_view_s=EXCLUDED.avg_view_s,
             avg_pct=EXCLUDED.avg_pct, subs=EXCLUDED.subs, likes=EXCLUDED.likes, comments=EXCLUDED.comments,
             impressions=EXCLUDED.impressions, ctr=EXCLUDED.ctr""",
        [(v["id"], today, (v.get("a") or {}).get("views", v.get("views")), (v.get("a") or {}).get("minutes"),
          (v.get("a") or {}).get("avg_view_s"), (v.get("a") or {}).get("avg_pct"), (v.get("a") or {}).get("subs"),
          v.get("likes"), v.get("comments"), (v.get("reach") or {}).get("impressions"), (v.get("reach") or {}).get("ctr"))
         for v in vids])
    db.executemany(
        """INSERT INTO yt_retention (video_id, synced_on, ratio, watch, relative) VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT DO NOTHING""",
        [(v["id"], today, p[0], p[1], p[2]) for v in vids for p in (v.get("retention") or [])])
    db.executemany("UPDATE yt_video_stats SET subs_lost=%s WHERE video_id=%s AND day=%s",
                   [((v.get("a") or {}).get("subs_lost"), v["id"], today) for v in vids if "subs_lost" in (v.get("a") or {})])
    db.executemany(
        """INSERT INTO yt_video_sources (video_id, day, kind, name, views) VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT (video_id, day, kind, name) DO UPDATE SET views=EXCLUDED.views""",
        [(v["id"], today, kind, name, views) for v in vids
         for kind, pairs in (("traffic", v.get("traffic") or []), ("subscribed", list((v.get("subscribed") or {}).items())))
         for name, views in pairs])
    _scene_retention(vids, links, lambda v: today)
    return len(vids)


def unlink(video_id: str, slug: str) -> None:
    """A link was removed: delete only what was derived from THAT video-and-project pair. Daily stats, retention
    curves and the scene timings are kept."""
    if not db.enabled():
        return
    db.execute("DELETE FROM scene_retention WHERE video_id = %s AND project_slug = %s", (video_id, slug))
    db.execute("UPDATE yt_videos SET project_slug = NULL, genre = NULL WHERE video_id = %s AND project_slug = %s", (video_id, slug))


def _scene_retention(vids, links, day_of) -> int:
    """How many viewers each scene of a linked upload kept."""
    rows = []
    for v in vids:
        slug = links.get(v["id"])
        if slug and v.get("retention") and storage.project_dir(slug).exists():
            for dr in growth.scene_drops(v, storage.load(slug)):
                rows.append((v["id"], slug, dr["scene"], day_of(v), dr["start_watch"], dr["end_watch"], dr["per_min"]))
    db.executemany(
        """INSERT INTO scene_retention (video_id, project_slug, scene_id, synced_on, start_watch, end_watch, loss_per_min)
           VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (video_id, scene_id, synced_on) DO UPDATE SET
             start_watch=EXCLUDED.start_watch, end_watch=EXCLUDED.end_watch, loss_per_min=EXCLUDED.loss_per_min""", rows)
    return len(rows)


def backfill_links() -> dict:
    """Only what a link adds, from the data already on disk: the video's project and genre, and its scene retention.
    Daily statistics, retention curves and everything else are left exactly as they are."""
    if not db.enabled():
        return {"linked": 0, "scene_rows": 0}
    links = growth.link_projects()
    vids = youtube.data().get("videos", [])
    db.executemany("UPDATE yt_videos SET project_slug = %s, genre = %s WHERE video_id = %s",
                   [(slug, _genre(slug), vid) for vid, slug in links.items()])
    n = _scene_retention(vids, links, lambda v: date.fromtimestamp(v.get("retention_at") or time.time()))
    return {"linked": len(links), "scene_rows": n}


def _genre(slug):
    if not slug or not storage.project_dir(slug).exists():
        return None
    return (storage.load(slug).get("settings") or {}).get("genre")


def ingest_scenes() -> int:
    """Timing and pacing of every scene of every studio video that has a voice-over."""
    if not db.enabled():
        return 0
    rows = []
    for p in storage.list_projects():
        try:
            d = storage.load(p["slug"])
        except FileNotFoundError:
            continue
        sc = (d.get("script") or {}).get("scenes") or []
        if not sc or not any(s.get("scene_duration") for s in sc):
            continue
        tl = {t["id"]: t for t in growth.scene_timeline(d)}
        total = max(1.0, sum(float(s.get("scene_duration") or 0) for s in sc))
        for s in sc:
            t = tl.get(s["id"]) or {}
            shots = len(s.get("shots") or [])
            dur = float(s.get("scene_duration") or 0)
            lines = sum(1 for b in s.get("beats") or [] if b.get("kind", "line") == "line")
            rows.append((d["slug"], s["id"], (d.get("settings") or {}).get("genre"), t.get("start"), t.get("end"), dur,
                         shots, round(dur / shots, 2) if shots else None, lines, len((s.get("narration_hi") or "").split()),
                         round((t.get("start") or 0) / total, 3)))
    return db.executemany(
        """INSERT INTO scenes (project_slug, scene_id, genre, start_s, end_s, duration_s, shots, avg_shot_s, lines, words, position)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (project_slug, scene_id) DO UPDATE SET
             genre=EXCLUDED.genre, start_s=EXCLUDED.start_s, end_s=EXCLUDED.end_s, duration_s=EXCLUDED.duration_s,
             shots=EXCLUDED.shots, avg_shot_s=EXCLUDED.avg_shot_s, lines=EXCLUDED.lines, words=EXCLUDED.words,
             position=EXCLUDED.position""", rows)


def ingest_demand() -> int:
    from app.studio import trends
    d = trends.demand()
    if not db.enabled() or not d.get("at"):
        return 0
    day = date.fromtimestamp(d["at"])
    status = {g["genre"]: g["status"] for g in (d.get("analysis") or {}).get("genres", [])}
    rows = [(day, k, kind, s.get("median_per_day"), s.get("supply_30d"), s.get("momentum"), s.get("top3_share"),
             s.get("shorts_share"), s.get("median_long_minutes"), s.get("saturation"), status.get(k))
            for kind, group in (("genre", d.get("genres") or {}), ("format", d.get("formats") or {})) for k, s in group.items()]
    return db.executemany(
        """INSERT INTO demand_snapshots (scanned_on, key, kind, median_per_day, supply, momentum, top3_share, shorts_share,
             median_long_minutes, saturation, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (scanned_on, key) DO UPDATE SET median_per_day=EXCLUDED.median_per_day, supply=EXCLUDED.supply,
             momentum=EXCLUDED.momentum, top3_share=EXCLUDED.top3_share, shorts_share=EXCLUDED.shorts_share,
             median_long_minutes=EXCLUDED.median_long_minutes, saturation=EXCLUDED.saturation, status=EXCLUDED.status""", rows)


def ingest_costs() -> int:
    if not db.enabled():
        return 0
    last = (db.query("SELECT extract(epoch FROM max(at)) AS t FROM ai_costs") or [{}])[0].get("t") or 0
    stop = costs.open_since() or float("inf")      # a call with no outcome yet is copied once it has one
    rows = [(time.strftime("%Y-%m-%d %H:%M:%S+00", time.gmtime(e["at"])), e.get("project"), e.get("step"), e.get("model"),
             e.get("kind"), e.get("in"), e.get("out"), e.get("usd"), e.get("note"),
             json.dumps({**e["run"], **({"answer": e["answer"]} if e.get("answer") else {})}) if e.get("run") else None)
            for e in costs.entries()
            if float(last) < e["at"] < stop]
    return db.executemany(
        """INSERT INTO ai_costs (at, project, step, model, kind, tokens_in, tokens_out, usd, note, run)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", rows)


def ingest_predictions() -> int:
    """Copy each video's prediction. A frozen row is never changed again."""
    if not db.enabled():
        return 0
    rows = []
    for row in storage.list_projects():
        try:
            p = storage.load(row["slug"]).get("prediction")
        except (OSError, ValueError):
            continue
        if p:
            rows.append((row["slug"], time.strftime("%Y-%m-%d %H:%M:%S+00", time.gmtime(p["at"])), p.get("overall"),
                         p.get("retention_30s"), p.get("avg_view_percent"), p.get("confidence"), p.get("model"),
                         p.get("reviewer_version"), bool(p.get("frozen")), json.dumps(p)))
    return db.executemany(
        """INSERT INTO predictions (project, at, overall, retention_30s, avg_view_percent, confidence, model,
               reviewer_version, frozen, data) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (project) DO UPDATE SET at=excluded.at, overall=excluded.overall, retention_30s=excluded.retention_30s,
               avg_view_percent=excluded.avg_view_percent, confidence=excluded.confidence, model=excluded.model,
               reviewer_version=excluded.reviewer_version, frozen=excluded.frozen, data=excluded.data
           WHERE NOT predictions.frozen""", rows) if rows else 0


def sync_all() -> dict:
    """Everything, for every channel profile (run after syncs and by the autopilot)."""
    if not db.enabled():
        return {"db": False}
    from app.studio import channels
    out = {"scenes": ingest_scenes(), "demand": ingest_demand(), "costs": ingest_costs(),
           "predictions": ingest_predictions(), "videos": 0}
    for cid in [c["id"] for c in channels.list_all() if growth.yt_for(c["id"])] or [None]:
        with growth.scope(cid):
            out["videos"] += ingest_channel()
    log.info("warehouse: %s", json.dumps(out))
    return out
