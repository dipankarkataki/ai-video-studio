"""The demand map: what Hindi YouTube is watching right now, per genre and for emerging formats - from YouTube's own
data, not guesses.

For every genre (and a few emerging formats such as AI dramas / micro-dramas), it searches YouTube India (Hindi) for
videos published in the last 30 days, ranked by views, and the 30 days before that; reads their real view counts,
lengths and ages; and computes demand (median views per day), saturation (how many big recent videos), momentum
(this month vs last month) and the share of Shorts. India's most-popular chart is pulled too. Then the market
analyst explains it: which genres are rising, saturated or open, which topics/title patterns are overdone, and the
fresh angles that would stand out - every point tied to the numbers.

Quota: about 2 searches per genre (100 units each) - roughly 2,500 of the 10,000 free daily units, once a week.
Stored in workspace/growth/demand.json (shared by all channels).
"""
import statistics
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from app.core import language
from app.core import costs, logs
from app.studio import genres, growth, youtube, guidelines

log = logs.get("trends")

QUERIES: Dict[str, List[str]] = {
    "devotional": ["पौराणिक कथा", "भगवान की कहानी"],
    "educational": ["रोचक तथ्य हिंदी", "कैसे काम करता है हिंदी"],
    "history": ["इतिहास की कहानी", "भारतीय इतिहास रहस्य"],
    "horror": ["भूतिया कहानी", "हॉरर स्टोरी हिंदी"],
    "mystery": ["रहस्यमयी कहानी", "मर्डर मिस्ट्री हिंदी"],
    "fantasy": ["जादुई कहानी", "fantasy story hindi"],
    "scifi": ["साइंस फिक्शन कहानी", "future story hindi"],
    "comedy": ["कॉमेडी कहानी", "funny story hindi"],
    "kids": ["बच्चों की कहानी", "moral story hindi"],
    "motivational": ["मोटिवेशनल कहानी", "प्रेरणादायक कहानी"],
    "drama": ["हिंदी ड्रामा कहानी", "emotional story hindi"],
}
# EN: what an English-speaking audience types, read on YouTube in the US and in English (decision for Third Eye Lore)
QUERIES_EN: Dict[str, List[str]] = {
    "devotional": ["hindu mythology stories", "mythology explained"],
    "educational": ["interesting facts explained", "how it works explained"],
    "history": ["ancient history mysteries", "history story documentary"],
    "horror": ["scary folklore stories", "horror story animated"],
    "mystery": ["unsolved mystery explained", "murder mystery story"],
    "fantasy": ["mythical creatures explained", "fantasy story animated"],
    "scifi": ["sci fi short story", "future story animated"],
    "comedy": ["funny animated story", "comedy short story"],
    "kids": ["bedtime stories for kids", "moral stories for kids"],
    "motivational": ["motivational story", "inspirational life story"],
    "drama": ["emotional story animated", "drama story"],
}
FORMATS_EN: Dict[str, str] = {
    "ai_drama": "AI drama story",
    "micro_drama": "micro drama episode",
    "ai_story": "AI animated story",
}
REGION = {"hi": ("IN", "hi", "India", "Hindi"), "en": ("US", "en", "US", "English")}


def _region() -> tuple:
    """(regionCode, relevanceLanguage, place, language) for the current channel's language."""
    return REGION[language.current()]


def _file() -> str:
    return "demand.json" if language.current() == "hi" else f"demand-{language.current()}.json"


FORMATS: Dict[str, str] = {           # emerging formats watched beside the genres
    "ai_drama": "AI drama hindi",
    "micro_drama": "micro drama hindi episode",
    "dubbed_drama": "chinese drama hindi dubbed",
    "ai_story": "AI animated story hindi",
}


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _window(q: str, after: datetime, before: datetime, n: int = 25, supply: Optional[dict] = None) -> List[dict]:
    r = youtube._get(f"{youtube.DATA_API}/search", part="snippet", q=q, type="video", order="viewCount",
                     maxResults=n, regionCode=_region()[0], relevanceLanguage=_region()[1],
                     publishedAfter=_iso(after), publishedBefore=_iso(before))
    if supply is not None:   # how many videos YouTube found for it in the window (approximate) = supply
        supply["total"] = int((r.get("pageInfo") or {}).get("totalResults") or 0)
    ids = [i["id"]["videoId"] for i in r.get("items", []) if i.get("id", {}).get("videoId")]
    if not ids:
        return []
    v = youtube._get(f"{youtube.DATA_API}/videos", part="snippet,statistics,contentDetails", id=",".join(ids))
    now = datetime.now(timezone.utc)
    out = []
    for x in v.get("items", []):
        pub = datetime.fromisoformat(x["snippet"]["publishedAt"].replace("Z", "+00:00"))
        secs = youtube._iso_seconds(x["contentDetails"].get("duration", ""))
        views = int(x["statistics"].get("viewCount", 0))
        days = max(1.0, (now - pub).total_seconds() / 86400)
        out.append({"id": x["id"], "title": x["snippet"]["title"], "channel": x["snippet"]["channelTitle"],
                    "published": pub.date().isoformat(), "views": views, "per_day": round(views / days),
                    "minutes": round(secs / 60, 1), "short": secs <= 60})
    return sorted(out, key=lambda x: -x["views"])


def _stats(now_v: List[dict], prev_v: List[dict], supply: int = 0) -> dict:
    med = lambda xs: round(statistics.median(xs)) if xs else 0   # noqa: E731
    pd_now = med([v["per_day"] for v in now_v])
    pd_prev = med([v["per_day"] for v in prev_v])
    big = sum(1 for v in now_v if v["views"] >= 100_000)
    longs = [v for v in now_v if not v["short"]]
    top3 = sum(v["views"] for v in now_v[:3])
    return {"videos": len(now_v), "supply_30d": supply, "median_views": med([v["views"] for v in now_v]), "median_per_day": pd_now,
            "top3_share": round(top3 / max(1, sum(v["views"] for v in now_v)), 2),
            "big_videos_30d": big, "shorts_share": round(sum(v["short"] for v in now_v) / max(1, len(now_v)), 2),
            "median_long_minutes": med([v["minutes"] for v in longs]) if longs else None,
            "momentum": round(pd_now / pd_prev, 2) if pd_prev else None,
            "saturation": None,        # set across genres in _rank (demand vs supply)
            "top": now_v[:8]}


def _rank(items: Dict[str, dict]) -> None:
    """Saturation compares demand (median views/day of the top videos) with supply (videos YouTube found that
    month), ranked across the genres in this scan: top third = open, bottom third = crowded. (The top-25-by-views
    sample alone can't show saturation - every genre's top 25 are big videos.)"""
    import math
    scored = {k: s["median_per_day"] / math.log10(max(10, s.get("supply_30d") or 10)) for k, s in items.items()}
    order = sorted(scored, key=lambda k: -scored[k])
    n = len(order)
    for i, k in enumerate(order):
        items[k]["opportunity"] = round(scored[k])
        items[k]["saturation"] = "open" if i < n / 3 else "competitive" if i < 2 * n / 3 else "crowded"


def scan(say=None) -> dict:
    """Pull the demand map from YouTube (needs a connected channel for the API calls)."""
    say = say or (lambda m: None)
    if not youtube.connected():
        raise youtube.NotConnected("Connect a YouTube channel first - the demand map reads YouTube's own data")
    now = datetime.now(timezone.utc)
    m30, m60 = now - timedelta(days=30), now - timedelta(days=60)
    out = {"at": time.time(), "genres": {}, "formats": {}}
    english = language.is_english()
    queries, formats = (QUERIES_EN, FORMATS_EN) if english else (QUERIES, FORMATS)
    for i, (gid, qs) in enumerate(queries.items()):
        if not genres.is_valid(gid):
            continue
        say(f"Reading YouTube for {genres.get(gid)['label']} ({i + 1}/{len(queries)})…")
        sup = {}
        cur = _window(qs[0], m30, now, supply=sup)
        prev = _window(qs[0], m60, m30, n=15)
        out["genres"][gid] = {"query": qs[0], **_stats(cur, prev, sup.get("total", 0))}
    _rank(out["genres"])
    for k, q in formats.items():
        say(f"Checking emerging format: {q}…")
        sup = {}
        out["formats"][k] = {"query": q, **_stats(_window(q, m30, now, supply=sup), [], sup.get("total", 0))}
    say(f"Reading {_region()[2]}'s most-popular chart…" if not english else "Reading the US most-popular chart…")
    try:
        chart = youtube._get(f"{youtube.DATA_API}/videos", part="snippet,statistics", chart="mostPopular",
                             regionCode=_region()[0], maxResults=50)
        out["chart"] = [{"id": x["id"], "title": x["snippet"]["title"], "channel": x["snippet"]["channelTitle"],
                         "views": int(x["statistics"].get("viewCount", 0))} for x in chart.get("items", [])]
    except Exception as e:  # noqa: BLE001
        log.info("chart skipped: %s", e)
        out["chart"] = []
    say("The market analyst is reading the numbers…")
    out["analysis"] = analyse(out)
    growth._write(_file(), out)
    return out


EVIDENCE = {"type": "object", "properties": {
    "reasoning": {"type": "string"},
    "data": {"type": "array", "items": {"type": "object", "properties": {
        "metric": {"type": "string"}, "value": {"type": "string"}, "source": {"type": "string"}},
        "required": ["metric", "value", "source"]}},
    "confidence": {"type": "string", "enum": ["high", "medium", "low"]}},
    "required": ["reasoning", "data", "confidence"]}

ANALYSIS_SCHEMA = {"type": "object", "properties": {
    "genres": {"type": "array", "items": {"type": "object", "properties": {
        "genre": {"type": "string"}, "status": {"type": "string", "enum": ["rising", "steady", "saturated", "declining", "open"]},
        "overdone": {"type": "array", "items": {"type": "string"}, "description": "Topics/title patterns seen again and again"},
        "fresh_angles": {"type": "array", "items": {"type": "string"}, "description": "Different takes that would stand out"},
        "evidence": EVIDENCE}, "required": ["genre", "status", "overdone", "fresh_angles", "evidence"]}},
    "emerging": {"type": "array", "items": {"type": "object", "properties": {
        "format": {"type": "string"}, "what_it_is": {"type": "string"}, "why_it_works": {"type": "string"},
        "how_we_could_do_it": {"type": "string"}, "evidence": EVIDENCE},
        "required": ["format", "what_it_is", "why_it_works", "how_we_could_do_it", "evidence"]}},
    "summary": {"type": "string"}}, "required": ["genres", "emerging", "summary"]}


MARKET_SYSTEM = (
    "You are a YouTube market analyst for Hindi channels. Read ONLY the numbers given (YouTube search results for "
        "the last 30 days vs the 30 days before, India's most-popular chart). For each genre: is demand rising, "
        "steady, saturated, declining or open - and why, citing the exact numbers (median views/day of the top "
        "videos = demand, supply_30d = how many videos were published = competition, opportunity and saturation "
        "rank demand against supply, momentum vs last month, top3_share = winner-takes-all, Shorts share) and "
        "example video titles. Note: big_videos_30d is from a top-25-by-views sample, so it is not a saturation "
        "measure on its own. List the topics/title patterns that are overdone (viewers "
        "have seen them too often) and fresh angles that would stand out while still meeting the demand. Then the "
        "emerging formats (e.g. AI dramas, micro-dramas): what they are, why they work, and how a still-picture "
        "narrated Hindi studio could do it well. Never invent numbers; if the data is thin, say so and set low "
        "confidence. Nothing sexual or explicit is ever suggested, even where such content trends. Write everything "
        "in clear English; quote Hindi video titles in Hinglish (Roman letters).")



def analyse(d: dict) -> dict:
    from app.ai import llm
    costs.step.set("demand map")
    slim = {"genres": {g: {k: v for k, v in s.items() if k != "top"} | {"top_titles": [
        f"{t['title']} - {t['views']:,} views, {t['per_day']:,}/day, {t['minutes']} min, {t['published']}" for t in s["top"]]}
        for g, s in d["genres"].items()},
        "formats": {f: {k: v for k, v in s.items() if k != "top"} | {"top_titles": [
            f"{t['title']} - {t['views']:,} views, {t['per_day']:,}/day" for t in s["top"]]} for f, s in d["formats"].items()},
        "india_most_popular": [f"{c['title']} - {c['views']:,}" for c in d.get("chart", [])[:40]]}
    import json
    return llm._json(
        guidelines.get("growth.market_analyst"),
        json.dumps(slim, ensure_ascii=False)[:100000], ANALYSIS_SCHEMA, effort="medium", max_tokens=20000)


def demand() -> dict:
    return growth._read(_file(), {}) or {}


def niche_sample(genre: str) -> dict:
    """An API-only demand sample for one niche; no model calls or demand-map overwrite."""
    queries = QUERIES_EN if language.is_english() else QUERIES
    q = (queries.get(genres.main(genre)) or next(iter(queries.values())))[0]
    now = datetime.now(timezone.utc)
    m30, m60 = now - timedelta(days=30), now - timedelta(days=60)
    supply: dict = {}
    current = _window(q, m30, now, n=15, supply=supply)
    previous = _window(q, m60, m30, n=15)
    return {"query": q, **_stats(current, previous, supply.get("total", 0))}


def for_prompt() -> str:
    """The demand map in short, for the analyst and the story scout."""
    d = demand()
    a = d.get("analysis") or {}
    if not a:
        return ""
    lines = [f"- {g['genre']}: {g['status']} ({g['evidence']['reasoning'][:160]}); overdone: "
             f"{'; '.join(g['overdone'][:4])}; fresh: {'; '.join(g['fresh_angles'][:3])}" for g in a.get("genres", [])]
    lines += [f"- emerging format {e['format']}: {e['why_it_works'][:160]}" for e in a.get("emerging", [])]
    return f"YOUTUBE DEMAND MAP (last 30 days, {_region()[2]}, {_region()[3]}):\n" + "\n".join(lines)
