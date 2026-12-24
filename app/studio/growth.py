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
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Dict, List, Optional

from app.media import frame
from app.core import costs, logs, tasks
from app.core.config import ROOT
from app.studio import genres, guidelines, playbook, storage, youtube

DIR = ROOT / "workspace" / "growth"
log = logs.get("growth")


def _read(name: str, default=None):
    try:
        return json.loads((DIR / name).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


_rw = threading.RLock()     # read-modify-write of shared files (fixes) by agents running side by side


def _write(name: str, data) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / f"{name}.{uuid.uuid4().hex[:8]}.tmp"     # unique: two agents may save at the same moment
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(DIR / name)


def settings() -> dict:
    return _read("settings.json", {}) or {}


# The channel profile the whole studio is looking at (the switcher). None = all channels.
_profile: contextvars.ContextVar = contextvars.ContextVar("profile", default="__saved__")


# This browser's own choice (its cookie), so two browsers - or a private window - can work on two channels at once.
# "__saved__" = this request carries no choice: use the studio's last saved one.
_browser: contextvars.ContextVar = contextvars.ContextVar("browser_channel", default="__saved__")
COOKIE = "hvs_channel"


def active() -> Optional[str]:
    from app.studio import channels
    b = _browser.get()
    s = settings().get("active") if b == "__saved__" else b
    return s if s and channels.get(s) else None


def browser_choice(cookie: Optional[str]) -> str:
    """The cookie's value as the request's channel: "" = all channels, an id = that channel, missing = the saved default."""
    if cookie is None:
        return "__saved__"
    return "" if cookie == "all" else cookie[:64]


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
    from app.core import language
    from app.studio import channels
    t1 = _profile.set(cid or None)
    # EN: the channel's language, unless the work is for one video (which keeps its own)
    with youtube.use(yt_for(cid)), language.for_channel(language.of_channel(channels.get(cid)) if cid else None):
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


def _owned(profiles=None) -> List[dict]:
    """The full records of this profile's videos (all videos when no profile is in scope)."""
    out = []
    for p in storage.list_projects():
        mine = _mine(p) if profiles is None else p.get("channel_id") in profiles
        if mine and p.get("kind") != "series":
            try:
                out.append(storage.load(p["slug"]))
            except FileNotFoundError:
                continue
    return out


def _joined_part(d: dict) -> bool:
    """A part that is only a piece of one joined video: it is never an upload of its own."""
    part = d.get("part_of")
    if not part:
        return False
    try:
        return (storage.load(part["id"]).get("series") or {}).get("publish_as") != "episodes"
    except FileNotFoundError:
        return True


def link_projects(profiles=None) -> Dict[str, str]:
    """{youtube video id: project slug}, only links that are CERTAIN: saved by the studio's own upload or chosen by the
    creator, for a video of this profile that is on this profile's channel. Reads only - nothing is guessed or written.
    Two projects claiming the same video link neither."""
    vids = {v["id"] for v in youtube.data().get("videos", [])}
    claims: Dict[str, List[str]] = {}
    for d in _owned(profiles):
        if d.get("youtube_id") in vids:
            claims.setdefault(d["youtube_id"], []).append(d["slug"])
    return {vid: slugs[0] for vid, slugs in claims.items() if len(slugs) == 1}


def link_suggestions() -> List[dict]:
    """Likely links for the creator to confirm or reject: an upload record the project has, else a near-identical title."""
    cid = studio_channel()
    if cid and not yt_for(cid):          # no YouTube channel chosen for this profile: nothing safe to suggest
        return []
    vids = {v["id"]: v for v in youtube.data().get("videos", [])}
    owned = _owned()
    taken = {d["youtube_id"] for d in owned if d.get("youtube_id")}
    out = []
    for d in owned:
        if d.get("youtube_id") or d.get("stage") != "done" or _joined_part(d):
            continue
        no = set(d.get("youtube_rejected") or [])
        uploaded = next((u["video_id"] for k, u in (d.get("uploads") or {}).items()
                         if not k.startswith("short") and u.get("video_id") in vids), None)
        best, score, why = uploaded, 1.0, "upload"
        if not best or best in taken | no:
            titles = [_norm(t) for t in _project_titles(d)]
            best, score, why = None, 0.0, "title"
            for vid, v in vids.items():
                if vid in taken | no or (v.get("short") and frame.of(d) != frame.VERTICAL):   # a clip cut as a Short
                    continue
                s = max((difflib.SequenceMatcher(None, t, _norm(v["title"])).ratio() for t in titles), default=0)
                if s > score:
                    best, score = vid, s
        if best and score >= 0.82:
            out.append({"video_id": best, "slug": d["slug"], "video_title": vids[best]["title"],
                        "title": _project_titles(d)[0], "why": why, "score": round(score, 2)})
            taken.add(best)
    return out


def link(slug: str, video_id: Optional[str]) -> None:
    """Link a project to an upload, or (video_id None) remove its link. Removing clears only what was worked out from
    that link (scene retention, the database's project name on that video); analytics, curves and upload records stay."""
    d = storage.load(slug)
    old = d.get("youtube_id")
    if video_id:
        other = next((x["slug"] for x in (storage.load(p["slug"]) for p in storage.list_projects())
                      if x.get("youtube_id") == video_id and x["slug"] != slug), None)
        if other:
            raise ValueError(f"That video is already linked to another project ({other}). Remove that link first.")

    def fn(x):
        x["youtube_id"] = video_id or None
        if video_id and x.get("prediction"):
            x["prediction"]["frozen"] = True          # linked = published: the prediction is final
        no = [v for v in x.get("youtube_rejected") or [] if v != video_id]
        if old and old != video_id:
            no.append(old)
        x["youtube_rejected"] = no
    storage.update(slug, fn)
    if old and old != video_id:
        from app.studio import warehouse
        warehouse.unlink(old, slug)


def reject_link(slug: str, video_id: str) -> None:
    """'Not this video': don't suggest it again."""
    storage.update(slug, lambda x: x.__setitem__("youtube_rejected",
                                                 sorted({*(x.get("youtube_rejected") or []), video_id})))


# ------------------------------------------------------------------ reading a retention curve

def _watch_at(curve: List[list], ratio: float) -> Optional[float]:
    if not curve:
        return None
    return min(curve, key=lambda p: abs(p[0] - ratio))[1]


def scene_timeline(d: dict) -> List[dict]:
    """Where each scene starts and ends in the published video: after the intro, except a cold open (the scenes
    that play before it)."""
    fin = d.get("final") or {}
    intro, cold = float(fin.get("intro_seconds") or 0), float(fin.get("cold_open_seconds") or 0)
    t, out = 0.0, []
    for sc in (d.get("script") or {}).get("scenes", []):
        dur = float(sc.get("scene_duration") or 0)
        s = t + (intro if t >= cold - 0.01 else 0.0)
        out.append({"id": sc["id"], "start": s, "end": s + dur, "text": (sc.get("narration_hi") or "")[:140],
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


def timeline_matches(video: dict, d: dict) -> bool:
    """False when the project's video was changed after this upload: its scene times no longer describe the upload."""
    fin = d.get("final") or {}
    rec = next((u for u in (d.get("uploads") or {}).values() if u.get("video_id") == video.get("id")), None)
    f = storage.project_dir(d["slug"]) / str(fin.get("video") or "").split("?")[0] if d.get("slug") else None
    if rec and rec.get("size") and fin.get("video") and f and f.is_file() and f.stat().st_size != rec["size"]:
        return False
    ours, theirs = float(fin.get("duration") or 0), float(video.get("duration") or 0)
    return not (ours and theirs and abs(ours - theirs) > max(15.0, 0.05 * ours))


def scene_drops(video: dict, d: dict) -> List[dict]:
    """Every scene of a linked video: viewers at its start and end, and points lost per minute."""
    curve, dur = video.get("retention") or [], max(1, video.get("duration") or 1)
    drops = []
    for sc in scene_timeline(d) if curve and timeline_matches(video, d) else []:
        a, b = _watch_at(curve, sc["start"] / dur), _watch_at(curve, min(1.0, sc["end"] / dur))
        if a is None or b is None or sc["end"] <= sc["start"]:
            continue
        per_min = (a - b) / ((sc["end"] - sc["start"]) / 60)
        drops.append({"scene": sc["id"], "start_watch": a, "end_watch": b, "lost_pct": round(100 * (a - b), 1),
                      "per_min": round(100 * per_min, 1), "start_s": round(sc["start"]), "text": sc["text"]})
    return drops


def video_features(d: Optional[dict]) -> dict:
    """What a video was MADE like, counted from its own files (no AI call): how it opens, how fast it cuts, how
    much sound and dialogue it has. The analyst sets these beside retention to learn which choices hold viewers."""
    scenes = ((d or {}).get("script") or {}).get("scenes") or []
    if not scenes:
        return {}
    total = sum(float(sc.get("scene_duration") or 0) for sc in scenes) or 0.0
    mins = max(total / 60, 0.1)
    beats = [b for sc in scenes for b in sc.get("beats") or []]
    lines = [b for b in beats if b.get("kind") == "line"]
    first = (scenes[0].get("beats") or [{}])[0]
    shots = [x for sc in scenes for x in sc.get("shots") or []]
    opening = [x for x in (scenes[0].get("shots") or [])]
    out = {
        "opens_with": "sound effect" if first.get("kind") == "sfx" else ("spoken line" if first else None),
        "scenes": len(scenes),
        "pictures_per_minute": round(len(shots) / mins, 1) if shots else None,
        "opening_pictures": len(opening) or None,
        "sound_effects_per_minute": round(sum(1 for b in beats if b.get("kind") == "sfx") / mins, 1),
        "dialogue_share_pct": round(100 * sum(1 for b in lines if b.get("speaker") not in (None, "narrator")) / len(lines))
        if lines else None,
        "emotional_lines": sum(1 for b in lines if b.get("emotion")),
        "characters": len((d["script"].get("characters") or [])),
        "words_per_scene": round(sum(len((sc.get("narration_hi") or "").split()) for sc in scenes) / len(scenes)),
    }
    return {k: v for k, v in out.items() if v is not None}


def video_rows() -> List[dict]:
    links = link_projects()
    rows = []
    for v in youtube.data().get("videos", []):
        slug = links.get(v["id"])
        d = storage.load(slug) if slug and storage.project_dir(slug).exists() else None
        from app.intelligence import predictions
        imp = predictions.of(d or {})
        a, reach = v.get("a") or {}, v.get("reach") or {}
        rows.append({
            "id": v["id"], "title": v["title"], "published": v["published"], "thumb": v.get("thumb"),
            "duration": v.get("duration"), "short": v.get("short"), "shape": frame.of_upload(v, d),
            "views": a.get("views", v.get("views")), "avg_pct": a.get("avg_pct"), "minutes": a.get("minutes"),
            "subs": a.get("subs"), "likes": v.get("likes"), "comments": v.get("comments"),
            "ctr": reach.get("ctr"), "impressions": reach.get("impressions"),
            "retention": retention_story(v, d), "curve": [p[1] for p in (v.get("retention") or [])][::4],
            "slug": slug, "genre": ((d or {}).get("settings") or {}).get("genre"),
            "made_like": video_features(d),
            "predicted": {"overall": imp.get("overall"), "avg_pct": imp.get("avg_view_percent"),
                          "at_30s": imp.get("retention_30s")} if imp else None,
            "postmortem": (d or {}).get("postmortem"),
        })
    return rows


# ------------------------------------------------------------------ the studio's report card (no AI)

def report_card() -> dict:
    """How well is the studio itself doing? Counts from every project's record."""
    from app.studio import channels
    fixed, kinds, rejected_imgs, revisions, finished = 0, {}, 0, 0, 0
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
    from app.intelligence import calibration       # compared in code from the figures already synced: no AI call
    shape = calibration.shape_to_show(studio_channel(), channels.orientation(studio_channel()))   # never mixed
    predicted_vs_real = [r["real"] - r["predicted"] for r in calibration.usable(calibration.pairs(studio_channel()))
                         if r.get("shape") == shape]
    spend = costs.summary()
    return {"finished_videos": finished, "auto_fixed_pictures": fixed, "auto_fix_kinds": kinds,
            "pictures_rejected_by_you": rejected_imgs, "script_rewrites": revisions,
            "prediction_bias": round(sum(predicted_vs_real) / len(predicted_vs_real), 1) if predicted_vs_real else None,
            "predictions_checked": len(predicted_vs_real), "prediction_shape": shape, "spend": spend}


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


TREND_LIST_SYSTEM = (
    "Turn these research notes into a list of trends. Keep only concrete topics with evidence.")



def scout(genre_ids: List[str]) -> List[dict]:
    """Current trends and upcoming events for these genres (Google Search grounded; ~2 text calls)."""
    from google.genai import types

    from app.ai import llm
    labels = ", ".join(genres.get(g)["label"] for g in genre_ids) or "stories, mythology, mystery, facts"
    today = time.strftime("%d %B %Y")
    resp = llm._generate(f"Today is {today}. Genres: {labels}. Find 8-12 topics.", guidelines.get("growth.trend_scout"), "medium",
                         tools=[types.Tool(google_search=types.GoogleSearch())])
    res = llm._json(guidelines.get("growth.trend_list"),
                    resp.text or "", TREND_SCHEMA, effort="low", max_tokens=8000)
    trends = res.get("trends", [])[:12]
    _write("trends.json", {"at": time.time(), "genres": genre_ids, "trends": trends})
    return trends


ANALYST_SYSTEM = """You are the head of growth for a Hindi YouTube channel made with an AI video studio (narrated
stories and explainers made of still pictures with camera moves, voice-over, music and effects).
Each video's `made_like` says how it was MADE (how it opens, pictures and sound effects per minute, dialogue
share, scene length): compare it with that video's retention and look for production choices that repeat in
the videos that hold viewers and are missing in those that lose them - only when several videos show it.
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
suggest experiments that will teach the most.
MAKE EVERY FIX APPLICABLE (the studio applies it with one click): in `auto`, write the permanent rules every future
video must follow (each a concrete instruction for the script writer, storyboard artist, title writer or editor),
the studio settings to change (only the keys listed, only when the data supports it), the steps only a person can
do (YouTube Studio, channel name, links), and - only if rules and settings can't enforce it - what must change in
the studio's code. Each not_working item names the fix that addresses it in fix_title. RECENTLY_FIXED lists fixes
already applied and how to verify them: judge from the data whether they worked; raise one again only with new
evidence that it didn't.
PLAYBOOK MEMORY: one lesson per idea. current_playbook gives each lesson as "<id> [area] text". A new lesson that
restates, refines or contradicts existing ones lists their ids in `replaces` (they are retired); never add a
paraphrase of a lesson that stays. In `duplicates`, group the current_playbook lessons that say the same thing in
other words: keep the clearest, most specific one, retire the rest (only true repeats - lessons with different
advice stay)."""

EVIDENCE = {"type": "object", "description": "Why - the data and the reasoning. Never invent numbers.", "properties": {
    "reasoning": {"type": "string"},
    "data": {"type": "array", "items": {"type": "object", "properties": {
        "metric": {"type": "string"}, "value": {"type": "string"},
        "source": {"type": "string", "description": "Which video / report / dataset the number comes from"}},
        "required": ["metric", "value", "source"]}},
    "confidence": {"type": "string", "enum": ["high", "medium", "low"]}},
    "required": ["reasoning", "data", "confidence"]}

# what a fix changes when the creator presses Fix (validated before use; Undo restores it exactly)
FIX_SETTINGS = ("VIDEO_TARGET_MIN", "MAX_VIDEO_MIN", "LONG_VIDEO_MODE", "STILL_SECONDS", "OPENING_PICTURE_SECONDS",
                "COLD_OPEN", "DISCLAIMER_VOICE", "IMAGE_MODE_DEFAULT", "INSPECT_PICTURES")
AUTO_FIX = {"type": "object", "properties": {
    "rules": {"type": "array", "items": {"type": "object", "properties": {
        "area": {"type": "string", "enum": list(playbook.AREAS)},
        "rule": {"type": "string", "description": "A permanent instruction every future video follows"}},
        "required": ["area", "rule"]}},
    "settings": {"type": "array", "items": {"type": "object", "properties": {
        "key": {"type": "string", "enum": list(FIX_SETTINGS)}, "value": {"type": "string"}},
        "required": ["key", "value"]}},
    "manual": {"type": "array", "items": {"type": "string"}, "description": "Steps only a person can do, or []"},
    "code": {"type": "string", "description": "What must change in the studio's code, only if rules/settings can't do it; else ''"}},
    "required": ["rules", "settings", "manual", "code"]}

ANALYST_SCHEMA = {"type": "object", "properties": {
    "health": {"type": "object", "properties": {
        "score": {"type": "integer", "description": "0-100"}, "trend": {"type": "string", "enum": ["up", "flat", "down", "new"]},
        "summary": {"type": "string"}}, "required": ["score", "trend", "summary"]},
    "working": {"type": "array", "items": {"type": "object", "properties": {
        "insight": {"type": "string"}, "evidence": EVIDENCE}, "required": ["insight", "evidence"]}},
    "not_working": {"type": "array", "items": {"type": "object", "properties": {
        "insight": {"type": "string"}, "evidence": EVIDENCE,
        "fix_title": {"type": "string", "description": "The exact title of the fix (in fixes) that addresses it, or ''"}},
        "required": ["insight", "evidence", "fix_title"]}},
    "lessons": {"type": "array", "items": {"type": "object", "properties": {
        "area": {"type": "string", "enum": list(playbook.AREAS)}, "lesson": {"type": "string"},
        "evidence": {"type": "string"}, "confidence": {"type": "number"},
        "format": {"type": "string", "enum": ["vertical", "horizontal", "both"], "description": "Which shape of video "
                   "this lesson is true for, judged from each video's `shape` - never carry length, pacing, structure or "
                   "thumbnail advice from one shape to the other"},
        "replaces": {"type": "array", "items": {"type": "string"},
                     "description": "ids of current_playbook lessons this one restates, refines or contradicts"}},
        "required": ["area", "lesson", "evidence", "confidence", "format", "replaces"]}},
    "duplicates": {"type": "array", "description": "current_playbook lessons that repeat each other", "items": {
        "type": "object", "properties": {"keep": {"type": "string", "description": "id of the lesson to keep"},
                                         "retire": {"type": "array", "items": {"type": "string"},
                                                    "description": "ids of lessons that only repeat it"}},
        "required": ["keep", "retire"]}},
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
        "evidence": EVIDENCE, "auto": AUTO_FIX},
        "required": ["title", "detail", "area", "priority", "steps", "expected_impact", "how_to_verify", "evidence", "auto"]}},
    "experiments": {"type": "array", "items": {"type": "object", "properties": {
        "idea": {"type": "string"}, "measure": {"type": "string"}, "evidence": EVIDENCE},
        "required": ["idea", "measure", "evidence"]}},
    "instruction_concerns": {"type": "array", "description": "Only when the data speaks against one of the studio's own "
                             "instructions (instructions_the_studio_gives_its_AI): which one and why. Usually empty.",
                             "items": {"type": "object", "properties": {
                                 "id": {"type": "string"}, "concern": {"type": "string"}, "evidence": {"type": "string"}},
                                 "required": ["id", "concern", "evidence"]}},
}, "required": ["health", "working", "not_working", "lessons", "duplicates", "next_videos", "fixes", "experiments"]}


def _dataset(rows: List[dict]) -> dict:
    d = youtube.data()
    ch = d.get("channel") or {}
    vids = []
    for r in rows[:60]:
        p = storage.load(r["slug"]) if r.get("slug") else None
        b = (p or {}).get("brief") or {}
        vids.append({k: v for k, v in {
            "title": r["title"], "published": r["published"], "minutes": round((r["duration"] or 0) / 60, 1),
            "short": r["short"], "shape": r.get("shape"), "views": r["views"], "avg_pct_watched": r["avg_pct"], "subs_gained": r["subs"],
            "ctr": r["ctr"], "impressions": r["impressions"], "likes": r["likes"], "comments": r["comments"],
            "retention": r["retention"] or None, "genre": r.get("genre"), "made_like": r.get("made_like"),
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
    rows = video_rows() if youtube.connected() else []   # catch-up reviews of single videos are never run from here (run_reviews)
    cid = studio_channel()
    gids = trend_genres or sorted({genres.main(r["genre"]) for r in rows if r.get("genre")}) or \
        [genres.main((channels.get(cid) or {}).get("genre") or genres.DEFAULT_GENRE)]
    try:
        trends = scout(gids)
    except Exception as e:  # noqa: BLE001
        log.info("trend scout skipped: %s", e)
        trends = (_read("trends.json", {}) or {}).get("trends", [])
    payload = {
        "youtube": _dataset(rows) if rows else "not connected yet - use trends, the playbook and general best practice",
        "current_playbook": [f"{x['id']} [{x['area']}] {x['lesson']}" for x in playbook.active(cid, 40)],
        "youtube_demand_map": _demand_text(),
        "open_fixes_already_listed": [f["title"] for f in fixes() if f["status"] == "open"],
        "RECENTLY_FIXED": [{"title": f["title"], "fixed": time.strftime("%Y-%m-%d", time.localtime(f.get("closed_at") or 0)),
                            "how_to_verify": f.get("how_to_verify", "")}
                           for f in fixes() if f["status"] == "fixed" and time.time() - (f.get("closed_at") or 0) < 45 * 86400],
        "studio_report_card": report_card(), "trends_now": trends,
        "genres_available": [g["id"] for g in genres.public()],
        "instructions_the_studio_gives_its_AI": guidelines.index_for_analysis()}
    user = (channels.brief(channels.get(cid)) + "\n\n" if cid else "") + fit_json(payload, ANALYSIS_CHARS, ANALYSIS_TRIM)
    res = llm._json(guidelines.get("growth.analyst"), user, ANALYST_SCHEMA, effort="high", max_tokens=40000)
    for c in (res.get("instruction_concerns") or [])[:6]:    # an instruction the data speaks against (free to note)
        if c.get("id") in guidelines.CATALOG and not guidelines.CATALOG[c["id"]].locked:
            guidelines.add_concern(c["id"], c.get("concern", ""), c.get("evidence", ""), by="analysis")
    for les in res.get("lessons", [])[:12] if rows else []:   # lessons only from real results, never guesses
        try:
            playbook.add(cid, les["area"], les["lesson"], les.get("evidence", ""),
                         float(les.get("confidence") or 0.5), source="youtube", replaces=les.get("replaces") or [],
                         shape=les.get("format"))
        except ValueError:
            pass
    res["lessons_merged"] = playbook.consolidate(cid, res.get("duplicates") or [])   # one lesson per idea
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


# The analysis input is kept within a size budget by dropping the least useful items whole - never by cutting the
# text (a cut leaves broken data the model may misread). Each rule halves one list, keeping its best part.
ANALYSIS_CHARS = 120_000
ANALYSIS_TRIM = (                          # (path, keep "head" or "tail", never fewer than)
    (("youtube", "viewer_comments"), "head", 10),        # sorted by likes
    (("youtube", "competitor_outliers"), "head", 5),
    (("trends_now",), "head", 5),
    (("youtube", "last_90_days"), "tail", 28),           # chronological: keep the most recent days
    (("youtube", "videos"), "head", 12),                 # newest first
    (("current_playbook",), "head", 15),
)


def fit_json(payload: dict, limit: int, rules=ANALYSIS_TRIM) -> str:
    """JSON of `payload` within `limit` characters, trimming whole items by `rules` until it fits."""
    import copy
    data = copy.deepcopy(payload)
    text = json.dumps(data, ensure_ascii=False)
    progress = True
    while len(text) > limit and progress:
        progress = False
        for path, keep, floor in rules:
            parent = data
            for k in path[:-1]:
                parent = parent.get(k) if isinstance(parent, dict) else None
            lst = parent.get(path[-1]) if isinstance(parent, dict) else None
            if not isinstance(lst, list) or len(lst) <= floor:
                continue
            n = max(floor, len(lst) // 2)
            parent[path[-1]] = lst[:n] if keep == "head" else lst[-n:]
            progress = True
            text = json.dumps(data, ensure_ascii=False)
            if len(text) <= limit:
                break
    if len(text) > limit:
        log.warning("analysis input still %d chars after trimming (limit %d)", len(text), limit)
    return text


POSTMORTEM_SYSTEM = (
    "You are a YouTube retention analyst. Compare the prediction with the real result of this video, explain the "
        "biggest drop using the scene text, and write 1-3 concrete lessons for the next videos. Plain English; quote "
        "Hindi lines in Hinglish (Roman letters).")



COMMENT_RULES = {
    "topic_request": r"\b(?:please (?:cover|make|do)|(?:video|episode) (?:on|about)|next episode)\b|अगला वीडियो|वीडियो बना",
    "pacing": r"\b(?:too slow|too fast|boring|long intro|stopped watching|skipped|pacing)\b|बहुत धीम|बहुत लंब|बोरिंग",
    "question": r"[?？]|^(?:why|how|what|when|where|who)\b|क्यों|कैसे",
}


def extract_comment_signals(videos: List[dict]) -> List[dict]:
    """Classify distinct comments, not authors or inferred audience demographics."""
    signals, seen = [], set()
    for video in videos:
        for comment in video.get("comment_sample") or []:
            text = " ".join((comment.get("text") or "").split())[:300]
            key = (video["id"], text.casefold())
            if not text or key in seen:
                continue
            seen.add(key)
            kinds = [kind for kind, pattern in COMMENT_RULES.items() if re.search(pattern, text, re.IGNORECASE)]
            if kinds:
                signals.append({**comment, "text": text, "video_id": video["id"], "kinds": kinds})
    return sorted(signals, key=lambda item: -item.get("likes", 0))


def learn_comment_signals(cid: Optional[str], signals: List[dict]) -> None:
    distinct = {s["text"].casefold() for s in signals if "pacing" in s["kinds"]}
    lesson = "In the next draft, test a shorter introduction and an earlier payoff; check scene retention to see whether pacing improves."
    if len(distinct) >= 3 and not any(x.get("lesson") == lesson for x in playbook.load(cid)["lessons"]):
        playbook.add(cid, "hook", lesson,
                     "At least three distinct comments mentioned pacing; a directional signal, not measured lift.",
                     0.4, source="youtube")


def postmortem(slug: str, row: dict) -> dict:
    """What happened to one published video vs what was predicted, and why (fast model)."""
    from app.ai import llm
    d = storage.load(slug)
    from app.intelligence import predictions
    imp = predictions.of(d)
    ret = row.get("retention") or {}
    res = llm._json(
        guidelines.get("growth.postmortem"),
        json.dumps({"title": row["title"], "predicted": imp or None, "real": {
            "avg_pct_watched": row.get("avg_pct"), "views": row.get("views"), "ctr": row.get("ctr"),
            "at_30s": ret.get("at_30s"), "at_half": ret.get("at_half"), "at_end": ret.get("at_end"),
            "vs_similar_videos": ret.get("vs_similar"), "worst_scenes": ret.get("worst_scenes"),
            "scene_diagnostics": ret.get("scene_diagnostics"), "horizon_hours": row.get("horizon_hours")},
            "plan": {k: (d.get("brief") or {}).get(k) for k in ("promise", "hooks", "best_hook", "structure")}},
            ensure_ascii=False), PM_SCHEMA, effort="low", max_tokens=6000)
    cid = (d.get("settings") or {}).get("channel_id") or studio_channel()
    if not row.get("horizon_hours"):
        for les in res.get("lessons", [])[:3]:
            try:
                playbook.add(cid, les["area"], les["lesson"], f"post-mortem: {row['title'][:80]}",
                             float(les.get("confidence") or 0.5), source="youtube", shape=frame.of(d))
            except ValueError:
                pass
    pm = {**res, "at": time.time(), "predicted_avg_pct": imp.get("avg_view_percent"), "real_avg_pct": row.get("avg_pct"),
          "predicted_30s": imp.get("retention_30s"), "real_30s": ret.get("at_30s")}
    storage.update(slug, lambda x: x.__setitem__("postmortem", pm))
    return pm


def _demand_text() -> str:
    from app.studio import trends
    return trends.for_prompt()


# ------------------------------------------------------------------ catch-up reviews: paid, so only on the creator's click

REVIEW_AGE = 3 * 86400          # a video is reviewed once it has a few days of data


def due_reviews() -> List[dict]:
    """Linked, published videos whose prediction was never compared with the result. Free to count."""
    if not youtube.connected():
        return []
    before = time.strftime("%Y-%m-%d", time.localtime(time.time() - REVIEW_AGE))
    return [r for r in video_rows() if r.get("slug") and not r.get("postmortem") and r.get("retention")
            and r.get("avg_pct") is not None and r["published"] <= before]


def review_estimate(n: int) -> float:
    """At most this much for n reviews (one light call each), at the price settings."""
    return round(n * costs.price("text_fast", 4000, 6000), 3)


def run_reviews(limit: int, say=None) -> str:
    """Run up to `limit` due reviews - never more than the creator was shown."""
    due = due_reviews()[:max(0, limit)]
    costs.step.set("post-mortem")
    done = 0
    for i, r in enumerate(due, 1):
        if say:
            say(f"Comparing prediction and result: video {i}/{len(due)}…")
        costs.project.set(r["slug"])
        try:
            postmortem(r["slug"], r)
            done += 1
        except Exception as e:  # noqa: BLE001
            log.info("post-mortem %s skipped: %s", r["slug"], e)
    return f"{done} of {len(due)} videos reviewed"


# ------------------------------------------------------------------ Fix next: kept per channel until fixed

def _fix_name() -> str:
    cid = studio_channel()
    return f"fixes-{cid}.json" if cid else "fixes.json"


def fixes() -> List[dict]:
    return (_read(_fix_name(), {}) or {}).get("fixes", [])


def _fid(title: str) -> str:
    import hashlib
    return hashlib.sha256(_norm(title)[:80].encode()).hexdigest()[:10]


def merge_fixes(new: List[dict]) -> List[dict]:
    """New fixes from an analysis join the list; the same fix (same title) keeps its id and status, so a fixed or
    dismissed one never comes back unless the analyst raises it again with new evidence."""
    with _rw:
        return _merge_fixes(new)


def _merge_fixes(new: List[dict]) -> List[dict]:
    cur = {f["id"]: f for f in fixes()}
    for f in new:
        fid = _fid(f.get("title", ""))
        old = cur.get(fid)
        if old and old["status"] in ("fixed", "dismissed"):
            continue
        cur[fid] = {**(old or {}), **f, "id": fid, "status": "open", "at": (old or {}).get("at") or time.time(),
                    "updated": time.time()}
    items = sorted(cur.values(), key=lambda f: ({"now": 0, "soon": 1, "later": 2}.get(f.get("priority"), 3), -f.get("updated", 0)))
    _write(_fix_name(), {"fixes": items[:40]})
    return items


def set_fix(fid: str, status: str) -> dict:
    with _rw:
        items = fixes()
        f = next((x for x in items if x["id"] == fid), None)
        if not f:
            raise KeyError(fid)
        f["status"], f["closed_at"] = status, time.time() if status != "open" else None
        _write(_fix_name(), {"fixes": items})
        return f


# ------------------------------------------------------------------ Fix: apply a fix for good (free - no AI call)

_AREA_RULE = {"packaging": "title", "hook": "hook", "pacing": "pacing", "topic": "topic", "production": "visuals"}
_GUESS = (("hook", ("hook", "first 30", "30 s", "30-second", "opening", "intro")), ("title", ("title", "ctr", "click")),
          ("thumbnail", ("thumbnail",)), ("length", ("minute", "length", "runtime", "long")),
          ("pacing", ("pacing", "retention", "midpoint", "halfway", "drop", "middle")),
          ("visuals", ("image", "picture", "visual", "still")), ("voice", ("voice", "narrat", "audio")),
          ("topic", ("topic", "genre", "story", "theme")))


def _guess_area(text: str) -> str:
    t = (text or "").lower()
    return next((a for a, words in _GUESS if any(w in t for w in words)), "structure")


def _evidence_lines(ev) -> List[str]:
    if isinstance(ev, str):
        return [ev]
    if not isinstance(ev, dict):
        return []
    return ([ev["reasoning"]] if ev.get("reasoning") else []) + \
        [f"{d.get('metric')}: {d.get('value')} ({d.get('source')})" for d in ev.get("data") or []]


def fix_plan(f: dict) -> dict:
    """What pressing Fix does: permanent playbook rules (every script, picture, title and edit reads them), validated
    setting changes, the steps only a person can do, and a brief for Claude Code when the code must change."""
    from app.studio import doctor, prefs
    auto = f.get("auto") if isinstance(f.get("auto"), dict) else None
    steps = [s for s in f.get("steps") or [] if s]
    if auto:
        rules = [{"area": r["area"] if r.get("area") in playbook.AREAS else _guess_area(r.get("rule", "")),
                  "rule": r["rule"]} for r in auto.get("rules") or [] if (r.get("rule") or "").strip()]
        raw = {s["key"]: s.get("value") for s in auto.get("settings") or [] if s.get("key") in FIX_SETTINGS}
        manual, code = list(auto.get("manual") or []), (auto.get("code") or "").strip()
    else:   # a fix from an older analysis: its steps become rules when they are about making videos
        area = _AREA_RULE.get(f.get("area") or "")
        rules = [{"area": area, "rule": s} for s in steps[:5]] if area else []
        raw, manual, code = {}, ([] if area else steps), ""
    settings = {}
    for k, v in raw.items():
        if prefs.BY_KEY[k]["type"] == "bool" and isinstance(v, str):     # the analysis writes values as text
            v = v.strip().lower() in ("true", "1", "yes", "on")
        try:
            settings[k] = prefs._clean(k, v)
        except (ValueError, TypeError):
            continue
    settings = {k: v for k, v in settings.items() if prefs.value(k) != v}
    brief = (f"Fix from the Grow page of the Hindi video studio (this repository) - '{f.get('title', '')}'\n\n"
             f"{f.get('detail', '')}\n\nWhat to do:\n" + "\n".join(f"- {s}" for s in steps)
             + (f"\n\nCode change needed: {code}" if code else "")
             + (f"\n\nExpected impact: {f['expected_impact']}" if f.get("expected_impact") else "")
             + (f"\nHow we'll know it worked: {f['how_to_verify']}" if f.get("how_to_verify") else "")
             + "\n\nEvidence:\n" + "\n".join(f"- {e}" for e in _evidence_lines(f.get("evidence")))
             + "\n\nBuild it into the studio so every future video follows it (prompts in app/ai/llm.py, genres in "
               "app/studio/genres.py, editing in app/pipeline/, settings in app/studio/prefs.py).\n" + doctor.RULE)
    return {"rules": rules, "settings": settings, "settings_now": {k: prefs.value(k) for k in settings},
            "manual": manual, "code": code, "brief": brief, "auto_fixable": bool(rules or settings),
            "needs_code": bool(code) or not (rules or settings or manual)}


def _find_fix(fid: str) -> dict:
    f = next((x for x in fixes() if x["id"] == fid), None)
    if not f:
        raise KeyError(fid)
    return f


def apply_fix(fid: str, rules: bool = True, settings: bool = True) -> dict:
    """Fix it for good: add the rules to this channel's playbook and change the settings; marks the fix fixed and
    remembers exactly what changed, so Undo can put it back."""
    from app.studio import prefs
    cid = studio_channel()
    with _rw:
        f = _find_fix(fid)
        plan = fix_plan(f)
        if not ((rules and plan["rules"]) or (settings and plan["settings"])):
            raise ValueError("This fix can't be applied automatically - copy it for Claude Code, or follow its steps.")
        before = {x["id"] for x in playbook.load(cid)["lessons"]}
        added = []
        for r in plan["rules"] if rules else []:
            item = playbook.add(cid, r["area"], r["rule"], evidence=f"Fix: {f['title']}"[:600], confidence=0.85,
                                source="fix")
            if item["id"] not in before:
                added.append(item["id"])
        changed = {}
        if settings and plan["settings"]:
            changed = {k: [plan["settings_now"][k], v] for k, v in plan["settings"].items()}
            prefs.save(dict(plan["settings"]))
        items = fixes()
        cur = next(x for x in items if x["id"] == fid)
        cur.update(status="fixed", closed_at=time.time(),
                   applied={"at": time.time(), "rules": added, "settings": changed, "manual": plan["manual"]})
        _write(_fix_name(), {"fixes": items})
    log.info("fix applied: %s (%d rules, %d settings)", f["title"][:80], len(added), len(changed))
    return cur


def undo_fix(fid: str) -> dict:
    from app.studio import prefs
    cid = studio_channel()
    with _rw:
        items = fixes()
        f = next((x for x in items if x["id"] == fid), None)
        if not f:
            raise KeyError(fid)
        ap = f.get("applied") or {}
        for lid in ap.get("rules") or []:
            playbook.remove(cid, lid)
        if ap.get("settings"):
            prefs.save({k: old for k, (old, _new) in ap["settings"].items()})
        f.update(status="open", closed_at=None, applied=None, undone_at=time.time())
        _write(_fix_name(), {"fixes": items})
        return f


def health_fix(kind: str, i: int) -> dict:
    """The fix for a Channel health point: the one the analysis linked to it, else the closest open fix by wording,
    else a new fix that makes it a playbook rule."""
    ins = insights()
    lst = ins.get("working" if kind == "w" else "not_working") or []
    if not 0 <= i < len(lst):
        raise KeyError(i)
    x = lst[i]
    with _rw:
        items = fixes()
        if x.get("fix_title"):
            f = next((y for y in items if y["id"] == _fid(x["fix_title"])), None)
            if f:
                return f
        words = set(_norm(x["insight"]).split())
        best, score = None, 0.0
        for y in items:
            if y["status"] != "open":
                continue
            other = set(_norm(y["title"] + " " + y.get("detail", "")).split())
            s = len(words & other) / max(1, len(words))
            if s > score:
                best, score = y, s
        if best and score >= 0.35:
            return best
        rule = ("Avoid what the data shows isn't working: " if kind == "n" else "Keep doing what works: ") + x["insight"]
        f = {"title": cut_title(x["insight"]), "detail": x["insight"], "area": "production", "priority": "soon",
             "steps": [rule], "expected_impact": "", "how_to_verify": "", "evidence": x.get("evidence"),
             "auto": {"rules": [{"area": _guess_area(x["insight"]), "rule": rule}], "settings": [], "manual": [], "code": ""},
             "from_health": True}
    merge_fixes([f])
    return _find_fix(_fid(f["title"]))


def cut_title(t: str, n: int = 100) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0] + "…"


def insights() -> dict:
    return _read(_ins_name(), {}) or {}


def insights_for(cid: Optional[str]) -> dict:
    """A given channel's latest analysis (the studio-wide one for None), whatever profile is in scope."""
    return _read(f"insights-{cid}.json" if cid else "insights.json", {}) or {}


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
        with youtube.use(accs[0]["id"]), tasks.hold("demand"):
            trends.scan()
        did.append("demand map")
    profiles = [c["id"] for c in channels.list_all() if yt_for(c["id"])] or [None]
    for cid in profiles:
        with scope(cid), tasks.hold(f"yt:{cid or 'all'}"):   # never at the same time as a manual sync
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


def measurement_tick() -> None:
    """Collect due observations independently of paid growth analysis."""
    from app.core.errors import BudgetStop, NeedsYou
    from app.core import provider_health
    from app.intelligence.experiments import record_horizons, rotate_enrolled
    from app.intelligence.horizons import HorizonTracker
    from app.intelligence.ingestion import IngestionService
    from app.studio import autonomy, channels, prefs

    if not autonomy.is_autonomy_enabled():
        return
    ingest, tracker = IngestionService.configured(), HorizonTracker()
    profiles = [p["id"] for p in channels.list_all() if yt_for(p["id"])] or [None]
    linked_profiles = {}
    for cid in profiles:
        if cid is not None:
            linked_profiles.setdefault(yt_for(cid), set()).add(cid)
    measured = set()
    for cid in profiles:
        if not autonomy.is_autonomy_enabled():
            break
        with scope(cid), tasks.hold(f"yt:{cid or 'all'}"):
            if not youtube.connected() or provider_health.blocked("YouTube"):
                continue
            data = youtube.data()
            channel = (data.get("channel") or {}).get("id")
            if channel in measured:
                continue
            if (time.time() - (data.get("synced_at") or 0) > min(6, float(prefs.value("SYNC_EVERY_HOURS"))) * 3600
                    or tracker.needs_sync(data)):
                try:
                    data = youtube.sync()
                except (OSError, RuntimeError) as e:
                    log.info("Horizon sync skipped: %s", type(e).__name__)
                    continue
                channel = (data.get("channel") or {}).get("id")
            if not channel:
                continue
            measured.add(channel)
            tracker.capture(data, link_projects(linked_profiles.get(channel)))
            record_horizons(channel, store=tracker.store)
            try:
                if not provider_health.blocked("Gemini"):
                    tracker.postmortems(channel)
            except (BudgetStop, NeedsYou) as e:
                log.info("Horizon reviews deferred: %s", type(e).__name__)
            autonomy.learn_from_measurement(cid, channel, tracker.store)
            rotate_enrolled(channel, store=tracker.store)
            try:
                ingest.channel()
            except (RuntimeError, OSError) as e:
                log.info("Competitor ingestion skipped: %s", type(e).__name__)
    if autonomy.is_autonomy_enabled():
        ingest.public_sources()
