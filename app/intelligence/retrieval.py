"""Knowledge search (T28): what the studio already knows, found by words. Postgres full-text search when the database
is on; the same search counted in code when it is off or fails. No new table and no copy to keep in step: the documents
are read where they live and ranked in one query. No AI.
"""
import math
import re
from collections import Counter
from typing import List, Optional

from app import db
from app.core import logs
from app.intelligence import evidence, knowledge, production
from app.studio import growth, lessons, playbook, youtube

log = logs.get("retrieval")
_WORD = re.compile(r"[A-Za-z0-9ऀ-ॿ]+")          # \w would split Hindi at its vowel signs
_STOP = set("a an and are as at be by can do does for from how i in is it me my of on or our should that the there this "
            "to was we what when which who why will with you your".split())


def stem(w: str) -> str:
    for end in ("ing", "ed", "es", "s"):
        if w.isascii() and w.endswith(end) and len(w) - len(end) >= 3:
            return w[: -len(end)]
    return w


def terms(text: str) -> List[str]:
    return [stem(w) for w in _WORD.findall(str(text or "").lower()) if w not in _STOP]


def documents(cid: Optional[str] = None) -> List[dict]:
    """{id, kind, title, text, source}: everything that can be found and cited."""
    out = [{"id": f"guide:{i['id']}", "kind": "YouTube guidance", "title": i["title"], "text": " ".join(i["points"]),
            "source": i["url"]} for i in knowledge.ITEMS]
    out += [{"id": f"lesson:{x['id']}", "kind": "channel lesson", "title": x["area"], "text": x["lesson"],
             "source": x.get("evidence") or x.get("source") or ""} for x in playbook.active(cid, 80)]
    out += [{"id": f"mistake:{x['id']}", "kind": "repeated mistake", "title": x["area"],
             "text": f"{x['mistake'] or ''} {x['correct'] or ''}".strip(), "source": f"seen {x['count']} times"}
            for x in lessons.listing()]
    genres = [g["genre"] for g in evidence.by_genre(cid)["genres"]]
    for g in evidence.by_genre(cid)["genres"]:
        figures = [f"{g['videos']} videos made", f"{g['videos_on_youtube']} on YouTube", f"{g['views']} views"]
        figures += [f"average {g['avg_pct']}% watched"] if g["avg_pct"] is not None else []
        figures += [f"{g['subs_per_1000']} subscribers per 1,000 views"] if g["subs_per_1000"] is not None else []
        out.append({"id": f"genre:{g['genre']}", "kind": "genre figures", "title": f"{g['genre']} genre results",
                    "text": ", ".join(figures) + f" ({g['confidence']} confidence)", "source": "counted from your videos"})
    for r in production.rows(cid):
        figures = [f"{r['genre']} video", f"{r['minutes']} minutes"]
        figures += [f"{r['views']} views"] if r.get("views") is not None else ["no YouTube figures"]
        figures += [f"{r['avg_pct']}% watched"] if r.get("avg_pct") is not None else []
        figures += [f"cost ${r['usd']}"] if r.get("usd") else []
        out.append({"id": f"video:{r['slug']}", "kind": "your video", "title": str(r.get("title") or r["slug"]),
                    "text": ", ".join(figures), "source": "studio records and YouTube figures",
                    "links": [f"genre:{r['genre']}"] if r.get("genre") in genres else []})
    with growth.scope(cid):
        market = youtube.data().get("market", [])[:25]
    out += [{"id": f"market:{m['id']}", "kind": "another channel's video", "title": m["title"],
             "text": f"by {m['channel']}: {m['views']} views, {m['outlier']} times their usual, {m['minutes']} minutes, {m['published']}",
             "source": f"https://youtu.be/{m['id']}"} for m in market]
    return out


def _in_code(query: List[str], docs: List[dict]) -> List[tuple]:
    """Okapi BM25 over title and text."""
    words = [terms(f"{d['title']} {d['title']} {d['text']}") for d in docs]
    average = sum(map(len, words)) / len(words) or 1
    wanted = set(query)
    counts = [Counter(t for t in w if t in wanted) for w in words]      # only the query's words, counted once
    spread = Counter(t for c in counts for t in c)                       # in how many documents each one appears
    scores = []
    for i, doc in enumerate(words):
        score = 0.0
        for t in wanted:
            tf = counts[i][t]
            if tf:
                n = spread[t]
                score += math.log(1 + (len(words) - n + 0.5) / (n + 0.5)) * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(doc) / average))
        if score:
            scores.append((score, i))
    return sorted(scores, key=lambda x: (-x[0], x[1]))


def _in_postgres(question: str, docs: List[dict], k: int) -> List[tuple]:
    words = [w for w in _WORD.findall(question.lower()) if w not in _STOP]       # postgres stems them itself
    rows = db.query(
        """SELECT i, ts_rank_cd(to_tsvector('english', body), q, 1) AS score
           FROM unnest(%s::int[], %s::text[]) AS t(i, body), to_tsquery('english', %s) AS q
           WHERE to_tsvector('english', body) @@ q ORDER BY score DESC, i LIMIT %s""",
        (list(range(len(docs))), [f"{d['title']} {d['title']} {d['text']}" for d in docs], " | ".join(words), k))
    return [(float(r["score"]), r["i"]) for r in rows]


def search(question: str, k: int = 5, cid: Optional[str] = None, docs: Optional[List[dict]] = None) -> dict:
    docs = documents(cid) if docs is None else docs
    query = terms(question)
    how, found = "code", None
    if query and docs and db.enabled():
        try:
            found, how = _in_postgres(question, docs, k), "postgres"
        except Exception as e:  # noqa: BLE001 - the search in code still answers
            log.warning("database search failed (%s) - searching in code", type(e).__name__)
    if found is None:
        found = _in_code(query, docs)[:k] if query and docs else []
    return {"how": how, "items": [{**docs[i], "score": round(s, 3)} for s, i in found]}
