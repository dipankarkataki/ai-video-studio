"""Settings the creator changes in the app (Settings page), saved in workspace/settings.json.

Only things that are safe to change while the studio runs live here. Keys and models stay in .env.
"""
import json
import threading
from typing import Any, Dict

from app.core import config

FILE = config.ROOT / "workspace" / "settings.json"
_lock = threading.Lock()
DEFAULTS: Dict[str, Any] = {
    "monthly_budget_usd": None,     # None = use MONTHLY_BUDGET_USD from .env; 0 = no budget
    "music_file": None,             # background music for every video: a file in assets/music, "none", or None = first file
}


def load() -> Dict[str, Any]:
    try:
        return {**DEFAULTS, **json.loads(FILE.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(changes: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        cur = load()
        cur.update({k: v for k, v in changes.items() if k in DEFAULTS})
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        tmp.replace(FILE)
        return cur


def budget() -> float:
    v = load().get("monthly_budget_usd")
    return float(v) if v is not None else float(config.MONTHLY_BUDGET_USD or 0)
