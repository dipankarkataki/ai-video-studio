"""The studio learns, from its own results, how far the AI misses what it was asked - and corrects the request by itself.

Free and automatic: it only compares numbers the studio already has (no AI call). Today it calibrates SCRIPT LENGTH: each
fresh first draft records how many words were asked for and how many came back. When the AI keeps writing too long (or too
short), the next request asks for the corrected amount, so the first draft lands near the target and one paid rewrite is saved.

Safe by design: it needs at least MIN_SAMPLES drafts, only acts when the miss is clearly systematic (the median is outside
±TOLERANCE), never asks for less than 55 % or more than 125 % of the target, uses recent drafts only, and can be switched off
(Settings: "The studio corrects the script length by itself"). The numbers are kept in workspace/calibration.json.
"""
import json
import statistics
import threading
import time
from typing import List, Optional

from app.core import config

FILE = config.ROOT / "workspace" / "calibration.json"
MIN_SAMPLES = 3
RECENT = 6
KEEP = 60
TOLERANCE = 0.12
ASK_MIN, ASK_MAX = 0.55, 1.25          # what is asked for, as a share of the target: never below 55%, never above 125%
_lock = threading.Lock()


def _read() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record_length(genre: str, target_words: int, got_words: int) -> None:
    """One fresh first draft: how many words were asked for and how many came back."""
    if target_words <= 0 or got_words <= 0:
        return
    with _lock:
        data = _read()
        rows = data.get("length", [])
        row = {"genre": genre or "", "target": int(target_words), "got": int(got_words), "at": round(time.time())}
        if _lang() != "hi":
            row["lang"] = _lang()            # EN: English drafts are measured on their own (a Hindi row has no "lang")
        rows.append(row)
        data["length"] = rows[-KEEP:]
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(FILE)


def _lang() -> str:
    from app.core import language
    return language.current()


def _ratios(genre: str) -> List[float]:
    rows = [r for r in _read().get("length", []) if r.get("lang", "hi") == _lang()]     # this language's drafts only
    same = [r for r in rows if r["genre"] == (genre or "")][-RECENT:]
    use = same if len(same) >= MIN_SAMPLES else rows[-RECENT:]        # this genre's own history first, else the studio's
    return [r["got"] / r["target"] for r in use if r["target"] > 0]


def length_ratio(genre: str = "") -> float:
    """How much longer (>1) or shorter (<1) the AI's drafts come back than asked. 1.0 = no systematic miss (or too little data)."""
    from app.studio import prefs
    if not prefs.value("AUTO_CALIBRATE"):
        return 1.0
    ratios = _ratios(genre)
    if len(ratios) < MIN_SAMPLES:
        return 1.0
    m = statistics.median(ratios)
    return round(m, 2) if abs(m - 1) > TOLERANCE else 1.0


def _ask(ratio: float) -> float:
    return min(max(1 / ratio, ASK_MIN), ASK_MAX)


def words_to_ask(target_words: int, genre: str = "") -> int:
    """The word count to put in the request so the draft comes back near `target_words`."""
    r = length_ratio(genre)
    return int(target_words * _ask(r)) if r != 1.0 else int(target_words)


def status(genre: str = "") -> Optional[dict]:
    """For the Doctor: what the studio is correcting right now, or None."""
    r = length_ratio(genre)
    if r == 1.0:
        return None
    n = len(_ratios(genre))
    return {"ratio": r, "samples": n, "asks": round(_ask(r), 2)}
