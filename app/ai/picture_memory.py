"""Picture memory: never pay twice for the same picture.

Every drawn picture is remembered under a fingerprint of exactly what was asked: the picture model, the aspect,
the full prompt and the bytes of every reference image (character sheets, the style picture). The same request
again - a re-run step, a resumed job, "draw now" after an economy batch - reuses the remembered picture for free.
Anything that really changed (a word of the prompt, a redrawn character sheet, another model) is a new fingerprint
and is drawn normally. A creator's "redraw" asks for a new take on purpose and skips the memory (fresh=True).

The inspector's verdict is remembered the same way (picture bytes + what it was checked against), so a reused
picture isn't paid for a second inspection either.

Kept in workspace/picture-memory (outside the projects, so deleting a project never breaks another project's
reuse). Pictures are never removed or written over; only inspector verdicts unused for MEMORY_DAYS are cleared.
Each reuse is counted with the price it saved.
"""
import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import List, Optional, Tuple

from app.core import config

DIR = config.ROOT / "workspace" / "picture-memory"
MEMORY_DAYS = 60
_lock = threading.Lock()
_last_prune = 0.0


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str:
    try:
        return _sha(Path(path).read_bytes())
    except OSError:
        return "missing"


def key(model: str, prompt: str, aspect: str, refs: Optional[List[Tuple[str, Path]]] = None, size: str = "") -> str:
    """The fingerprint of one picture request. refs: (label, path) pairs or plain paths. A different detail level
    is a different picture (the standard size leaves the fingerprint as it always was)."""
    parts = [model, aspect, prompt] + ([f"size={size}"] if size else [])
    for r in refs or []:
        lab, p = r if isinstance(r, tuple) else ("reference", r)
        parts.append(f"{lab}={_file_sha(p) if p and Path(p).exists() else 'missing'}")
    return _sha("\n\x00".join(parts).encode("utf-8"))


def _png(k: str) -> Path:
    return DIR / k[:2] / f"{k}.png"


def recall(k: str, out: Path) -> bool:
    """Copy the remembered picture to `out`. True if there was one."""
    src = _png(k)
    if not src.exists():
        return False
    from app.studio import assets
    assets.put(src, out)                   # what stood there is preserved
    try:
        os.utime(src)                      # recently used → kept longer
    except OSError:
        pass
    return True


def remember(k: str, picture: Path) -> None:
    dst = _png(k)
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() and _file_sha(dst) != _file_sha(picture):
            from app.studio import assets
            assets.keep_beside(dst)        # a paid picture is never written over
        tmp = dst.with_suffix(".tmp")
        shutil.copyfile(picture, tmp)
        tmp.replace(dst)
    except OSError:
        return                             # memory is a bonus - never fail a picture over it
    _maybe_prune()


def count_saving(usd: float, what: str = "picture") -> None:
    """Record one reuse and the price it saved (shown by the Studio Doctor)."""
    from app.core import costs
    e = {"at": round(time.time(), 2), "project": costs.project.get() or "other", "step": costs.step.get() or "",
         "what": what, "saved_usd": round(usd, 6)}
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        with (DIR / "savings.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(e) + "\n")


def savings(since: float = 0.0) -> dict:
    n, usd = 0, 0.0
    by_what: dict = {}
    try:
        lines = (DIR / "savings.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("at", 0) < since:
            continue
        n += 1
        usd += e.get("saved_usd", 0)
        by_what[e.get("what", "picture")] = by_what.get(e.get("what", "picture"), 0) + 1
    return {"reuses": n, "saved_usd": round(usd, 4), "by_what": by_what}


def savings_for(projects) -> dict:
    """What the picture memory saved on these projects: {reuses, saved_usd}."""
    want = set(projects)
    n, usd = 0, 0.0
    try:
        lines = (DIR / "savings.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("project") in want:
            n += 1
            usd += e.get("saved_usd", 0)
    return {"reuses": n, "saved_usd": round(usd, 4)}


def one_picture_price() -> float:
    """What one normal picture costs (≈1,300 output tokens), for the savings count."""
    p_in, p_out = config.PRICES.get("image", (0.5, 60.0))
    return 1500 / 1e6 * p_in + 1300 / 1e6 * p_out


# ---------------------------------------------------------------- the inspector's verdicts

def inspection_key(picture: Path, *checked_against) -> str:
    return _sha((_file_sha(picture) + "\n\x00" + json.dumps(checked_against, ensure_ascii=False, default=str)).encode("utf-8"))


def recall_inspection(k: str) -> Optional[dict]:
    try:
        return json.loads((DIR / "inspections" / f"{k}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def remember_inspection(k: str, verdict: dict) -> None:
    if verdict.get("skipped"):
        return                             # a check that didn't run is not a verdict
    try:
        p = DIR / "inspections" / f"{k}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(verdict, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- housekeeping

def _maybe_prune() -> None:
    global _last_prune
    if time.time() - _last_prune < 86400:
        return
    _last_prune = time.time()
    threading.Thread(target=prune, daemon=True, name="picture-memory-prune").start()


def prune(days: int = MEMORY_DAYS) -> int:
    """Remove inspection verdicts unused for `days`. Returns how many. Pictures are paid files and are never removed."""
    cut = time.time() - days * 86400
    gone = 0
    if not DIR.exists():
        return 0
    for p in DIR.glob("inspections/*.json"):
        try:
            if p.stat().st_mtime < cut:
                p.unlink()
                gone += 1
        except OSError:
            pass
    return gone


def stats() -> dict:
    n, size = 0, 0
    if DIR.exists():
        for p in DIR.glob("*/*.png"):
            try:
                size += p.stat().st_size
                n += 1
            except OSError:
                pass
    return {"pictures": n, "mb": round(size / 1e6, 1)}
