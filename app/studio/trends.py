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
from typing import Dict, List

from app.core import costs, logs
from app.studio import genres, growth, youtube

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
FORMATS: Dict[str, str] = {           # emerging formats watched beside the genres
    "ai_drama": "AI drama hindi",
    "micro_drama": "micro drama hindi episode",
    "dubbed_drama": "chinese drama hindi dubbed",
    "ai_story": "AI animated story hindi",
}


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _window(q: str, after: datetime, before: datetime, n: int = 25) -> List[dict]:
    r = youtube._get(f"{youtube.DATA_API}/search", part="snippet", q=q, type="video", order="viewCount",
                     maxResults=n, regionCode="IN", relevanceLanguage="hi",
                     publishedAfter=_iso(after), publishedBefore=_iso(before))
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


def _stats(now_v: List[dict], prev_v: List[dict]) -> dict:
    med = lambda xs: round(statistics.median(xs)) if xs else 0   # noqa: E731
    pd_now = med([v["per_day"] for v in now_v])
    pd_prev = med([v["per_day"] for v in prev_v])
    big = sum(1 for v in now_v if v["views"] >= 100_000)
    longs = [v for v in now_v if not v["short"]]
    return {"videos": len(now_v), "median_views": med([v["views"] for v in now_v]), "median_per_day": pd_now,
            "big_videos_30d": big, "shorts_share": round(sum(v["short"] for v in now_v) / max(1, len(now_v)), 2),
            "median_long_minutes": med([v["minutes"] for v in longs]) if longs else None,
            "momentum": round(pd_now / pd_prev, 2) if pd_prev else None,
            "saturation": "crowded" if big >= 10 else "competitive" if big >= 4 else "open",
            "top": now_v[:8]}


def scan(say=None) -> dict:
    """Pull the demand map from YouTube (needs a connected channel for the API calls)."""
    say = say or (lambda m: None)
    if not youtube.connected():
        raise youtube.NotConnected("Connect a YouTube channel first - the demand map reads YouTube's own data")
    now = datetime.now(timezone.utc)
    m30, m60 = now - timedelta(days=30), now - timedelta(days=60)
    out = {"at": time.time(), "genres": {}, "formats": {}}
    for i, (gid, qs) in enumerate(QUERIES.items()):
        if not genres.is_valid(gid):
            continue
        say(f"Reading YouTube for {genres.get(gid)['label']} ({i + 1}/{len(QUERIES)})…")
        cur, prev = [], []
        for q in qs[:1]:
            cur += _window(q, m30, now)
            prev += _window(q, m60, m30, n=15)
        out["genres"][gid] = {"query": qs[0], **_stats(cur, prev)}
    for k, q in FORMATS.items():
        say(f"Checking emerging format: {q}…")
        out["formats"][k] = {"query": q, **_stats(_window(q, m30, now), [])}
    say("Reading India's most-popular chart…")
    try:
        chart = youtube._get(f"{youtube.DATA_API}/videos", part="snippet,statistics", chart="mostPopular",
                             regionCode="IN", maxResults=50)
        out["chart"] = [{"id": x["id"], "title": x["snippet"]["title"], "channel": x["snippet"]["channelTitle"],
                         "views": int(x["statistics"].get("viewCount", 0))} for x in chart.get("items", [])]
    except Exception as e:  # noqa: BLE001
        log.info("chart skipped: %s", e)
        out["chart"] = []
    say("The market analyst is reading the numbers…")
    out["analysis"] = analyse(out)
    growth._write("demand.json", out)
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
        "You are a YouTube market analyst for Hindi channels. Read ONLY the numbers given (YouTube search results for "
        "the last 30 days vs the 30 days before, India's most-popular chart). For each genre: is demand rising, "
        "steady, saturated, declining or open - and why, citing the exact numbers (median views/day, momentum, big "
        "videos, Shorts share) and example video titles. List the topics/title patterns that are overdone (viewers "
        "have seen them too often) and fresh angles that would stand out while still meeting the demand. Then the "
        "emerging formats (e.g. AI dramas, micro-dramas): what they are, why they work, and how a still-picture "
        "narrated Hindi studio could do it well. Never invent numbers; if the data is thin, say so and set low "
        "confidence. Nothing sexual or explicit is ever suggested, even where such content trends.",
        json.dumps(slim, ensure_ascii=False)[:100000], ANALYSIS_SCHEMA, effort="medium", max_tokens=20000)


def demand() -> dict:
    return growth._read("demand.json", {}) or {}


def for_prompt() -> str:
    """The demand map in short, for the analyst and the story scout."""
    d = demand()
    a = d.get("analysis") or {}
    if not a:
        return ""
    lines = [f"- {g['genre']}: {g['status']} ({g['evidence']['reasoning'][:160]}); overdone: "
             f"{'; '.join(g['overdone'][:4])}; fresh: {'; '.join(g['fresh_angles'][:3])}" for g in a.get("genres", [])]
    lines += [f"- emerging format {e['format']}: {e['why_it_works'][:160]}" for e in a.get("emerging", [])]
    return "YOUTUBE DEMAND MAP (last 30 days, India, Hindi):\n" + "\n".join(lines)
