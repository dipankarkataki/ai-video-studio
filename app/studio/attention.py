"""The attention model: how long a video, a scene and a picture should be - per genre, from data.

There is no universal "best length" (YouTube itself says to compare a video with others of similar length), so the
model learns it per channel and genre and shows its evidence:
- total length:   the market (median length of the top Hindi videos of the genre in the last 30 days, from the
                  demand map) blended with your own videos (the length bucket with the longest average view
                  duration while keeping ≥ 30% watched). Capped at the studio's 15-minute rule.
- scene length:   from per-scene retention of your linked uploads (the scene-length bucket that loses the fewest
                  viewers per minute), else the studio default of ~28 s per scene.
- picture / beat: how long each picture stays on screen and how often the editor cuts to a new framing - from the
                  pacing of your best-holding scenes, else defaults (slower for eerie/devotional genres).
Own data takes over gradually: weight = n / (n + k) (k = 5 videos for length, 20 scenes for pacing), so a couple of
videos nudge the model and ten or more lead it. Every recompute is stored (attention_model table) to watch it learn.
"""
import json
import statistics
import time
from typing import Dict, List, Optional

from app import db
from app.core.config import STILL_SECONDS, VIDEO_TARGET_MIN
from app.studio import genres, growth, youtube

DEFAULT_SCENE_S = 28.0
SLOW = {"horror", "devotional", "mystery", "history"}
K_VIDEOS, K_SCENES = 5, 20
LEN_BUCKETS = [(0, 4), (4, 8), (8, 12), (12, 16), (16, 999)]
SCENE_BUCKETS = [(0, 20), (20, 35), (35, 50), (50, 999)]
SHOT_BUCKETS = [(0, 8), (8, 12), (12, 16), (16, 999)]


def _bucket(x: float, buckets) -> Optional[tuple]:
    return next((b for b in buckets if b[0] <= x < b[1]), None)


def _blend(own: Optional[float], n: int, k: int, prior: float) -> float:
    if own is None or n <= 0:
        return prior
    w = n / (n + k)
    return w * own + (1 - w) * prior


def _own_videos(genre: str) -> List[dict]:
    """Your long videos of this genre (or the whole channel if none are tagged yet): minutes, % watched, avg view s."""
    if db.enabled():
        rows = db.query(
            """SELECT v.video_id, v.duration_s, v.genre, s.avg_pct, s.avg_view_s, s.views FROM yt_videos v
               JOIN LATERAL (SELECT * FROM yt_video_stats WHERE video_id = v.video_id ORDER BY day DESC LIMIT 1) s ON true
               WHERE NOT v.is_short AND s.avg_pct IS NOT NULL AND v.channel_id = %s""",
            ((youtube.data().get("channel") or {}).get("id") or "",))
    else:
        rows = [{"duration_s": v.get("duration"), "genre": None, "avg_pct": (v.get("a") or {}).get("avg_pct"),
                 "avg_view_s": (v.get("a") or {}).get("avg_view_s"), "views": (v.get("a") or {}).get("views")}
                for v in youtube.data().get("videos", []) if not v.get("short") and (v.get("a") or {}).get("avg_pct") is not None]
    tagged = [r for r in rows if genres.main(r.get("genre") or "") == genres.main(genre)]
    if tagged:
        return tagged
    # untagged uploads count only for the channel's own genre (never judge horror by devotional videos)
    from app.studio import channels
    home = genres.main((channels.get(growth.studio_channel()) or {}).get("genre") or "") if growth.studio_channel() else ""
    return [r for r in rows if not r.get("genre")] if home == genres.main(genre) else []


def _scene_rows(genre: str) -> List[dict]:
    if not db.enabled():
        return []
    return db.query(
        """SELECT s.duration_s, s.avg_shot_s, r.loss_per_min FROM scene_retention r
           JOIN scenes s ON s.project_slug = r.project_slug AND s.scene_id = r.scene_id
           WHERE split_part(coalesce(s.genre, ''), '+', 1) = %s AND r.loss_per_min IS NOT NULL""", (genres.main(genre),))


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


def compute(genre: str) -> dict:
    g = genres.main(genre or genres.DEFAULT_GENRE)
    data, notes = [], []
    # ---- total length
    from app.studio import trends
    dm = (trends.demand().get("genres") or {}).get(g) or {}
    market = dm.get("median_long_minutes")
    prior_len = min(VIDEO_TARGET_MIN, max(3.0, float(market))) if market else 10.0
    if market:
        data.append({"metric": f"median length of the top {genres.get(g)['label']} videos (30 days)", "value": f"{market} min",
                     "source": "YouTube demand map"})
    own = _own_videos(g)
    for r in own:
        r["minutes"] = (r.get("duration_s") or 0) / 60
    med = lambda xs: statistics.median(xs) if xs else 0   # noqa: E731
    best, groups = _best_bucket(
        [r for r in own if r["minutes"] > 0], "minutes", LEN_BUCKETS,
        lambda grp: med([x["avg_view_s"] or 0 for x in grp]) if med([x["avg_pct"] for x in grp]) >= 30
        else med([x["avg_pct"] for x in grp]) / 100, min_n=2)
    own_len = (best[0] + min(best[1], 16)) / 2 if best else None
    for b, grp in sorted(groups.items()):
        data.append({"metric": f"your videos {b[0]}-{b[1] if b[1] < 999 else '+'} min", "value":
                     f"{len(grp)} videos · {med([x['avg_pct'] for x in grp]):.0f}% watched · {med([x['avg_view_s'] or 0 for x in grp]) / 60:.1f} min avg view",
                     "source": "your channel (YouTube Analytics)"})
    total = round(min(VIDEO_TARGET_MIN, max(1.0, _blend(own_len, len(own), K_VIDEOS, prior_len))), 1)
    notes.append(f"length: {'market ' + str(market) + ' min' if market else 'studio default 10 min'}"
                 + (f" blended with your best bucket ({own_len:.0f} min) at weight {len(own)}/{len(own) + K_VIDEOS}" if own_len else
                    f" - your {len(own)} long video(s) aren't enough yet to pick a best length"))
    # ---- scene length and picture pacing
    sc = _scene_rows(g)
    best_s, sgroups = _best_bucket(sc, "duration_s", SCENE_BUCKETS, lambda grp: -med([x["loss_per_min"] for x in grp]))
    own_scene = (best_s[0] + min(best_s[1], 60)) / 2 if best_s else None
    scene_s = round(_blend(own_scene, len(sc), K_SCENES, DEFAULT_SCENE_S))
    for b, grp in sorted(sgroups.items()):
        data.append({"metric": f"scenes {b[0]}-{b[1] if b[1] < 999 else '+'} s", "value":
                     f"{len(grp)} scenes · lose {med([x['loss_per_min'] for x in grp]):.1f} pts/min", "source": "per-scene retention"})
    prior_pic = STILL_SECONDS + (1 if g in SLOW else -2)
    best_p, _ = _best_bucket([x for x in sc if x.get("avg_shot_s")], "avg_shot_s", SHOT_BUCKETS,
                             lambda grp: -med([x["loss_per_min"] for x in grp]))
    own_pic = (best_p[0] + min(best_p[1], 20)) / 2 if best_p else None
    picture_s = round(min(20, max(6, _blend(own_pic, len(sc), K_SCENES, prior_pic))))
    beat_s = 5.5 if g in SLOW else 4.5
    notes.append(f"scenes: {'your data' if own_scene else 'studio default'} ≈ {scene_s} s; pictures ≈ {picture_s} s "
                 f"({'your data blended' if own_pic else 'default'}); a new framing every {beat_s} s "
                 f"({'slower for eerie/devotional' if g in SLOW else 'brisk'})")
    n_own, n_sc = len(own), len(sc)
    conf = "high" if n_own >= 10 and n_sc >= 40 else "medium" if n_own >= 3 or n_sc >= 10 else "low"
    if not data:
        data.append({"metric": "data", "value": "none yet", "source": "connect YouTube and run the demand map"})
    return {"genre": g, "total_min": total, "scene_s": scene_s, "picture_s": picture_s, "beat_s": beat_s,
            "own_videos": n_own, "scenes_measured": n_sc,
            "evidence": {"reasoning": "; ".join(notes) + ". There is no universal best length - YouTube compares each video "
                         "with others of similar length - so the studio learns it from your channel and the current market.",
                         "data": data, "confidence": conf}}


def model(save: bool = False) -> Dict[str, dict]:
    """The model for every genre, for the channel profile in scope."""
    out = {g["id"]: compute(g["id"]) for g in genres.public()}
    if save:
        prof = growth.studio_channel() or ""
        growth._write(f"attention-{prof or 'all'}.json", {"at": time.time(), "genres": out})
        db.executemany(
            """INSERT INTO attention_model (profile, genre, total_min, scene_s, picture_s, beat_s, own_videos, scenes_measured,
                 confidence, evidence) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(prof, g, m["total_min"], m["scene_s"], m["picture_s"], m["beat_s"], m["own_videos"], m["scenes_measured"],
              m["evidence"]["confidence"], json.dumps(m["evidence"], ensure_ascii=False)) for g, m in out.items()])
    return out


def cached(genre: str, profile: Optional[str] = None) -> dict:
    """The last computed model for a genre (fast; used while making videos), computing it if missing."""
    prof = profile if profile is not None else (growth.studio_channel() or "")
    c = growth._read(f"attention-{prof or 'all'}.json", {}) or {}
    m = (c.get("genres") or {}).get(genres.main(genre or genres.DEFAULT_GENRE))
    if m:
        return m
    with growth.scope(prof or None):
        return compute(genre)


def for_prompt(genre: str, profile: Optional[str]) -> str:
    m = cached(genre, profile)
    return (f"ATTENTION TIMING (learned from data, {m['evidence']['confidence']} confidence): scenes of about "
            f"{m['scene_s']} seconds; each picture on screen about {m['picture_s']} s; recommended total length for "
            f"this genre about {m['total_min']} min.")
