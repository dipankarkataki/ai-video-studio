"""Sound effects placed at exact moments of a scene (thunder, door creak, sword clash, gasp of a crowd…).

Where a sound comes from, in order:
  1. your own library: any audio file in assets/sfx/ (sub-folders ok; name files by what they are)
  2. sounds found earlier (assets/sfx/_found/, reused for free)
  3. free online libraries - only licences that allow monetised YouTube use:
       Freesound (CC0 only; needs the free FREESOUND_API_KEY) and Wikimedia Commons (public domain / CC0 / CC BY;
       CC BY sounds are credited automatically in the YouTube description and production/credits.md)
Every online candidate is LISTENED TO by Gemini, which picks the best one and the exact seconds where the sound
happens; it is cut, faded and level-matched before use.
When the exact sound isn't available, a SIMILAR one is used instead (never silence where the story needs a sound):
  - the listening call already scores every candidate: 7+ = the exact sound, 5-6 = a close, similar sound;
  - if a search finds nothing usable, one broader search (e.g. 'iron gate creak' → 'metal creak') is tried;
  - last, the closest sound in your library / the found sounds.
"Find similar" (and Autopilot) goes one step further for what is still missing: it asks for the main sound only
('footsteps on mud and bamboo snapping' → 'footsteps on mud'), then searches its bare words ('footsteps mud').
Similar sounds are marked "≈ similar" in the scene editor; the effect is skipped only if nothing is even close.
"""
import contextvars
import hashlib
import html
import json
import re
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

from google.genai import types

from app.media import ffmpeg as media
from app.core.config import FREESOUND_API_KEY, GEMINI_FAST_MODEL, ROOT
from app.studio import guidelines

LIB = ROOT / "assets" / "sfx"
FOUND = LIB / "_found"
INDEX = FOUND / "index.json"
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".oga", ".opus"}
UA = "HindiVideoStudio/1.0 (sound-effect lookup)"
MAX_DL = 15 * 1024 * 1024
MAX_SFX_SECONDS = 8.0
OK_LICENCE = re.compile(r"^(public domain|pd|cc0|cc[- ]zero|cc by \d(\.\d)?|cc-by-\d(\.\d)?)", re.I)
_lock = threading.Lock()

LIB.mkdir(parents=True, exist_ok=True)
FOUND.mkdir(parents=True, exist_ok=True)
_readme = LIB / "README.txt"
if not _readme.exists():
    _readme.write_text("Put your own sound-effect files here (wav/mp3/ogg/flac). Name them by what they are, e.g.\n"
                       "thunder-crack.wav, door-creak.mp3, sword-clash.wav, crowd-gasp.ogg. Sub-folders are fine.\n"
                       "The AI uses these first. _found/ holds effects downloaded from free libraries (reused).\n")


def _norm(desc: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", desc.lower()).strip()


def _index() -> Dict[str, dict]:
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _save_index(idx: Dict[str, dict]) -> None:
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(INDEX)


def library() -> List[dict]:
    """Your files + previously found effects, each with an id and a description."""
    items = []
    for p in sorted(LIB.rglob("*")):
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in AUDIO_EXT and FOUND not in p.parents:
            items.append({"id": "lib:" + p.relative_to(LIB).as_posix(), "desc": re.sub(r"[_\-.]+", " ", p.stem),
                          "file": p, "licence": "your file"})
    for k, v in _index().items():
        f = FOUND / v["file"]
        if f.exists():
            items.append({**v, "id": "found:" + v["file"], "desc": v.get("desc", k), "file": f})
    return items


# ================================================================ online search

ALLOWED_HOSTS = ("freesound.org", "wikimedia.org")


def _allowed(host: Optional[str]) -> bool:
    return any(host == h or (host or "").endswith("." + h) for h in ALLOWED_HOSTS)


def _get(url: str, binary: bool = False, limit: int = MAX_DL):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not _allowed(u.hostname):
        raise ValueError(f"refusing to download from {u.hostname}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})  # noqa: S310 - https + allowlisted host (checked above)
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - https + allowlisted host, checked above
        final = urllib.parse.urlparse(r.geturl())  # a redirect must not lead somewhere else
        if final.scheme != "https" or not _allowed(final.hostname):
            raise ValueError(f"refusing redirect to {final.hostname}")
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file too large")
    return data if binary else json.loads(data.decode("utf-8"))


def _freesound(query: str) -> List[dict]:
    if not FREESOUND_API_KEY:
        return []
    q = urllib.parse.urlencode({
        "query": query, "page_size": 5, "fields": "id,name,url,license,username,duration,previews",
        "filter": 'license:"Creative Commons 0" duration:[0.2 TO 30]', "token": FREESOUND_API_KEY})
    try:
        res = _get("https://freesound.org/apiv2/search/text/?" + q)
    except Exception:  # noqa: BLE001
        return []
    return [{"source": "Freesound", "title": r["name"], "author": r["username"], "licence": "CC0",
             "page": r["url"], "download": r["previews"]["preview-hq-mp3"]} for r in res.get("results", [])]


# Commons also holds people reading words aloud (dictionary pronunciations): never a sound effect
SPOKEN_FILE = re.compile(r"^(LL-Q\d+|(En|De|Fr|Es|Hi|It|Ja|Nl|Pl|Pt|Ru|Sv|Zh|Ar|Bn|Ta|Te|Ur)(-[a-z]{2,5})?-)|pronunciation")


def _commons(query: str) -> List[dict]:
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"{query} filetype:audio", "gsrlimit": 40, "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata", "iiextmetadatafilter": "LicenseShortName|Artist"})
    try:
        res = _get("https://commons.wikimedia.org/w/api.php?" + q)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for p in (res.get("query") or {}).get("pages", {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        lic = ((ii.get("extmetadata") or {}).get("LicenseShortName") or {}).get("value", "")
        if SPOKEN_FILE.search(p["title"].replace("File:", "")):
            continue
        if not OK_LICENCE.match(lic.strip()) or re.search(r"\b(sa|nc|nd)\b", lic, re.I) or ii.get("size", 0) > MAX_DL:
            continue  # only licences that are safe for monetised YouTube videos
        artist = re.sub(r"<[^>]+>", "", html.unescape(((ii.get("extmetadata") or {}).get("Artist") or {}).get("value", "")))
        out.append({"source": "Wikimedia Commons", "title": p["title"].replace("File:", ""),
                    "author": artist.strip()[:80] or "unknown", "licence": lic.strip(),
                    "page": ii.get("descriptionurl", ""), "download": ii.get("url", "")})
    return out[:5]


def _listen_and_pick(desc: str, cands: List[dict], work: Path) -> Optional[dict]:
    """Gemini listens to the candidates and returns the best one with the exact seconds of the sound."""
    from app.ai.gemini import _retry, client
    parts, usable = [], []
    for i, c in enumerate(cands):
        try:
            raw = work / f"c{i}{Path(urllib.parse.urlparse(c['download']).path).suffix or '.mp3'}"
            raw.write_bytes(_get(c["download"], binary=True))
            prev = work / f"c{i}.wav"   # first 30 s, mono - enough to judge and small to send
            media.run(["-i", str(raw), "-t", "30", "-ac", "1", "-ar", "22050", str(prev)])
            c = {**c, "raw": raw, "seconds": media.duration(prev)}
            parts += [f"Candidate {len(usable)} ({c['seconds']:.1f}s):",
                      types.Part.from_bytes(data=prev.read_bytes(), mime_type="audio/wav")]
            usable.append(c)
        except Exception:  # noqa: BLE001 - skip broken downloads
            continue
    if not usable:
        return None
    schema = {"type": "object", "properties": {
        "best": {"type": "integer", "description": "index of the best candidate, -1 if none fits"},
        "start": {"type": "number"}, "end": {"type": "number"},
        "score": {"type": "integer", "description": "0-10: 7+ = the very sound asked for; 5-6 = a similar sound that would "
                                                   "work in its place (same kind/feel); clean = no music, no speech"},
        "description": {"type": "string", "description": "what the chosen clip sounds like, 5-12 words"}},
        "required": ["best", "start", "end", "score", "description"]}
    r = _retry(lambda: client().models.generate_content(
        model=GEMINI_FAST_MODEL,     # judging sounds is a light task
        contents=[f"I need this sound effect for a video: '{desc}'. Listen to each candidate. Pick the one that "
                  "matches best and is clean (no music, no speech, no unrelated noise). Give the start and end "
                  f"second of the best single occurrence of the sound (at most {MAX_SFX_SECONDS:.0f} seconds; "
                  "include its natural tail). If none is exactly it, pick the closest SIMILAR sound that would work in "
                  "its place (score 5-6). best=-1 only if nothing is even close.", *parts],
        config=types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=schema)))
    j = json.loads(r.text)
    if j.get("best", -1) < 0 or j["best"] >= len(usable) or j.get("score", 0) < 5:
        return None
    c = usable[j["best"]]
    start = max(0.0, float(j.get("start") or 0))
    end = min(float(j.get("end") or start + 3), start + MAX_SFX_SECONDS, c["seconds"])
    return {**c, "start": start, "end": max(end, start + 0.3), "score": j["score"], "heard": j.get("description", ""),
            "similar": j["score"] < 7}


_JOINED = re.compile(r",|;|\b(?:and|mixed with|followed by|with|as|while|then)\b", re.I)
_EXTRA = set("a an the of on in into over through against from to at heavy light soft loud deep slow fast quick gentle "
             "quiet quietly softly sharp sharply distant dry wet cold warm small large single".split())


def main_sound(desc: str) -> str:
    """The first sound of a combined request - free libraries rarely have two sounds in one file."""
    first = _JOINED.split(desc, 1)[0].strip()
    return first if len(first.split()) >= 2 else desc.strip()


def bare_words(desc: str) -> str:
    """Search words only: 'heavy footsteps on wet mud' → 'footsteps mud'."""
    return " ".join([w for w in _norm(desc).split() if w not in _EXTRA][:3])


def _search(keywords: str) -> List[dict]:
    cands = _freesound(keywords) + _commons(keywords)
    words = keywords.split()
    if len(cands) < 3 and len(words) > 1:  # broaden: the main noun alone ('thunder clap' → 'thunder')
        seen = {c["download"] for c in cands}
        cands += [c for c in _freesound(words[0]) + _commons(words[0]) if c["download"] not in seen]
    return cands


def _fetch(desc: str, keywords: str, broad: str = "") -> Optional[dict]:
    """Search, listen, cut and store one effect (the exact sound, else a similar one). Returns its index entry."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        cands = _search(keywords)
        best = _listen_and_pick(desc, cands[:5], Path(tmp)) if cands else None
        if not best and broad and broad.lower() != keywords.lower():   # one broader try, only when needed
            seen = {c["download"] for c in cands}
            more = [c for c in _search(broad) if c["download"] not in seen]
            best = _listen_and_pick(desc, more[:5], Path(tmp)) if more else None
        if not best:
            return None
        name = re.sub(r"[^a-z0-9]+", "-", _norm(desc))[:40].strip("-") + "-" + hashlib.sha1(
            best["download"].encode(), usedforsecurity=False).hexdigest()[:6] + ".wav"
        dst = FOUND / name
        dur = best["end"] - best["start"]
        fade = min(0.4, dur / 3)
        media.run(["-ss", f"{best['start']:.2f}", "-t", f"{dur:.2f}", "-i", str(best["raw"]),
                   "-af", f"afade=t=in:d=0.02,afade=t=out:st={max(0, dur - fade):.2f}:d={fade:.2f},"
                          "loudnorm=I=-18:TP=-2:LRA=11,aresample=48000",
                   "-ac", "2", str(dst)])
    return {"file": name, "desc": best["heard"] or desc, "asked": desc, "source": best["source"],
            "title": best["title"], "author": best["author"], "licence": best["licence"], "page": best["page"],
            "score": best["score"], "similar": bool(best.get("similar"))}


# ================================================================ public

SFX_SYSTEM = (
    "You are a film sound editor. For each needed sound effect, {rule}; otherwise leave match empty and give "
        "short search keywords (e.g. 'thunder clap', 'wooden door creak', 'sword clash metal'), broader words for a "
        "similar sound, and the closest similar library item that could stand in for it (or '').")



def resolve_many(descs: List[str], log=lambda s: None, similar_first: bool = False) -> Dict[str, Optional[dict]]:
    """{description: {"path", "licence", "credit"...} or None}. One AI call matches the library; missing effects
    are searched online in parallel.
    similar_first: for sounds already searched without success - a similar library sound is accepted outright
    (the library grows as other videos find sounds), and online only the broader search is tried (the exact one
    already failed, so repeating it would only cost)."""
    from app.ai import llm
    wanted = list(dict.fromkeys(d.strip() for d in descs if d and d.strip()))
    if not wanted:
        return {}
    lib = library()
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
        "sound": {"type": "string"}, "match": {"type": "string", "description": "library id, or '' if none fits well"},
        "keywords": {"type": "string", "description": "2-4 English search words for a sound-effect library"},
        "broad_keywords": {"type": "string", "description": "1-2 broader words for a similar sound (e.g. 'metal creak')"},
        "similar": {"type": "string", "description": "library id of the closest SIMILAR sound usable in its place, or ''"}},
        "required": ["sound", "match", "keywords", "broad_keywords", "similar"]}}}, "required": ["items"]}
    rule = ("pick a library item if it is the same kind of sound OR a similar sound that would work in its place "
            "(same feel and use - e.g. 'metal creak' for 'iron gate creak'); leave match empty only if nothing is close"
            if similar_first else "pick a library item only if it is clearly the same kind of sound")
    res = llm._json(
        guidelines.get("sound.effect_finder").replace("{rule}", str(rule)),
        "Needed:\n" + "\n".join(f"- {d}" for d in wanted)
        + "\n\nLibrary:\n" + ("\n".join(f"- {i['id']}: {i['desc']}" for i in lib) or "(empty)"),
        schema, effort="low", max_tokens=4000)
    by_id = {i["id"]: i for i in lib}
    plan = {it["sound"].strip(): it for it in res.get("items", [])}
    out: Dict[str, Optional[dict]] = {}
    todo = []
    for d in wanted:
        it = plan.get(d) or {"match": "", "keywords": d}
        hit = by_id.get(it.get("match") or "")
        if hit:
            out[d] = {**_entry(hit), "similar": True} if similar_first else _entry(hit)
        else:
            todo.append((d, it.get("keywords") or d, it.get("broad_keywords") or "", it.get("similar") or ""))

    def work(item):
        d, kw, broad, similar = item
        try:
            e = _fetch(d, broad or kw) if similar_first else _fetch(d, kw, broad)
            near = by_id.get(similar)
            main = main_sound(d)
            words = bare_words(main)
            if similar_first and not e and not near and (main != d or words != _norm(d)):   # ask again, simpler
                e = _fetch(main, main, words)
                if e:
                    e = {**e, "asked": d, "similar": True}
        except Exception as ex:  # noqa: BLE001
            log(f"Sound effect '{d}': search failed ({str(ex)[:80]})")
            return d, None
        if e:
            with _lock:
                idx = _index()
                idx[_norm(d)] = e
                _save_index(idx)
            if e.get("similar"):
                log(f"Sound effect '{d}': exact sound not found - using a similar one ({e.get('desc', '')})")
            return d, _entry({**e, "file": FOUND / e["file"]})
        if near:
            log(f"Sound effect '{d}': not found online - using the similar '{near.get('desc', near['id'])}' from the library")
            return d, {**_entry(near), "similar": True}
        log(f"Sound effect '{d}': nothing even similar found - skipped"
            + ("" if FREESOUND_API_KEY else " (a free FREESOUND_API_KEY gives many more options)"))
        return d, None

    ctx = contextvars.copy_context()      # each thread bills the same video, counts to the same job and hears Stop
    with ThreadPoolExecutor(3) as ex:
        for d, e in ex.map(lambda item: ctx.copy().run(work, item), todo):
            out[d] = e
    return out


def _entry(i: dict) -> dict:
    lic = i.get("licence", "")
    credit = (f"\"{i.get('title')}\" by {i.get('author')} ({lic}) - {i.get('page')}"
              if lic.upper().startswith("CC BY") else "")
    return {"path": str(i["file"]), "licence": lic, "source": i.get("source", "your library"),
            "title": i.get("title") or Path(str(i["file"])).name, "credit": credit,
            "similar": bool(i.get("similar")), "heard": i.get("desc", "")}


def credits(scenes: List[dict]) -> List[str]:
    """Attribution lines for CC BY effects used in these scenes."""
    seen = []
    for sc in scenes:
        for b in sc.get("beats") or []:
            c = (b.get("resolved") or {}).get("credit")
            if b.get("kind") == "sfx" and c and c not in seen:
                seen.append(c)
    return seen
