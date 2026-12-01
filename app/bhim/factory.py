"""BHIM's Agent Factory: temporary specialists, created on demand and destroyed when their task is done.

When no standing agent fits a task, BHIM designs one in the planning call it already makes (no extra AI call):
a name, a purpose, a role, the tools it needs, a model tier and a budget. The factory then
  1. validates the design - tools only from the allow-list (never the studio's own controls), the fast model unless
     the task needs the main one, a budget no higher than TEMP_AGENT_MAX_USD, a round limit;
  2. creates the agent: registers it and grants exactly those tools (least privilege);
  3. runs its task (the normal agent loop, with its spending meter and BHIM's validation);
  4. destroys it: removes the agent and its permissions, retires tools it created that nobody else uses, and writes
     an audit record (design, outcome, spend) to workspace/bhim/agent-history.jsonl.
A design that keeps being created and succeeds (PROMOTE_AFTER times) is proposed by the Studio Doctor as a
permanent agent; promoted agents live in workspace/bhim/agents/<id>.json and load at start-up like standing ones.

Boundaries (by design): agents create agents and sandboxed tools, never the studio's own code - an improvement
that needs code becomes a reviewed brief for Claude Code. Temporary agents can't create further agents.
"""
import json
import re
import threading
import time
import uuid
from typing import Dict, List, Optional

from app.bhim import agents, store, tools
from app.core import logs

log = logs.get("factory")
HISTORY = store.WORKSPACE / "agent-history.jsonl"
CUSTOM_DIR = store.WORKSPACE / "agents"
MAX_ROUNDS = 20
PROMOTE_AFTER = 3            # successful creations of the same design before the Doctor proposes keeping it
SIMILAR = 0.6                # purpose word overlap at which two designs count as the same specialist
# tools a temporary agent may never get: they act on the studio itself or on the creator's projects
FORBIDDEN_TOOLS = {"start_video_project", "apply_to_video_project", "install_package", "create_tool",
                   "run_studio_agent"}
_lock = threading.Lock()
_live: Dict[str, dict] = {}  # temporary agents alive right now

SPEC_SCHEMA = {"type": "object", "description": "Only for agent='new': the temporary specialist BHIM creates.",
               "properties": {
                   "name": {"type": "string", "description": "e.g. 'Subtitle Translator'"},
                   "purpose": {"type": "string", "description": "one line: what this specialist does"},
                   "role": {"type": "string", "description": "its full instructions: expertise, method, quality bar"},
                   "tools": {"type": "array", "items": {"type": "string"}, "description": "registered tool names it needs - only those"},
                   "model": {"type": "string", "enum": ["fast", "main"], "description": "fast unless it needs deep reasoning or long writing"},
                   "budget_usd": {"type": "number", "description": "the smallest budget that does the job"},
                   "rounds": {"type": "integer", "description": "tool-use rounds it needs (max 20)"}},
               "required": ["name", "purpose", "role", "tools", "model", "budget_usd", "rounds"]}


def allowed_tools() -> List[str]:
    return sorted(n for n, t in tools.REGISTRY.items() if n not in FORBIDDEN_TOOLS)


def validate(design: dict) -> dict:
    """A safe, complete spec from BHIM's design (raises ValueError when it can't be made safe)."""
    from app.studio import prefs
    name = " ".join(str(design.get("name") or "").split())[:60]
    role = str(design.get("role") or "").strip()
    if not name or len(role) < 40:
        raise ValueError("A temporary agent needs a name and a real role description")
    wanted = [t for t in design.get("tools") or [] if isinstance(t, str)]
    ok = [t for t in wanted if t in tools.REGISTRY and t not in FORBIDDEN_TOOLS]
    for must in ("list_files", "read_file", "inspect_file"):        # every agent can see and check its work
        if must in tools.REGISTRY and must not in ok:
            ok.append(must)
    cap = float(prefs.value("TEMP_AGENT_MAX_USD"))
    return {"name": name, "emoji": "🧩", "purpose": " ".join(str(design.get("purpose") or name).split())[:200],
            "role": role[:6000], "tools": ok, "denied_tools": sorted(set(wanted) - set(ok)),
            "model": "main" if design.get("model") == "main" else "fast",
            "budget_usd": round(max(0.01, min(float(design.get("budget_usd") or cap), cap)), 2),
            "rounds": max(2, min(int(design.get("rounds") or 8), MAX_ROUNDS)), "temporary": True}


def create(design: dict, sid: str, task_id: str) -> str:
    """Create the agent (registered, tools granted). Returns its id."""
    spec = validate(design)
    aid = "tmp_" + uuid.uuid4().hex[:8]
    spec.update(id=aid, created=time.time(), sid=sid, task=task_id)
    with _lock:
        agents.register(aid, spec)
        agents.grant(aid, spec["tools"])         # least privilege: exactly these tools
        _live[aid] = spec
    log.info("agent created: %s (%s) tools=%s budget=$%.2f model=%s", aid, spec["name"], spec["tools"],
             spec["budget_usd"], spec["model"])
    return aid


def destroy(aid: str, result: Optional[dict] = None) -> dict:
    """Remove the agent and its permissions, retire its unused tools, record the outcome."""
    with _lock:
        spec = _live.pop(aid, None) or agents.AGENTS.get(aid)
        agents.unregister(aid)
        for t in tools.REGISTRY.values():
            t.agents.discard(aid)
    if not spec:
        return {}
    retired = [n for n in tools.owned_by(aid) if tools.retire_if_unshared(n, aid)]
    rec = {"id": aid, "at": time.time(), "name": spec["name"], "purpose": spec["purpose"], "role": spec["role"],
           "tools": spec["tools"], "denied_tools": spec.get("denied_tools", []), "model": spec["model"],
           "budget_usd": spec["budget_usd"], "rounds": spec["rounds"], "sid": spec.get("sid"),
           "lived_s": round(time.time() - spec.get("created", time.time()), 1),
           "status": (result or {}).get("status", "unknown"),
           "ok": bool((result or {}).get("validation", {}).get("ok")) and (result or {}).get("status") == "completed",
           "usd": (result or {}).get("usd", 0), "retired_tools": retired}
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with _lock, HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    log.info("agent destroyed: %s (%s) - %s, $%.3f", aid, spec["name"], rec["status"], rec["usd"] or 0)
    return rec


def live() -> List[dict]:
    with _lock:
        return [{k: v for k, v in s.items() if k != "role"} for s in _live.values()]


def history(limit: int = 200) -> List[dict]:
    try:
        lines = HISTORY.read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


# ------------------------------------------------------------------ promotion: a design worth keeping

def _same(a: str, b: str) -> float:
    from app.studio.playbook import overlap
    return overlap(a, b)


def promotion_candidates() -> List[dict]:
    """Designs created PROMOTE_AFTER+ times that succeeded every time but at most once - not yet permanent."""
    groups: List[List[dict]] = []
    for r in history(1000):
        g = next((g for g in groups if _same(g[0]["purpose"], r["purpose"]) >= SIMILAR), None)
        (g.append(r) if g else groups.append([r]))
    have = [a["purpose"] for a in custom()]
    out = []
    for g in groups:
        wins = [r for r in g if r.get("ok")]
        if len(wins) >= PROMOTE_AFTER and len(wins) >= len(g) - 1 and \
                not any(_same(p, g[-1]["purpose"]) >= SIMILAR for p in have):
            best = wins[-1]
            out.append({"key": _key(best["purpose"]), "name": best["name"], "purpose": best["purpose"],
                        "created": len(g), "succeeded": len(wins), "usd_avg": round(sum(r.get("usd") or 0 for r in g) / len(g), 3),
                        "design": {k: best[k] for k in ("name", "purpose", "role", "tools", "model", "budget_usd", "rounds")}})
    return out


def _key(purpose: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", purpose.lower()).strip("_")[:40] or "agent"


def promote(key: str) -> dict:
    """Make a recurring temporary design a permanent agent BHIM can assign directly."""
    cand = next((c for c in promotion_candidates() if c["key"] == key), None)
    if not cand:
        raise KeyError(key)
    spec = validate(cand["design"])
    spec.update(temporary=False, custom=True, id=f"custom_{key}", promoted=time.time(), emoji="🧠")
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    (CUSTOM_DIR / f"{spec['id']}.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    _load_one(spec)
    return spec


def retire(agent_id: str) -> None:
    """Remove a promoted agent (its file is kept as .retired for the record)."""
    f = CUSTOM_DIR / f"{agent_id}.json"
    if not f.exists():
        raise KeyError(agent_id)
    f.replace(f.with_suffix(".retired"))
    agents.unregister(agent_id)
    for t in tools.REGISTRY.values():
        t.agents.discard(agent_id)


def custom() -> List[dict]:
    out = []
    for f in sorted(CUSTOM_DIR.glob("custom_*.json")) if CUSTOM_DIR.exists() else []:
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def _load_one(spec: dict) -> None:
    agents.register(spec["id"], spec)
    agents.grant(spec["id"], spec.get("tools", []))


def load_custom() -> int:
    n = 0
    for spec in custom():
        _load_one(spec)
        n += 1
    return n


def overview() -> dict:
    """For the Runs page and the Doctor: standing, promoted and live agents, recent history, candidates, tools."""
    standing = [{"id": k, "name": v["name"], "model": v.get("model", "main"), "tools": len(v.get("tools", []))}
                for k, v in agents.AGENTS.items() if not v.get("temporary") and not v.get("custom")]
    return {"standing": standing, "custom": [{k: v for k, v in a.items() if k != "role"} for a in custom()],
            "live": live(), "recent": list(reversed(history(30))), "candidates": promotion_candidates(),
            "tools": tools.lifecycle()}

