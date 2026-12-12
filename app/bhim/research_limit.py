"""When to stop researching. One allowance per request you make in a chat, shared by all its agents:
  - enough sources: this many different sources actually back a fact (pages merely visited or listed don't count)
  - or enough facts that more than one source confirms
  - or the search limit, so a topic that keeps returning nothing cannot keep spending
Once reached, nothing more is searched (the refusal costs nothing) and the agent writes from what it has."""
from typing import Optional

from app.bhim import store
from app.studio import prefs

MAX_SEARCHES = 5
ENOUGH_FACTS = 15


def _turn(d: dict, task_id: str) -> str:
    return next((t.get("turn") or "" for t in d["tasks"] if t["id"] == task_id), "")


def _tally(d: dict, turn: str) -> dict:
    return d.setdefault("research", {}).setdefault(turn, {"searches": 0, "sources": [], "facts": 0, "files": []})


def stop(sid: str, task_id: str) -> Optional[dict]:
    """The answer to give instead of searching, or None when another search is allowed."""
    d = store.load(sid)
    t = _tally(d, _turn(d, task_id))
    limit = int(prefs.value("RESEARCH_MAX_SOURCES"))
    why = (f"{len(t['sources'])} sources back your facts (limit {limit})" if len(t["sources"]) >= limit else
           f"{t['facts']} facts are confirmed by more than one source" if t["facts"] >= ENOUGH_FACTS else
           f"{t['searches']} searches have been made" if t["searches"] >= MAX_SEARCHES else "")
    if not why:
        return None
    return {"ok": True, "enough_evidence": True, "files": t["files"],
            "instruction": f"Research is complete: {why}. Do NOT search again. Write the requested content now from "
                           "the saved research files, and mark anything they do not support as unverified."}


def searched(sid: str, task_id: str) -> None:
    """Counted before the search, so a failed one counts too."""
    def fn(d):
        _tally(d, _turn(d, task_id))["searches"] += 1
    store.update(sid, fn)


def found(sid: str, task_id: str, brief: dict, file: str) -> None:
    used = {i for f in brief.get("facts", []) for i in f.get("source_ids", [])}
    urls = [s.get("url") or s.get("title") for s in brief.get("sources", []) if s.get("id") in used]
    sure = sum(f.get("status") == "verified_multiple_sources" for f in brief.get("facts", []))

    def fn(d):
        t = _tally(d, _turn(d, task_id))
        t["sources"] = sorted(set(t["sources"]) | {u for u in urls if u})
        t["facts"] += sure
        t["files"].append(file)
    store.update(sid, fn)
