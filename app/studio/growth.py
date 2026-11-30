"""The growth agents: they read what really happens on YouTube and make every next video better.

- Linker       matches studio videos to their YouTube uploads (by title), so results map back to scenes.
- Analyst      studies the whole channel (views, % watched, retention curves, click-through, search terms, audience)
               and writes: what works, what doesn't, lessons for the playbook, what to make next, what to fix.
- Trend scout  searches the web (Google Search grounding) for what Hindi audiences are watching/searching now and
               the events coming up - works even before YouTube is connected.
- Post-mortem  per published video: predicted impact vs real retention, where viewers left (mapped to the scene).
- Report card  the studio's honest look at its own work: auto-fixes, rejections, revisions, prediction accuracy.
- Inspector    recurring picture problems become studio-wide visual rules (self-repair).

Everything lands in workspace/growth/ and the playbook (app/studio/playbook.py), which every AI step reads.
"""
import contextvars
import difflib
import json
import re
import time
from contextlib import contextmanager
from typing import Dict, List, Optional

from app.core import costs, logs
from app.core.config import ROOT
from app.studio import genres, playbook, storage, youtube

DIR = ROOT / "workspace" / "growth"
log = logs.get("growth")


def _read(name: str, default=None):
    try:
        return json.loads((DIR / name).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def _write(name: str, data) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / (name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DIR / name)


def settings() -> dict:
    return _read("settings.json", {}) or {}


# The channel profile the whole studio is looking at (the switcher). None = all channels.
_profile: contextvars.ContextVar = contextvars.ContextVar("profile", default="__saved__")


def active() -> Optional[str]:
    from app.studio import channels
    s = settings().get("active")
    return s if s and channels.get(s) else None


def set_active(cid: Optional[str]) -> None:
    s = settings()
    s["active"] = cid or None
    _write("settings.json", s)


def studio_channel() -> Optional[str]:
    """The channel profile in scope: the switcher's choice, or the profile a background job works for."""
    p = _profile.get()
    return active() if p == "__saved__" else p


def yt_for(cid: Optional[str]) -> Optional[str]:
    """The YouTube channel a profile is linked to (its own link, else the only connected channel)."""
    from app.studio import channels
    accs = youtube.accounts()
    linked = (channels.get(cid) or {}).get("youtube_channel_id") if cid else None
    if linked and any(a["id"] == linked for a in accs):
        return linked
    if cid:
        return accs[0]["id"] if len(accs) == 1 else None
    return next((a["id"] for a in accs if a.get("primary")), None)


@contextmanager
def scope(cid: Optional[str]):
    """Work as channel profile `cid`: its YouTube channel, its videos, its insights and playbook."""
    t1 = _profile.set(cid or None)
    with youtube.use(yt_for(cid)):
        try:
            yield
        finally:
            _profile.reset(t1)


def _ins_name() -> str:
    cid = studio_channel()
    return f"insights-{cid}.json" if cid else "insights.json"


def _mine(p: dict) -> bool:
    """Is this project part of the profile in scope?"""
    cid = studio_channel()
    return not cid or (p.get("channel_id") or (p.get("settings") or {}).get("channel_id")) == cid


# ------------------------------------------------------------------ linking studio videos ↔ YouTube uploads

def _norm(t: str) -> str:
    return re.sub(r"[\W_]+", " ", (t or "").lower()).strip()


def _project_titles(d: dict) -> List[str]:
    yt = (d.get("final") or {}).get("youtube") or {}
    return [t for t in [yt.get("title"), *(yt.get("title_options") or []), (d.get("script") or {}).get("title_hi"),
                        d.get("topic")] if t]


def link_projects() -> Dict[str, str]:
    """{youtube video id: project slug}. Keeps manual links; matches finished videos by title (≥ 0.82 similar)."""
    vids = youtube.data().get("videos", [])
    out: Dict[str, str] = {}
    projects = [p for p in storage.list_projects() if not p.get("part_of") and _mine(p)]
    for p in projects:
        d = storage.load(p["slug"])
        if d.get("youtube_id"):
            out[d["youtube_id"]] = p["slug"]
    taken = set(out)
    for p in projects:
        d = storage.load(p["slug"])
        if d.get("youtube_id") or d.get("stage") != "done":
            continue
        titles = [_norm(t) for t in _project_titles(d)]
        best, score = None, 0.0
        for v in vids:
            if v["id"] in taken:
                continue
            s = max((difflib.SequenceMatcher(None, t, _norm(v["title"])).ratio() for t in titles), default=0)
            if s > score:
                best, score = v, s
        if best and score >= 0.82:
            out[best["id"]] = p["slug"]
            taken.add(best["id"])
            storage.update(p["slug"], lambda x, vid=best["id"]: x.__setitem__("youtube_id", vid))
    return out


def link(slug: str, video_id: Optional[str]) -> None:
    storage.update(slug, lambda x: x.__setitem__("youtube_id", video_id or None))


# ------------------------------------------------------------------ reading a retention curve

def _watch_at(curve: List[list], ratio: float) -> Optional[float]:
    if not curve:
        return None
    return min(curve, key=lambda p: abs(p[0] - ratio))[1]


def scene_timeline(d: dict) -> List[dict]:
    """Where each scene starts and ends in the published video (after the intro)."""
    t = float((d.get("final") or {}).get("intro_seconds") or 0)
    out = []
    for sc in (d.get("script") or {}).get("scenes", []):
        dur = float(sc.get("scene_duration") or 0)
        out.append({"id": sc["id"], "start": t, "end": t + dur, "text": (sc.get("narration_hi") or "")[:140],
                    "part": sc.get("part")})
        t += dur
    return out


def retention_story(video: dict, d: Optional[dict]) -> dict:
    """The key facts of a retention curve: % at 30 s, at the middle, at the end, and the scenes that lost most."""
    curve, dur = video.get("retention") or [], max(1, video.get("duration") or 1)
    if not curve:
        return {}
    r30 = _watch_at(curve, min(1.0, 30 / dur))
    out = {"at_30s": round(100 * r30) if r30 is not None else None,
           "at_half": round(100 * (_watch_at(curve, 0.5) or 0)), "at_end": round(100 * (_watch_at(curve, 0.95) or 0)),
           "vs_similar": round(sum(p[2] for p in curve) / len(curve), 2)}
    if d:
        out["worst_scenes"] = sorted(scene_drops(video, d), key=lambda x: -x["per_min"])[:4]
    return out


def scene_drops(video: dict, d: dict) -> List[dict]:
    """Every scene of a linked video: viewers at its start and end, and points lost per minute."""
    curve, dur = video.get("retention") or [], max(1, video.get("duration") or 1)
    drops = []
    for sc in scene_timeline(d) if curve else []:
        a, b = _watch_at(curve, sc["start"] / dur), _watch_at(curve, min(1.0, sc["end"] / dur))
        if a is None or b is None or sc["end"] <= sc["start"]:
            continue
        per_min = (a - b) / ((sc["end"] - sc["start"]) / 60)
        drops.append({"scene": sc["id"], "start_watch": a, "end_watch": b, "lost_pct": round(100 * (a - b), 1),
                      "per_min": round(100 * per_min, 1), "start_s": round(sc["start"]), "text": sc["text"]})
    return drops


def video_rows() -> List[dict]:
    links = link_projects()
    rows = []
    for v in youtube.data().get("videos", []):
        slug = links.get(v["id"])
        d = storage.load(slug) if slug and storage.project_dir(slug).exists() else None
        imp = ((d or {}).get("review") or {}).get("impact") or {}
        a, reach = v.get("a") or {}, v.get("reach") or {}
        rows.append({
            "id": v["id"], "title": v["title"], "published": v["published"], "thumb": v.get("thumb"),
            "duration": v.get("duration"), "short": v.get("short"),
            "views": a.get("views", v.get("views")), "avg_pct": a.get("avg_pct"), "minutes": a.get("minutes"),
            "subs": a.get("subs"), "likes": v.get("likes"), "comments": v.get("comments"),
            "ctr": reach.get("ctr"), "impressions": reach.get("impressions"),
            "retention": retention_story(v, d), "curve": [p[1] for p in (v.get("retention") or [])][::4],
            "slug": slug, "genre": ((d or {}).get("settings") or {}).get("genre"),
            "predicted": {"overall": imp.get("overall"), "avg_pct": imp.get("avg_view_percent"),
                          "at_30s": imp.get("retention_30s")} if imp else None,
            "postmortem": (d or {}).get("postmortem"),
        })
    return rows


# ------------------------------------------------------------------ the studio's report card (no AI)

def report_card() -> dict:
    """How well is the studio itself doing? Counts from every project's record."""
    fixed, kinds, rejected_imgs, revisions, finished, predicted_vs_real = 0, {}, 0, 0, 0, []
    for p in storage.list_projects():
        if not _mine(p):
            continue
        try:
            d = storage.load(p["slug"])
        except FileNotFoundError:
            continue
        finished += d.get("stage") == "done"
        revisions += max(0, (d.get("script_version") or 1) - 1)
        for sh in storage.all_shots(d) if d.get("script") else []:
            q = sh.get("qa") or {}
            if q.get("auto_fixed"):
                fixed += 1
                for k in re.findall(r"(duplicate person|wrong people count|out of place|text in image|anatomy|wrong subject)",
                                    q["auto_fixed"]):
                    kinds[k] = kinds.get(k, 0) + 1
        rejected_imgs += sum(1 for e in d.get("log", []) if "image of shot" in e.get("event", "") and "deleted" in e.get("event", "").lower())
        pm = d.get("postmortem") or {}
        if pm.get("predicted_avg_pct") is not None and pm.get("real_avg_pct") is not None:
            predicted_vs_real.append(pm["real_avg_pct"] - pm["predicted_avg_pct"])
    spend = costs.summary()
    return {"finished_videos": finished, "auto_fixed_pictures": fixed, "auto_fix_kinds": kinds,
            "pictures_rejected_by_you": rejected_imgs, "script_rewrites": revisions,
            "prediction_bias": round(sum(predicted_vs_real) / len(predicted_vs_real), 1) if predicted_vs_real else None,
            "predictions_checked": len(predicted_vs_real), "spend": spend}


# ------------------------------------------------------------------ self-repair from the picture inspector

INSPECTOR_RULES = {
    "duplicate_person": "Never show the same person twice in one picture; prefer one or two people per frame.",
    "wrong_people_count": "State the exact number of people in every picture and keep extras out unless needed.",
    "out_of_place": "Only props and light sources that really exist in the place and era (no lanterns in cars, no fog indoors).",
    "text_in_image": "No signs, papers, screens or books with readable writing in the frame.",
    "anatomy": "Keep hands simple and partly out of frame; avoid complex finger poses.",
    "wrong_subject": "Each picture shows exactly what its words are about - the named person or object, clearly.",
}


def learn_from_inspector(problems: List[dict]) -> None:
    for p in problems:
        rule = INSPECTOR_RULES.get(p.get("kind"))
        if rule:
            playbook.add(None, "visuals", rule, evidence=f"inspector: {p.get('detail', '')[:200]}",
                         confidence=0.4, source="inspector")


# ------------------------------------------------------------------ the AI agents

TREND_SYSTEM = """You are a YouTube trend scout for Hindi channels in India. Search the web for what Hindi audiences
are watching and searching right now in the given genres, and for events in the next 30 days (festivals, anniversaries,
releases, seasons) that make a topic timely. Report concrete, current topics with the evidence you found, in English
(Hindi names in Roman letters)."""

TREND_SCHEMA = {"type": "object", "properties": {"trends": {"type": "array", "items": {"type": "object", "properties": {
    "topic": {"type": "string"}, "why_now": {"type": "string"}, "evidence": {"type": "string"},
    "genre": {"type": "string"}}, "required": ["topic", "why_now", "evidence", "genre"]}}}, "required": ["trends"]}


def scout(genre_ids: List[str]) -> List[dict]:
    """Current trends and upcoming events for these genres (Google Search grounded; ~2 text calls)."""
    from google.genai import types

    from app.ai import llm
    labels = ", ".join(genres.get(g)["label"] for g in genre_ids) or "stories, mythology, mystery, facts"
    today = time.strftime("%d %B %Y")
    resp = llm._generate(f"Today is {today}. Genres: {labels}. Find 8-12 topics.", TREND_SYSTEM, "medium",
                         tools=[types.Tool(google_search=types.GoogleSearch())])
    res = llm._json("Turn these research notes into a list of trends. Keep only concrete topics with evidence.",
                    resp.text or "", TREND_SCHEMA, effort="low", max_tokens=8000)
    trends = res.get("trends", [])[:12]
    _write("trends.json", {"at": time.time(), "genres": genre_ids, "trends": trends})
    return trends


ANALYST_SYSTEM = """You are the head of growth for a Hindi YouTube channel made with an AI video studio (narrated
stories and explainers made of still pictures with camera moves, voice-over, music and effects).
Study the data like the best YouTube strategists: click-through (title + thumbnail), first-30-second retention (hook),
average % watched (pacing, structure), where viewers leave (mapped to scenes when available), subscribers gained
per view, what search terms bring viewers, which topics/genres/lengths outperform the channel's own average, what
viewers ask for in the comments, and competitor outliers (videos far above their channel's median = proven demand -
adapt the idea with your own angle, never copy).
LANGUAGE: every insight, lesson, fix, reasoning and summary in clear English; quote Hindi video titles in Hinglish
(Roman letters); only title_hi / topic_hi are Devanagari.
Be specific and evidence-based: EVERY insight, fix, idea and experiment carries evidence - the reasoning plus the
exact numbers it rests on, each with its source (a video title, the channel report, the demand map, a trend). Use
ONLY numbers present in the data; never invent or round up numbers. Prefer patterns seen in several videos; with
few videos say so and mark low confidence. Use the YouTube demand map to see which genres are rising, saturated or
open, what is overdone, and which new genres/formats are worth exploring after a genre saturates. Lessons must be concrete instructions the script writer, storyboard artist, title
writer or editor can follow in the next video. Suggest next videos that combine what works with real demand
(search terms, trends) - specific topics, not themes. Honest, never flattering. If there is little data, say so and
suggest experiments that will teach the most."""

EVIDENCE = {"type": "object", "description": "Why - the data and the reasoning. Never invent numbers.", "properties": {
    "reasoning": {"type": "string"},
    "data": {"type": "array", "items": {"type": "object", "properties": {
        "metric": {"type": "string"}, "value": {"type": "string"},
        "source": {"type": "string", "description": "Which video / report / dataset the number comes from"}},
        "required": ["metric", "value", "source"]}},
    "confidence": {"type": "string", "enum": ["high", "medium", "low"]}},
    "required": ["reasoning", "data", "confidence"]}

ANALYST_SCHEMA = {"type": "object", "properties": {
    "health": {"type": "object", "properties": {
        "score": {"type": "integer", "description": "0-100"}, "trend": {"type": "string", "enum": ["up", "flat", "down", "new"]},
        "summary": {"type": "string"}}, "required": ["score", "trend", "summary"]},
    "working": {"type": "array", "items": {"type": "object", "properties": {
        "insight": {"type": "string"}, "evidence": EVIDENCE}, "required": ["insight", "evidence"]}},
    "not_working": {"type": "array", "items": {"type": "object", "properties": {
        "insight": {"type": "string"}, "evidence": EVIDENCE}, "required": ["insight", "evidence"]}},
    "lessons": {"type": "array", "items": {"type": "object", "properties": {
        "area": {"type": "string", "enum": list(playbook.AREAS)}, "lesson": {"type": "string"},
        "evidence": {"type": "string"}, "confidence": {"type": "number"}},
        "required": ["area", "lesson", "evidence", "confidence"]}},
    "next_videos": {"type": "array", "items": {"type": "object", "properties": {
        "topic_hi": {"type": "string"}, "title_hi": {"type": "string"},
        "title_hinglish": {"type": "string", "description": "The title in Roman letters"}, "genre": {"type": "string"},
        "minutes": {"type": "number"}, "hook": {"type": "string"}, "why": {"type": "string"},
        "signal": {"type": "string", "description": "The data behind it: search term, trend, best video…"},
        "potential": {"type": "string", "enum": ["high", "medium", "experiment"]}, "evidence": EVIDENCE},
        "required": ["topic_hi", "title_hi", "title_hinglish", "genre", "minutes", "hook", "why", "signal", "potential", "evidence"]}},
    "fixes": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "detail": {"type": "string"},
        "area": {"type": "string", "enum": ["packaging", "hook", "pacing", "topic", "channel", "production", "cost", "publishing"]},
        "priority": {"type": "string", "enum": ["now", "soon", "later"]},
        "steps": {"type": "array", "items": {"type": "string"}, "description": "Concrete steps, in order"},
        "expected_impact": {"type": "string"}, "how_to_verify": {"type": "string", "description": "Which number should move, by when"},
        "evidence": EVIDENCE},
        "required": ["title", "detail", "area", "priority", "steps", "expected_impact", "how_to_verify", "evidence"]}},
    "experiments": {"type": "array", "items": {"type": "object", "properties": {
        "idea": {"type": "string"}, "measure": {"type": "string"}, "evidence": EVIDENCE},
        "required": ["idea", "measure", "evidence"]}},
}, "required": ["health", "working", "not_working", "lessons", "next_videos", "fixes", "experiments"]}


def _dataset(rows: List[dict]) -> dict:
    d = youtube.data()
    ch = d.get("channel") or {}
    vids = []
    for r in rows[:60]:
        p = storage.load(r["slug"]) if r.get("slug") else None
        b = (p or {}).get("brief") or {}
        vids.append({k: v for k, v in {
            "title": r["title"], "published": r["published"], "minutes": round((r["duration"] or 0) / 60, 1),
            "short": r["short"], "views": r["views"], "avg_pct_watched": r["avg_pct"], "subs_gained": r["subs"],
            "ctr": r["ctr"], "impressions": r["impressions"], "likes": r["likes"], "comments": r["comments"],
            "retention": r["retention"] or None, "genre": r.get("genre"),
            "hook_type": ((b.get("hooks") or [{}])[b.get("best_hook", 0)] or {}).get("type") if b else None,
            "predicted": r.get("predicted")}.items() if v not in (None, {}, [])})
    return {"channel": {k: ch.get(k) for k in ("title", "subscribers", "views", "videos", "since")},
            "videos": vids, "last_90_days": d.get("daily", [])[-90:], "traffic_sources": d.get("traffic"),
            "search_terms": d.get("search_terms"), "audience": d.get("audience"), "countries": d.get("countries"),
            "devices": d.get("devices"),
            "viewer_comments": sorted(d.get("comments", []), key=lambda c: -c.get("likes", 0))[:60],
            "competitor_outliers": [m for m in d.get("market", []) if m["outlier"] >= 1.5][:25]}


def analyze(trend_genres: Optional[List[str]] = None) -> dict:
    """The full growth review. Writes workspace/growth/insights.json and adds lessons to the playbook."""
    from app.ai import llm
    from app.studio import channels
    costs.project.set("other")
    costs.step.set("growth analysis")
    rows = video_rows() if youtube.connected() else []
    for r in rows:                         # per-video post-mortems first (cheap, data for the big picture)
        if r.get("slug") and not r.get("postmortem") and r.get("retention") and r["published"] <= time.strftime(
                "%Y-%m-%d", time.localtime(time.time() - 3 * 86400)):
            try:
                r["postmortem"] = postmortem(r["slug"], r)
            except Exception as e:  # noqa: BLE001
                log.info("post-mortem %s skipped: %s", r["slug"], e)
    cid = studio_channel()
    gids = trend_genres or sorted({genres.main(r["genre"]) for r in rows if r.get("genre")}) or \
        [genres.main((channels.get(cid) or {}).get("genre") or genres.DEFAULT_GENRE)]
    try:
        trends = scout(gids)
    except Exception as e:  # noqa: BLE001
        log.info("trend scout skipped: %s", e)
        trends = (_read("trends.json", {}) or {}).get("trends", [])
    user = (channels.brief(channels.get(cid)) + "\n\n" if cid else "") + json.dumps({
        "youtube": _dataset(rows) if rows else "not connected yet - use trends, the playbook and general best practice",
        "current_playbook": [f"[{x['area']}] {x['lesson']}" for x in playbook.active(cid, 30)],
        "youtube_demand_map": _demand_text(),
        "open_fixes_already_listed": [f["title"] for f in fixes() if f["status"] == "open"],
        "studio_report_card": report_card(), "trends_now": trends,
        "genres_available": [g["id"] for g in genres.public()]}, ensure_ascii=False)[:120000]
    res = llm._json(ANALYST_SYSTEM, user, ANALYST_SCHEMA, effort="high", max_tokens=24000)
    for les in res.get("lessons", [])[:12] if rows else []:   # lessons only from real results, never guesses
        try:
            playbook.add(cid, les["area"], les["lesson"], les.get("evidence", ""),
                         float(les.get("confidence") or 0.5), source="youtube")
        except ValueError:
            pass
    for n in res.get("next_videos", []):
        n["genre"] = genres.normalize(n.get("genre") or "") or genres.DEFAULT_GENRE
    res.update(at=time.time(), videos_analyzed=len(rows), connected=bool(rows), trends=trends, studio_channel=cid)
    _write(_ins_name(), res)
    merge_fixes(res.get("fixes", []))
    log.info("growth analysis: %d videos, %d lessons, %d ideas", len(rows), len(res.get("lessons", [])),
             len(res.get("next_videos", [])))
    return res


PM_SCHEMA = {"type": "object", "properties": {
    "verdict": {"type": "string"}, "hook": {"type": "string"}, "biggest_drop": {"type": "string"},
    "lessons": {"type": "array", "items": {"type": "object", "properties": {
        "area": {"type": "string", "enum": list(playbook.AREAS)}, "lesson": {"type": "string"},
        "confidence": {"type": "number"}}, "required": ["area", "lesson", "confidence"]}}},
    "required": ["verdict", "hook", "biggest_drop", "lessons"]}


def postmortem(slug: str, row: dict) -> dict:
    """What happened to one published video vs what was predicted, and why (fast model)."""
    from app.ai import llm
    d = storage.load(slug)
    imp = (d.get("review") or {}).get("impact") or {}
    ret = row.get("retention") or {}
    res = llm._json(
        "You are a YouTube retention analyst. Compare the prediction with the real result of this video, explain the "
        "biggest drop using the scene text, and write 1-3 concrete lessons for the next videos. Plain English; quote "
        "Hindi lines in Hinglish (Roman letters).",
        json.dumps({"title": row["title"], "predicted": imp or None, "real": {
            "avg_pct_watched": row.get("avg_pct"), "views": row.get("views"), "ctr": row.get("ctr"),
            "at_30s": ret.get("at_30s"), "at_half": ret.get("at_half"), "at_end": ret.get("at_end"),
            "vs_similar_videos": ret.get("vs_similar"), "worst_scenes": ret.get("worst_scenes")},
            "plan": {k: (d.get("brief") or {}).get(k) for k in ("promise", "hooks", "best_hook", "structure")}},
            ensure_ascii=False), PM_SCHEMA, effort="low", max_tokens=6000)
    cid = (d.get("settings") or {}).get("channel_id") or studio_channel()
    for les in res.get("lessons", [])[:3]:
        try:
            playbook.add(cid, les["area"], les["lesson"], f"post-mortem: {row['title'][:80]}",
                         float(les.get("confidence") or 0.5), source="youtube")
        except ValueError:
            pass
    pm = {**res, "at": time.time(), "predicted_avg_pct": imp.get("avg_view_percent"), "real_avg_pct": row.get("avg_pct"),
          "predicted_30s": imp.get("retention_30s"), "real_30s": ret.get("at_30s")}
    storage.update(slug, lambda x: x.__setitem__("postmortem", pm))
    return pm


def _demand_text() -> str:
    from app.studio import trends
    return trends.for_prompt()


# ------------------------------------------------------------------ Fix next: kept per channel until fixed

def _fix_name() -> str:
    cid = studio_channel()
    return f"fixes-{cid}.json" if cid else "fixes.json"


def fixes() -> List[dict]:
    return (_read(_fix_name(), {}) or {}).get("fixes", [])


def merge_fixes(new: List[dict]) -> List[dict]:
    """New fixes from an analysis join the list; the same fix (same title) keeps its id and status, so a fixed or
    dismissed one never comes back unless the analyst raises it again with new evidence."""
    import hashlib
    cur = {f["id"]: f for f in fixes()}
    for f in new:
        fid = hashlib.sha256(_norm(f.get("title", ""))[:80].encode()).hexdigest()[:10]
        old = cur.get(fid)
        if old and old["status"] in ("fixed", "dismissed"):
            continue
        cur[fid] = {**(old or {}), **f, "id": fid, "status": "open", "at": (old or {}).get("at") or time.time(),
                    "updated": time.time()}
    items = sorted(cur.values(), key=lambda f: ({"now": 0, "soon": 1, "later": 2}.get(f.get("priority"), 3), -f.get("updated", 0)))
    _write(_fix_name(), {"fixes": items[:40]})
    return items


def set_fix(fid: str, status: str) -> dict:
    items = fixes()
    f = next((x for x in items if x["id"] == fid), None)
    if not f:
        raise KeyError(fid)
    f["status"], f["closed_at"] = status, time.time() if status != "open" else None
    _write(_fix_name(), {"fixes": items})
    return f


def insights() -> dict:
    return _read(_ins_name(), {}) or {}


# ------------------------------------------------------------------ autopilot (runs in the background)

def autopilot_tick() -> Optional[str]:
    """Sync, analysis and the demand map for every channel profile linked to a connected YouTube channel - on the
    schedule set on the Settings page (Growth automation)."""
    from app.studio import channels, prefs
    if not prefs.value("AUTOPILOT"):
        return None
    did = []
    from app.studio import trends
    accs = youtube.accounts()
    if accs and time.time() - (trends.demand().get("at") or 0) > float(prefs.value("DEMAND_EVERY_DAYS")) * 86400:
        with youtube.use(accs[0]["id"]):
            trends.scan()
        did.append("demand map")
    profiles = [c["id"] for c in channels.list_all() if yt_for(c["id"])] or [None]
    for cid in profiles:
        with scope(cid):
            r = _tick_one()
        if r:
            did.append(f"{(channels.get(cid) or {}).get('name', 'all')}: {r}")
    try:                                   # keep the history and the attention model current
        from app.studio import attention, warehouse
        warehouse.sync_all()
        for cid in profiles:
            with scope(cid):
                attention.model(save=True)
    except Exception as e:  # noqa: BLE001
        log.info("learning step skipped: %s", e)
    return "; ".join(did) or None


def _tick_one() -> Optional[str]:
    if not youtube.connected():
        return None
    did = []
    d = youtube.data()
    from app.studio import prefs
    if time.time() - (d.get("synced_at") or 0) > float(prefs.value("SYNC_EVERY_HOURS")) * 3600:
        youtube.sync()
        did.append("synced")
    ins = insights()
    newest = max((v["published"] for v in youtube.data().get("videos", [])), default="")
    stale = time.time() - (ins.get("at") or 0) > float(prefs.value("ANALYSE_EVERY_DAYS")) * 86400
    if stale or (newest and newest > time.strftime("%Y-%m-%d", time.localtime(ins.get("at") or 0))):
        analyze()
        did.append("analyzed")
    return ", ".join(did) or None
