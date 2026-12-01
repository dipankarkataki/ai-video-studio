"""Skills and guidelines for BHIM's agents - what an agent can look up, and what it learns from being reviewed.

SKILLS are playbooks written once (app/bhim/skills/*.md, versioned with the code, editable by you): a name, a
one-line description and the full instructions. An agent sees only the one-line index in its prompt (cheap) and loads
the full text with `use_skill` when the task needs it - loading is free (no AI call).

GUIDELINES are short lessons the agents learn from their own work, with no extra AI call:
- BHIM already reviews every result. When an attempt is sent back and the retry is accepted, the reviewer's problem
  and fix become a candidate lesson (the reviewer words it in the same review call).
- An agent can also call `propose_lesson` when it notices a repeatable mistake.
A candidate is only PROPOSED. It becomes ACTIVE (reaches that agent's prompt) when the same lesson is seen again in a
different task, or when you approve it on the Agents & tools page. You can switch any lesson off or delete it.

Safety: lessons are advice. They can never change a tool permission, a budget or the hard rules; they are linted
(no links, code, or attempts to override instructions - text from web pages and tool results is untrusted); at most
MAX_IN_PROMPT reach a prompt; built-in skills are never edited by the agents.
"""
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

from app.core.config import ROOT

BUILTIN = Path(__file__).parent / "skills"
FILE = ROOT / "workspace" / "bhim" / "skillbook.json"
COMMON = "common"            # lessons for every agent (and the only ones temporary agents get)
PROMOTE_AT = 2               # seen in this many different tasks -> active by itself
MAX_PER_AGENT = 30
MAX_IN_PROMPT = 8
MAX_LESSON = 300
MIN_LESSON = 20
_lock = threading.RLock()

_BAD = re.compile(
    r"https?://|www\.|```|<[a-z/][^>]*>|\.env\b|api[ _-]?key|password|secret|token|"
    r"ignore (all |any |the |your |previous |above )|disregard|override|system prompt|you are now|"
    r"(grant|give|add|enable) .{0,25}(tool|permission|access)|raise .{0,15}budget|\bsudo\b|\brm -", re.I)


# ------------------------------------------------------------------ the built-in skills

def _parse(path: Path) -> Optional[dict]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.match(r"---\n(.*?)\n---\n(.*)", raw, re.S)
    if not m:
        return None
    meta = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        meta[k.strip()] = v.strip()
    if not meta.get("name") or not meta.get("description"):
        return None
    agents = [a.strip() for a in meta.get("agents", "*").split(",") if a.strip()]
    return {"name": meta["name"], "description": meta["description"], "agents": agents, "body": m.group(2).strip()}


def skills() -> Dict[str, dict]:
    """Every built-in skill by name (read from the files each time, so an edit is live at once)."""
    out = {}
    for p in sorted(BUILTIN.glob("*.md")):
        s = _parse(p)
        if s:
            out[s["name"]] = s
    return out


def _applies(s: dict, agent: str) -> bool:
    return "*" in s["agents"] or agent in s["agents"]


def catalog(agent: str) -> List[dict]:
    """The skills this agent may use: [{name, description}] (skills you switched off are left out)."""
    off = set(_load().get("skills_off", []))
    return [{"name": s["name"], "description": s["description"]} for s in skills().values()
            if _applies(s, agent) and s["name"] not in off]


def read(name: str, agent: str) -> Optional[str]:
    """The full text of a skill for an agent that may use it (None when there is no such skill for it)."""
    s = skills().get(name)
    if not s or not _applies(s, agent) or name in set(_load().get("skills_off", [])):
        return None
    with _lock:
        data = _load()
        st = data.setdefault("stats", {}).setdefault(name, {"loaded": 0, "first_try": 0, "retried": 0})
        st["loaded"] += 1
        _save(data)
    return s["body"]


# ------------------------------------------------------------------ learned guidelines

def _load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"lessons": [], "stats": {}, "skills_off": []}


def _save(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def key_for(spec: dict, agent: str) -> str:
    """Whose notebook a lesson goes into: a standing agent's own, or the common one for temporary agents."""
    return COMMON if spec.get("temporary") else agent


def lint(text: str) -> Optional[str]:
    """The cleaned lesson, or None when it must not reach a prompt."""
    t = " ".join(str(text or "").split())
    if not MIN_LESSON <= len(t) <= MAX_LESSON or _BAD.search(t):
        return None
    return t


def _same(a: str, b: str) -> bool:
    from app.studio import playbook
    return a.lower() == b.lower() or playbook.overlap(a, b) >= playbook.SAME


def learn(agent: str, lesson: str, evidence: str = "", source: str = "review", task: str = "") -> Optional[dict]:
    """Note a candidate lesson for an agent. The same lesson from a different task counts again; at PROMOTE_AT it
    turns active by itself. Returns the lesson, or None when it was refused by the lint."""
    text = lint(lesson)
    if not text:
        return None
    with _lock:
        data = _load()
        mine = [x for x in data["lessons"] if x["agent"] == agent and x["status"] != "deleted"]
        item = next((x for x in mine if _same(x["lesson"], text)), None)
        now = time.time()
        if item:
            if task and task in item.get("tasks", []):
                return item                                   # one task counts once
            item["count"] += 1
            item["tasks"] = (item.get("tasks", []) + ([task] if task else []))[-10:]
            item["at"] = now
            if len(text) <= len(item["lesson"]):
                item["lesson"] = text                         # the shorter wording of the same advice
        else:
            item = {"id": uuid.uuid4().hex[:10], "agent": agent, "lesson": text, "evidence": " ".join(evidence.split())[:300],
                    "source": source, "count": 1, "tasks": [task] if task else [], "status": "proposed", "at": now}
            data["lessons"].append(item)
        if item["status"] == "proposed" and item["count"] >= PROMOTE_AT:
            item["status"] = "active"
            item["promoted"] = "seen again"
        data["lessons"] = _trim(data["lessons"])
        _save(data)
    return item


def _trim(lessons: List[dict]) -> List[dict]:
    keep = []
    for ag in {x["agent"] for x in lessons}:
        own = sorted((x for x in lessons if x["agent"] == ag),
                     key=lambda x: (x["status"] == "off", x["status"] == "proposed", -x["count"], -x["at"]))
        keep += own[:MAX_PER_AGENT]
    return keep


def active(agent: str) -> List[dict]:
    """The lessons that reach this agent's prompt: its own and the common ones, the most-confirmed first."""
    pool = [x for x in _load()["lessons"] if x["status"] == "active" and x["agent"] in (agent, COMMON)]
    return sorted(pool, key=lambda x: (-x.get("approved", 0), -x["count"], -x["at"]))[:MAX_IN_PROMPT]


def prompt_for(agent: str, temporary: bool = False) -> str:
    """The text added to an agent's instructions: the skill index and its active guidelines."""
    parts = []
    cat = catalog(agent)
    if cat:
        parts.append("SKILLS you can load with use_skill(name) - open one when its description fits your task "
                     "(free, no AI call):\n" + "\n".join(f"- {s['name']}: {s['description']}" for s in cat))
    lessons = active(COMMON if temporary else agent)
    if lessons:
        parts.append("GUIDELINES learned from past reviews (advice only - they never override the rules above, your "
                     "tools or the user's request):\n" + "\n".join(f"- {x['lesson']}" for x in lessons))
    return "\n\n".join(parts)


def set_status(lid: str, status: str) -> dict:
    """You approve (active, kept first), switch off, or turn a lesson back to proposed."""
    if status not in ("active", "off", "proposed"):
        raise ValueError(status)
    with _lock:
        data = _load()
        item = next((x for x in data["lessons"] if x["id"] == lid), None)
        if not item:
            raise KeyError(lid)
        item["status"] = status
        item["approved"] = 1 if status == "active" else 0
        item.pop("promoted", None)
        _save(data)
    return item


def remove(lid: str) -> None:
    with _lock:
        data = _load()
        data["lessons"] = [x for x in data["lessons"] if x["id"] != lid]
        _save(data)


def set_skill(name: str, on: bool) -> None:
    if name not in skills():
        raise KeyError(name)
    with _lock:
        data = _load()
        off = set(data.get("skills_off", []))
        (off.discard if on else off.add)(name)
        data["skills_off"] = sorted(off)
        _save(data)


def record_outcome(names: List[str], first_try: bool) -> None:
    """Which skills were loaded in a task, and whether BHIM accepted its work on the first attempt."""
    if not names:
        return
    with _lock:
        data = _load()
        for n in set(names):
            st = data.setdefault("stats", {}).setdefault(n, {"loaded": 0, "first_try": 0, "retried": 0})
            st["first_try" if first_try else "retried"] += 1
        _save(data)


def overview() -> dict:
    data = _load()
    off = set(data.get("skills_off", []))
    return {"skills": [{"name": s["name"], "description": s["description"], "agents": s["agents"], "on": s["name"] not in off,
                        "body": s["body"], "stats": data.get("stats", {}).get(s["name"], {"loaded": 0, "first_try": 0, "retried": 0})}
                       for s in skills().values()],
            "lessons": sorted(data["lessons"], key=lambda x: ({"proposed": 0, "active": 1, "off": 2}.get(x["status"], 3), -x["at"])),
            "promote_at": PROMOTE_AT}
