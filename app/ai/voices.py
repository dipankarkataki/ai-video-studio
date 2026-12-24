"""Voice library: Google's native Hindi (hi-IN) voices + the classic Gemini voices, each rated per genre.

The list comes from the Gemini Voices API (gender, age, dialect, persona, description) and is cached in
workspace/voices.json. Gemini reads the descriptions once and rates how well each voice fits each genre;
that rating is cached too (re-done only when the library changes).
"""
import json
import re
import threading
import time
from typing import Dict, List, Optional

from app.core import costs, language
from app.studio import genres, guidelines
from app.core.config import GEMINI_VOICES, ROOT
from app.core.errors import BudgetStop

CACHE = ROOT / "workspace" / "voices.json"
MAX_AGE = 7 * 24 * 3600
_lock = threading.Lock()
_data: Optional[dict] = None


def _role(persona: str) -> str:
    m = re.search(r"\(([^)]+)\)", persona or "")
    return (m.group(1) if m else (persona or "").split("/")[-1]).strip()


def _parse(v: dict) -> dict:
    desc = v.get("description") or ""
    age = re.search(r"(\d{2})-year-old", desc)
    dialect = re.search(r"Speaks ([A-Za-z]+)", desc)
    num = re.search(r"-(\d+)$", v["id"])
    hindi = v["language_code"].lower().startswith("hi")
    role = _role(v.get("persona", ""))
    name = f"{role} {num.group(1)}" if hindi and num else v.get("display_name") or v["id"]
    return {"id": v["id"] if hindi else v.get("display_name") or v["id"],  # classic voices keep their old names
            "name": name, "gender": v.get("gender") or "neutral", "pitch": v.get("pitch") or "",
            "age": int(age.group(1)) if age else None, "dialect": dialect.group(1) if dialect else "",
            "lang": v["language_code"], "hindi": hindi, "persona": v.get("persona", ""),
            "description": desc, "context": v.get("context", "")}


def _fetch() -> List[dict]:
    from app.ai.gemini import client
    out, tok = [], None
    for _ in range(300):
        r = client().voices.list(**({"page_token": tok} if tok else {}))
        for v in r.voices or []:
            d = v.model_dump(exclude={"key", "sample_audio"})
            if d["language_code"].lower().startswith("hi") or d.get("display_name") in GEMINI_VOICES:
                out.append(_parse(d))
        tok = r.next_page_token
        if not tok:
            break
    return out


VOICE_RATING_SYSTEM = (
    "You are a casting director for Hindi YouTube narration. Rate how well each voice fits "
                    "narrating each genre (0-10), judging only from its description, pitch, age and persona. "
                    "Horror/mystery: low, deep, textured, unhurried. Comedy: young, upbeat, playful, energetic. "
                    "Kids: bright, gentle, youthful, cheerful. Devotional: warm, calm, reverent, mature. "
                    "History/educational: clear, authoritative, steady. Motivational: confident, powerful.")



def _rate(vs: List[dict]) -> Dict[str, dict]:
    """One Gemini call: genre fit (0-10) + a short trait for every voice."""
    from app.ai import llm
    gl = {k: f"{g['label']} - {g['script'][:120]}" for k, g in genres.GENRES.items()}
    items = [{"id": v["id"], "gender": v["gender"], "pitch": v["pitch"], "age": v["age"],
              "persona": v["persona"][:80], "description": v["description"][:220]} for v in vs]
    schema = {"type": "object", "properties": {"voices": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "trait": {"type": "string", "description": "3-5 English words describing the sound"},
        "fit": {"type": "object", "properties": {k: {"type": "integer"} for k in genres.GENRES},
                "description": "0-10 fit for narrating each genre"}}, "required": ["id", "trait", "fit"]}}},
        "required": ["voices"]}
    res = llm._json(guidelines.get("voice.rater"),
                    f"Genres: {json.dumps(gl, ensure_ascii=False)}\n\nVoices: {json.dumps(items, ensure_ascii=False)}",
                    schema, effort="low", max_tokens=60000)
    return {r["id"]: {"trait": r.get("trait", ""), "fit": r.get("fit", {})} for r in res.get("voices", [])}


def _keyword_fit(v: dict) -> Dict[str, int]:
    """Fallback if the AI rating fails: simple rules from the description."""
    t = (v["description"] + " " + v["persona"] + " " + v["pitch"]).lower()
    low, high, young = "low" in v["pitch"], "high" in v["pitch"], (v["age"] or 40) < 30
    has = lambda *w: any(x in t for x in w)  # noqa: E731
    return {"devotional": 5 + 3 * has("warm", "comfort", "calm", "velvety", "unhurried") + 2 * ((v["age"] or 0) > 40),
            "educational": 5 + 3 * has("tutor", "professor", "clear", "instruct", "training"),
            "history": 5 + 3 * has("narrator", "documentary", "authoritative", "confident") + 2 * low,
            "horror": 3 + 4 * low + 3 * has("deep", "gravel", "textured", "resonant", "velvety", "breathy"),
            "mystery": 4 + 3 * low + 3 * has("confident", "textured", "dry", "authoritative"),
            "fantasy": 5 + 3 * has("storyteller", "narrator", "bright", "breezy", "velvety"),
            "scifi": 5 + 3 * has("tech", "clear", "confident"),
            "comedy": 3 + 3 * young + 3 * has("upbeat", "energetic", "playful", "humor", "influencer", "cheerful"),
            "kids": 3 + 3 * high + 3 * has("bright", "youthful", "cheerful", "gentle", "breezy", "friendly"),
            "motivational": 4 + 3 * has("coach", "motivat", "confident", "energetic", "powerful", "firm")}


def _load_cache() -> Optional[dict]:
    try:
        return json.loads(CACHE.read_text())
    except Exception:  # noqa: BLE001
        return None


def refresh(force: bool = False) -> dict:
    global _data
    with _lock:
        cur = _load_cache()
        if cur and not force and time.time() - cur.get("at", 0) < MAX_AGE:
            _data = cur
            return cur
        vs = _fetch()
        old = {v["id"]: v for v in (cur or {}).get("voices", [])}
        need = [v for v in vs if v["id"] not in old or "fit" not in old[v["id"]] or old[v["id"]].get("estimated")]
        rated = {}
        if need:
            try:
                rated = _rate(need)
            except (Exception, BudgetStop):  # noqa: BLE001 - by itself the rating waits for you; rules stand in
                rated = {}
        for v in vs:
            prev = old.get(v["id"], {})
            r = rated.get(v["id"]) or {}
            v["trait"] = r.get("trait") or prev.get("trait") or ""
            v["fit"] = r.get("fit") or prev.get("fit") or _keyword_fit(v)
            v["estimated"] = not r.get("fit") and (not prev.get("fit") or bool(prev.get("estimated")))
        _data = {"at": time.time(), "voices": vs}
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(_data, ensure_ascii=False, indent=1))
        return _data


def data() -> dict:
    """Library (cached). Falls back to the classic voices if it can't be fetched yet."""
    global _data
    if _data is None:
        _data = _load_cache()
    if _data is None:
        try:
            refresh()
        except Exception:  # noqa: BLE001 - offline / no key yet
            return {"at": 0, "voices": [{"id": v, "name": v, "gender": "neutral", "hindi": False, "fit": {},
                                         "trait": "", "age": None, "dialect": "", "lang": "en-US"} for v in GEMINI_VOICES]}
    return _data


def refresh_in_background() -> None:
    cur = _load_cache()
    if not cur or time.time() - cur.get("at", 0) > MAX_AGE:
        threading.Thread(target=lambda: _safe_refresh(), daemon=True).start()


def _safe_refresh():
    costs.own_accord.set(True)
    try:
        refresh()
    except Exception:  # noqa: BLE001
        pass


def ids() -> set:
    return {v["id"] for v in data()["voices"]} | set(GEMINI_VOICES)


def is_valid(voice: str) -> bool:
    return bool(voice) and (voice in ids() or voice.lower() in {x.lower() for x in GEMINI_VOICES})


def best_for(genre: str, gender: Optional[str] = None, hindi_first: bool = True) -> Optional[str]:
    genre = str(genre or "").split("+")[0]   # a mixed genre → its main genre
    english = language.is_english()          # EN: an English video is never voiced by a native Hindi voice
    vs = [v for v in data()["voices"] if (not gender or v["gender"] == gender) and not (english and v["hindi"])]
    vs.sort(key=lambda v: (-(v["hindi"] if hindi_first and not english else 0), -int((v.get("fit") or {}).get(genre, 0))))
    return vs[0]["id"] if vs else None


def label(v: dict) -> str:
    g = {"male": "♂", "female": "♀"}.get(v["gender"], "⚪")
    who = f"{g} {v['age']}" if v.get("age") else g
    where = v.get("dialect") or ("classic" if not v["hindi"] else "")
    trait = (v.get("trait") or "").strip().rstrip(".")
    return f"{who}{' · ' + where if where else ''} — {trait or v['name']}" + (f"  ({v['name']})" if trait else "")


def public() -> List[dict]:
    return [{"id": v["id"], "label": label(v), "gender": v["gender"], "hindi": v["hindi"], "fit": v.get("fit", {})}
            for v in data()["voices"]]
