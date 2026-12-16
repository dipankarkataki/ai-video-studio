"""The attention model: how long a video, a scene and a picture should be - per genre, from data.

There is no universal "best length" (YouTube itself says to compare a video with others of similar length), so the
model learns it per channel and genre and shows its evidence:
- total length:   the market (median length of the top Hindi videos of the genre in the last 30 days, from the
                  demand map) blended with your own videos (the length bucket with the longest average view
                  duration while keeping ≥ 30% watched). Capped at the studio's 15-minute rule.
- scene length:   from per-scene retention of your linked uploads (the scene-length bucket that loses the fewest
                  viewers per minute), else the studio default of ~28 s per scene.
- picture:        how long each picture stays on screen, learned the same way, else a default.
- beat:           how often the editor cuts to a new framing - fixed per genre, not learned.
Pacing (scene and picture time) is learned only from enough VIDEOS, not scenes: under 5 linked videos with retention
the defaults stand; 5-9 give a provisional, low-confidence figure; 10 or more a stronger one. Each video counts once
(its own median), and a bucket needs 3 videos and something to be compared with, so one unusual video can't steer it.
Own data takes over gradually: weight = n / (n + k) (k = 5 videos for length, 10 videos for pacing). Each change is
stored (attention_model table) to watch it learn.
"""
import json
import math
import statistics
import time
from typing import Dict, List, Optional

from app import db
from app.core.config import STILL_SECONDS, VIDEO_TARGET_MIN
from app.media import frame
from app.studio import genres, growth, storage, youtube

DEFAULT_SCENE_S = 28.0
SLOW = {"horror", "devotional", "mystery", "history"}
K_VIDEOS, K_PACE = 5, 10
MIN_PACE_VIDEOS, STRONG_PACE_VIDEOS, MANY_PACE_VIDEOS = 5, 10, 20
MIN_BUCKET_VIDEOS = 3           # a bucket is judged only when this many different videos have scenes in it
LEN_BUCKETS = [(0, 4), (4, 8), (8, 12), (12, 16), (16, 999)]
# vertical videos are learned on their own: a phone feed holds attention very differently from a long video
TALL_LEN_BUCKETS = [(0, 1), (1, 2), (2, 3), (3, 999)]
TALL_DEFAULT_MIN = 2.0
SCENE_BUCKETS = [(0, 20), (20, 35), (35, 50), (50, 999)]
SHOT_BUCKETS = [(0, 8), (8, 12), (12, 16), (16, 999)]


def _bucket(x: float, buckets) -> Optional[tuple]:
    return next((b for b in buckets if b[0] <= x < b[1]), None)


def _blend(own: Optional[float], n: int, k: int, prior: float) -> float:
    if own is None or n <= 0:
        return prior
    w = n / (n + k)
    return w * own + (1 - w) * prior


def _shapes() -> Dict[str, str]:
    """Video id -> its shape, for the channel in scope (pixels as synced, else the project it was made from)."""
    made = {}
    for row in storage.list_projects():
        try:
            d = storage.load(row["slug"])
        except (OSError, ValueError):
            continue
        if d.get("youtube_id"):
            made[d["youtube_id"]] = d
    return {v["id"]: frame.of_upload(v, made.get(v["id"])) for v in youtube.data().get("videos", []) if v.get("id")}


def _own_videos(genre: str, shape: str = frame.HORIZONTAL, shapes: Optional[dict] = None) -> List[dict]:
    """Your videos of this shape and genre (or the whole channel if none are tagged yet): minutes, % watched, avg view s.
    Horizontal: the long videos. Vertical: every tall video, Shorts included."""
    shapes = _shapes() if shapes is None else shapes
    tall = shape == frame.VERTICAL
    if db.enabled():
        rows = db.query(
            """SELECT v.video_id, v.duration_s, v.genre, s.avg_pct, s.avg_view_s, s.views FROM yt_videos v
               JOIN LATERAL (SELECT * FROM yt_video_stats WHERE video_id = v.video_id ORDER BY day DESC LIMIT 1) s ON true
               WHERE (NOT v.is_short OR %s) AND s.avg_pct IS NOT NULL AND v.channel_id = %s""",
            (tall, (youtube.data().get("channel") or {}).get("id") or ""))
    else:
        rows = [{"video_id": v.get("id"), "duration_s": v.get("duration"), "genre": None, "avg_pct": (v.get("a") or {}).get("avg_pct"),
                 "avg_view_s": (v.get("a") or {}).get("avg_view_s"), "views": (v.get("a") or {}).get("views")}
                for v in youtube.data().get("videos", []) if (tall or not v.get("short")) and (v.get("a") or {}).get("avg_pct") is not None]
    rows = [r for r in rows if shapes.get(r.get("video_id"), frame.HORIZONTAL) == shape]
    tagged = [r for r in rows if genres.main(r.get("genre") or "") == genres.main(genre)]
    if tagged:
        return tagged
    # untagged uploads count only for the channel's own genre (never judge horror by devotional videos)
    from app.studio import channels
    home = genres.main((channels.get(growth.studio_channel()) or {}).get("genre") or "") if growth.studio_channel() else ""
    return [r for r in rows if not r.get("genre")] if home == genres.main(genre) else []


def _scene_rows(genre: str, shape: str = frame.HORIZONTAL, shapes: Optional[dict] = None) -> List[dict]:
    """The latest retention of every scene of every LINKED video of this genre and shape."""
    if not db.enabled():
        return []
    shapes = _shapes() if shapes is None else shapes
    rows = db.query(
        """SELECT DISTINCT ON (r.video_id, r.scene_id) r.video_id, s.duration_s, s.avg_shot_s, r.loss_per_min
           FROM scene_retention r
           JOIN yt_videos v ON v.video_id = r.video_id AND v.project_slug = r.project_slug
           JOIN scenes s ON s.project_slug = r.project_slug AND s.scene_id = r.scene_id
           WHERE split_part(coalesce(s.genre, ''), '+', 1) = %s AND r.loss_per_min IS NOT NULL
           ORDER BY r.video_id, r.scene_id, r.synced_on DESC""", (genres.main(genre),))
    return [r for r in rows if shapes.get(r.get("video_id"), frame.HORIZONTAL) == shape]


def _pace(rows: List[dict], key: str, buckets) -> tuple:
    """(videos with data, the best bucket or None, {bucket: [each video's own median loss]}). Every video counts once."""
    usable = [r for r in rows if r.get("video_id") and (r.get(key) or 0) > 0 and r.get("loss_per_min") is not None
              and math.isfinite(float(r["loss_per_min"]))]
    videos = {r["video_id"] for r in usable}
    per: Dict[tuple, dict] = {}
    for r in usable:
        b = _bucket(float(r[key]), buckets)
        if b:
            per.setdefault(b, {}).setdefault(r["video_id"], []).append(float(r["loss_per_min"]))
    groups = {b: [statistics.median(x) for x in by_video.values()] for b, by_video in per.items()}
    fair = {b: statistics.median(x) for b, x in groups.items() if len(x) >= MIN_BUCKET_VIDEOS}
    best = min(fair, key=fair.get) if len(videos) >= MIN_PACE_VIDEOS and len(fair) >= 2 else None
    return len(videos), best, groups


def _pace_level(n: int, used: bool) -> tuple:
    """(status, confidence) of a pacing figure built from n videos."""
    if n < MIN_PACE_VIDEOS:
        return "default - not enough videos", "low"
    if not used:
        return "default - no clear difference yet", "low"
    if n < STRONG_PACE_VIDEOS:
        return "provisional", "low"
    return "measured", "high" if n >= MANY_PACE_VIDEOS else "medium"


def _best_bucket(rows: List[dict], key: str, buckets, score, min_n: int = 3):
    groups: Dict[tuple, list] = {}
    for r in rows:
        b = _bucket(float(r[key] or 0), buckets)
        if b:
            groups.setdefault(b, []).append(r)
    good = {b: g for b, g in groups.items() if len(g) >= min_n}
    if not good:
        return None, groups
    best = max(good, key=lambda b: score(good[b]))
    return best, groups


def compute(genre: str, shape: str = frame.HORIZONTAL, shapes: Optional[dict] = None) -> dict:
    g = genres.main(genre or genres.DEFAULT_GENRE)
    tall = shape == frame.VERTICAL
    shapes = _shapes() if shapes is None else shapes
    data, notes = [], []
    # ---- total length
    from app.studio import trends
    dm = (trends.demand().get("genres") or {}).get(g) or {}
    market = None if tall else dm.get("median_long_minutes")       # the demand map's median is of long videos
    prior_len = TALL_DEFAULT_MIN if tall else min(VIDEO_TARGET_MIN, max(3.0, float(market))) if market else 10.0
    longest = frame.SHORTS_MAX_S / 60 if tall else VIDEO_TARGET_MIN
    buckets, top = (TALL_LEN_BUCKETS, 3) if tall else (LEN_BUCKETS, 16)
    if market:
        data.append({"metric": f"median length of the top {genres.get(g)['label']} videos (30 days)", "value": f"{market} min",
                     "source": "YouTube demand map"})
    own = _own_videos(g, shape, shapes)
    for r in own:
        r["minutes"] = (r.get("duration_s") or 0) / 60
    med = lambda xs: statistics.median(xs) if xs else 0   # noqa: E731
    best, groups = _best_bucket(
        [r for r in own if r["minutes"] > 0], "minutes", buckets,
        lambda grp: med([x["avg_view_s"] or 0 for x in grp]) if med([x["avg_pct"] for x in grp]) >= 30
        else med([x["avg_pct"] for x in grp]) / 100, min_n=2)
    own_len = (best[0] + min(best[1], top)) / 2 if best else None
    for b, grp in sorted(groups.items()):
        data.append({"metric": f"your videos {b[0]}-{b[1] if b[1] < 999 else '+'} min", "value":
                     f"{len(grp)} videos · {med([x['avg_pct'] for x in grp]):.0f}% watched · {med([x['avg_view_s'] or 0 for x in grp]) / 60:.1f} min avg view",
                     "source": "your channel (YouTube Analytics)"})
    total = round(min(longest, max(0.5 if tall else 1.0, _blend(own_len, len(own), K_VIDEOS, prior_len))), 1)
    notes.append(f"length: {'market ' + str(market) + ' min' if market else f'studio default {prior_len:g} min'}"
                 + (f" blended with your best bucket ({own_len:.0f} min) at weight {len(own)}/{len(own) + K_VIDEOS}" if own_len else
                    f" - your {len(own)} {'vertical' if tall else 'long'} video(s) aren't enough yet to pick a best length"))
    # ---- scene length and picture pacing
    sc = _scene_rows(g, shape, shapes)
    n_vid, best_s, sgroups = _pace(sc, "duration_s", SCENE_BUCKETS)
    own_scene = (best_s[0] + min(best_s[1], 60)) / 2 if best_s else None
    scene_s = round(_blend(own_scene, n_vid, K_PACE, DEFAULT_SCENE_S))
    for b, medians in sorted(sgroups.items()):
        data.append({"metric": f"scenes {b[0]}-{b[1] if b[1] < 999 else '+'} s", "value":
                     f"{len(medians)} video(s) · typical loss {med(medians):.1f} pts/min", "source": "per-scene retention, one vote per video"})
    prior_pic = STILL_SECONDS + (1 if g in SLOW else -2)
    n_pic, best_p, _ = _pace(sc, "avg_shot_s", SHOT_BUCKETS)
    own_pic = (best_p[0] + min(best_p[1], 20)) / 2 if best_p else None
    picture_s = round(min(20, max(6, _blend(own_pic, n_pic, K_PACE, prior_pic))))
    beat_s = 5.5 if g in SLOW else 4.5
    n_own, n_sc = len(own), len(sc)
    length = {"videos": n_own, "confidence": "high" if n_own >= 10 else "medium" if n_own >= 3 else "low"}
    scene_status, scene_conf = _pace_level(n_vid, bool(best_s))
    pic_status, pic_conf = _pace_level(n_pic, bool(best_p))
    pacing = {"videos": n_vid, "scenes": n_sc, "status": scene_status, "confidence": scene_conf,
              "picture_videos": n_pic, "picture_status": pic_status, "picture_confidence": pic_conf}
    notes.append(f"scenes ≈ {scene_s} s ({scene_status}; {n_vid} video(s), {n_sc} scenes, {scene_conf} confidence); "
                 f"pictures ≈ {picture_s} s ({pic_status}; {n_pic} video(s), {pic_conf} confidence); "
                 f"pacing is learned from {MIN_PACE_VIDEOS} videos up; a new framing every {beat_s} s "
                 f"({'slower for eerie/devotional' if g in SLOW else 'brisk'}, fixed)")
    rank = ("low", "medium", "high")
    conf = min(length["confidence"], scene_conf, key=rank.index)
    if not data:
        data.append({"metric": "data", "value": "none yet", "source": "connect YouTube and run the demand map"})
    return {"genre": g, "shape": shape, "total_min": total, "scene_s": scene_s, "picture_s": picture_s, "beat_s": beat_s,
            "own_videos": n_own, "scenes_measured": n_sc,
            "evidence": {"length": length, "pacing": pacing,
                         "reasoning": "; ".join(notes) + ". There is no universal best length - YouTube compares each video "
                         "with others of similar length - so the studio learns it from your channel and the current market.",
                         "data": data, "confidence": conf}}


def _differs(m: dict, row: Optional[dict]) -> bool:
    if not row:
        return True
    numbers = ("total_min", "scene_s", "picture_s", "beat_s")            # stored as REAL: compare rounded
    return (any(round(float(row[k] or 0), 2) != round(float(m[k]), 2) for k in numbers)
            or any(row[k] != m[k] for k in ("own_videos", "scenes_measured"))
            or row["confidence"] != m["evidence"]["confidence"] or row["evidence"] != m["evidence"])


def model(save: bool = False) -> Dict[str, dict]:
    """The model for every genre, for the channel profile in scope."""
    shapes = _shapes()
    out = {g["id"]: compute(g["id"], frame.HORIZONTAL, shapes) for g in genres.public()}
    if save:
        prof = growth.studio_channel() or ""
        tall = {g["id"]: compute(g["id"], frame.VERTICAL, shapes) for g in genres.public()}
        growth._write(f"attention-{prof or 'all'}.json", {"at": time.time(), "genres": out, "vertical": tall})
        _history(prof, out)
        if any(m["own_videos"] for m in tall.values()):     # nothing to remember until a vertical video exists
            _history(f"{prof}|vertical", tall)          # its own history: the table needs no new column
    return out


def _history(prof: str, out: dict) -> None:
    """Keep what changed since the last round (database only)."""
    if not db.enabled():
        return
    last = {r["genre"]: r for r in db.query(
        """SELECT DISTINCT ON (genre) genre, total_min, scene_s, picture_s, beat_s, own_videos, scenes_measured,
             confidence, evidence FROM attention_model WHERE profile = %s ORDER BY genre, computed_at DESC""", (prof,))}
    changed = {g: m for g, m in out.items() if _differs(m, last.get(g))}      # history of changes, not of rounds
    db.executemany(
        """INSERT INTO attention_model (profile, genre, total_min, scene_s, picture_s, beat_s, own_videos, scenes_measured,
             confidence, evidence) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        [(prof, g, m["total_min"], m["scene_s"], m["picture_s"], m["beat_s"], m["own_videos"], m["scenes_measured"],
          m["evidence"]["confidence"], json.dumps(m["evidence"], ensure_ascii=False)) for g, m in changed.items()])


def cached(genre: str, profile: Optional[str] = None, shape: str = frame.HORIZONTAL) -> dict:
    """The last computed model for a genre (fast; used while making videos), computing it if missing."""
    prof = profile if profile is not None else (growth.studio_channel() or "")
    c = growth._read(f"attention-{prof or 'all'}.json", {}) or {}
    key = "vertical" if shape == frame.VERTICAL else "genres"
    m = (c.get(key) or {}).get(genres.main(genre or genres.DEFAULT_GENRE))
    if m:
        return m
    with growth.scope(prof or None):
        return compute(genre, shape)


def for_prompt(genre: str, profile: Optional[str], shape: str = frame.HORIZONTAL) -> str:
    m = cached(genre, profile, shape)
    pace = m["evidence"].get("pacing") or {}
    basis = (f"{pace['status']}, {pace['videos']} video(s), {pace['confidence']} confidence" if pace
             else f"{m['evidence']['confidence']} confidence")
    length = m["evidence"].get("length") or {}
    return (f"ATTENTION TIMING: scenes of about {m['scene_s']} seconds, each picture on screen about {m['picture_s']} s "
            f"({basis}); recommended total length for this genre about {m['total_min']} min"
            + (f" ({length['videos']} of your videos, {length['confidence']} confidence)." if length else "."))
