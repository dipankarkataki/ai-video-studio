"""Tracking: what ran, what failed, why, and what to do about it - plus a searchable copy of every chat.

- Every agent run (studio agents, video steps, BHIM's chat tasks) is recorded with its state, duration and cost.
- Every failure is recorded ONCE per kind of problem (a fingerprint), counting repeats, with the prompt that failed (secrets
  removed), a plain-English reason and what to do. The reasons come from rules - free, no AI call.
- Every chat message is copied to the database so chats can be searched and restored. The JSON files stay the working copy:
  the studio keeps working when the database is off.
- Nothing here can break the work it watches: every call swallows its own errors and returns at once (a background writer
  does the database part). When the database is off, runs and failures wait in a local file and are loaded when it is back.
"""
import hashlib
import json
import queue
import re
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from app.core import config, logs

log = logs.get("tracking")
SPOOL = config.ROOT / "workspace" / "tracking" / "spool.jsonl"
SPOOL_MAX = 8 * 1024 * 1024
PROMPT_HEAD, PROMPT_TAIL = 3500, 500
TERMINAL = ("done", "error", "stopped", "interrupted")

# ------------------------------------------------------------------ why a call failed, and what to do (rules, no AI)

# (category, patterns, why, what to do). The first match wins, so the specific ones come first.
RULES: List[Tuple[str, str, str, str]] = [
    ("auth", r"api[_ ]?key|API_KEY_INVALID|unauthenticated|permission[_ ]denied|\b401\b|\b403\b|PERMISSION",
     "Google did not accept the studio's key or its permission for this model.",
     "Check GEMINI_API_KEY in .env (the key itself is never shown or sent anywhere else) and that this model is enabled for it."),
    ("quota", r"quota|rate[_ ]?limit|\b429\b|resource[_ ]exhausted|too many requests",
     "Gemini's quota or rate limit was reached.",
     "Wait a little and press Resume: the step continues where it stopped. If it keeps happening, spread the work out or raise the quota."),
    ("safety_block", r"declined this request|block_reason|blocked|prohibited|safety|filtered|no image returned|returned no audio|no video",
     "The AI refused or filtered this request (its safety filter), so nothing was produced.",
     "Soften the wording of the part that triggers it (less graphic words), then redraw or record just that shot. The creator's rules about safe content are not changed."),
    ("cut_off", r"cut off|MAX_TOKENS|too long",
     "The answer was longer than the model could write in one go.",
     "Ask for a shorter video, split it into parts, or rewrite only the scenes that need it."),
    ("bad_json", r"JSONDecodeError|Expecting (value|property|',')|Unterminated string|invalid json|schema|could not be joined|does not match the sections",
     "The model's answer was not in the expected shape (or a rewrite could not be joined to the story safely).",
     "Try again - this is usually a one-off. If it repeats for the same request, make the request shorter or simpler."),
    ("empty_answer", r"no answer|no candidates|returned no|empty response",
     "The model returned nothing.", "Try again. If it repeats, rephrase the request."),
    ("model_missing", r"not found|unsupported|does not exist|\b404\b|is not supported",
     "The model or feature asked for is not available to this key.",
     "Check the model names in Settings or .env (GEMINI_TEXT_MODEL, GEMINI_IMAGE_MODEL, GEMINI_TTS_MODEL) against the live list."),
    ("network", r"timed? ?out|timeout|connection|ssl|dns|unreachable|\b50[0234]\b|overloaded|unavailable|deadline|temporar",
     "Google's service or the network was briefly unavailable.", "Try again in a minute. Nothing is lost: finished work is kept."),
    ("ffmpeg", r"ffmpeg|ffprobe|conversion failed|filtergraph|no such filter|invalid argument",
     "The video tool (FFmpeg) failed on this step.",
     "Open Studio Doctor: it checks FFmpeg. The error holds the exact command; if a filter is missing, reinstall FFmpeg (brew upgrade ffmpeg)."),
    ("disk", r"no space left|ENOSPC|disk full",
     "The disk is full.", "Empty the trash or delete old videos, then press Resume."),
    ("missing_file", r"no such file|FileNotFoundError|not a file|missing file",
     "A file this step needs is not there (deleted, moved or never made).",
     "Run the earlier step again (voice, pictures) so the file exists, then resume."),
    ("budget", r"budget",
     "The agent hit the spending limit set for it.", "Raise its budget, or ask for something smaller."),
    ("not_accepted", r"not accepted|validation|review:",
     "BHIM's review did not accept the result.", "Read the review notes on the task and send a clearer request, or accept it as it is."),
]
UNKNOWN = ("other", "Something unexpected went wrong.", "See the error text below; the full details are in logs/app.log. If it repeats, tell BHIM the error id.")


def classify(error: str, finish_reason: str = "") -> Tuple[str, str, str]:
    """(category, why, what to do) for an error message (and the model's finish reason, when it gave one)."""
    text = f"{error} {finish_reason}"
    for cat, pat, why, fix in RULES:
        if re.search(pat, text, re.I):
            return cat, why, fix
    return UNKNOWN[0], UNKNOWN[1], UNKNOWN[2]


SECRETS = [re.compile(p) for p in (r"AIza[0-9A-Za-z_\-]{20,}", r"sk-[A-Za-z0-9_\-]{20,}", r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}",
                                    r"(?i)(api[_-]?key|token|passphrase|password|secret)\s*[=:]\s*\S{6,}")]


def redact(text: str) -> str:
    """Take anything that looks like a key or password out of text before it is stored."""
    out = text or ""
    for rx in SECRETS:
        out = rx.sub(lambda m: (m.group(1) + "=[removed]") if m.lastindex else "[removed]", out)
    return out


def fingerprint(category: str, agent: str, error: str) -> str:
    """The same problem, whatever the ids, numbers or file names in the message."""
    norm = re.sub(r"[0-9a-f]{6,}|\d+|/\S+", "#", (error or "").lower())[:160]
    return hashlib.sha1(f"{category}|{agent}|{norm}".encode(), usedforsecurity=False).hexdigest()[:20]


# ------------------------------------------------------------------ the background writer

_q: "queue.Queue[dict]" = queue.Queue(maxsize=5000)
_worker: Optional[threading.Thread] = None
_guard = threading.Lock()
_recent: Dict[str, Tuple[float, str]] = {}      # error text -> (when, fingerprint): the outer failure adopts the inner one
_synced: Dict[str, int] = {}          # chat session -> messages already copied
_sink: Optional[Callable[[dict], None]] = None      # tests read the events here instead of using a database


def _db_on() -> bool:
    try:
        from app import db
        return db.enabled()
    except Exception:  # noqa: BLE001
        return False


def _spool(ev: dict) -> None:
    try:
        SPOOL.parent.mkdir(parents=True, exist_ok=True)
        if SPOOL.exists() and SPOOL.stat().st_size > SPOOL_MAX:
            return                                       # a full spool drops new events rather than fill the disk
        with SPOOL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _emit(ev: dict) -> None:
    """Hand an event to the writer. Never blocks, never raises."""
    try:
        if _sink:
            _sink(ev)
            return
        if ev["t"] != "chat" and not _db_on():
            _spool(ev)                                   # kept until the database is back
            return
        if not _db_on():
            return                                       # chats are re-copied from the files when the database is back
        _start_worker()
        _q.put_nowait(ev)
    except Exception as e:  # noqa: BLE001
        log.debug("event dropped: %s", str(e)[:100])


def _start_worker() -> None:
    global _worker
    with _guard:
        if _worker and _worker.is_alive():
            return
        _worker = threading.Thread(target=_loop, daemon=True, name="tracking-writer")
        _worker.start()


def _loop() -> None:
    while True:
        ev = _q.get()
        try:
            apply(ev)
        except Exception as e:  # noqa: BLE001
            log.warning("tracking write failed (%s) - kept for later", str(e)[:150])
            if ev.get("t") != "chat":
                _spool(ev)


def apply(ev: dict) -> None:
    """Write one event to the database."""
    from app import db
    t = ev["t"]
    with db.conn() as c:
        if t == "failure":
            c.execute(
                """INSERT INTO failures(fingerprint, category, source, agent, step, project_slug, session_id, model, error, finish_reason,
                       why, fix, fix_action, prompt_hash, prompt_excerpt, prompt_chars, first_seen, last_seen)
                   VALUES (%(fp)s,%(category)s,%(source)s,%(agent)s,%(step)s,%(project)s,%(session)s,%(model)s,%(error)s,%(finish)s,
                       %(why)s,%(fix)s,%(fix_action)s,%(prompt_hash)s,%(prompt_excerpt)s,%(prompt_chars)s,to_timestamp(%(at)s),to_timestamp(%(at)s))
                   ON CONFLICT (fingerprint) DO UPDATE SET occurrences = failures.occurrences + 1, last_seen = to_timestamp(%(at)s),
                       error = EXCLUDED.error, project_slug = COALESCE(EXCLUDED.project_slug, failures.project_slug),
                       prompt_excerpt = COALESCE(EXCLUDED.prompt_excerpt, failures.prompt_excerpt),
                       prompt_hash = COALESCE(EXCLUDED.prompt_hash, failures.prompt_hash),
                       fix_action = COALESCE(EXCLUDED.fix_action, failures.fix_action),
                       status = CASE WHEN failures.status = 'resolved' THEN 'open' ELSE failures.status END,
                       resolved_at = CASE WHEN failures.status = 'resolved' THEN NULL ELSE failures.resolved_at END""",
                {**ev, "fix_action": json.dumps(ev["fix_action"]) if ev.get("fix_action") else None})
        elif t == "run":
            c.execute(
                """INSERT INTO agent_runs(id, source, kind, name, scope, project_slug, session_id, state, message, error, created, started,
                       finished, usd, failure_id)
                   VALUES (%(id)s,%(source)s,%(kind)s,%(name)s,%(scope)s,%(project)s,%(session)s,%(state)s,%(message)s,%(error)s,
                       to_timestamp(%(at)s), CASE WHEN %(state)s = 'running' THEN to_timestamp(%(at)s) END,
                       CASE WHEN %(state)s IN ('done','error','stopped','interrupted') THEN to_timestamp(%(at)s) END, %(usd)s,
                       (SELECT id FROM failures WHERE fingerprint = %(fp)s))
                   ON CONFLICT (id) DO UPDATE SET state = EXCLUDED.state, message = COALESCE(EXCLUDED.message, agent_runs.message),
                       error = COALESCE(EXCLUDED.error, agent_runs.error), started = COALESCE(agent_runs.started, EXCLUDED.started),
                       finished = COALESCE(EXCLUDED.finished, agent_runs.finished), usd = COALESCE(EXCLUDED.usd, agent_runs.usd),
                       failure_id = COALESCE(EXCLUDED.failure_id, agent_runs.failure_id),
                       name = COALESCE(EXCLUDED.name, agent_runs.name),
                       duration_ms = CASE WHEN EXCLUDED.finished IS NOT NULL THEN
                           (EXTRACT(EPOCH FROM (EXCLUDED.finished - COALESCE(agent_runs.started, agent_runs.created))) * 1000)::bigint
                           ELSE agent_runs.duration_ms END""", ev)
        elif t == "chat":
            c.execute(
                """INSERT INTO chat_sessions(id, title, created, updated, state, message_count, memory)
                   VALUES (%(id)s,%(title)s,to_timestamp(%(created)s),to_timestamp(%(updated)s),%(state)s,%(count)s,%(memory)s)
                   ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, updated = EXCLUDED.updated, state = EXCLUDED.state,
                       message_count = EXCLUDED.message_count, memory = EXCLUDED.memory, removed = false""",
                {**ev, "memory": json.dumps(ev["memory"]) if ev.get("memory") else None})
            with c.cursor() as cur:
                cur.executemany(
                    """INSERT INTO chat_messages(session_id, seq, role, kind, body, at, files)
                       VALUES (%s,%s,%s,%s,%s,to_timestamp(%s),%s)
                       ON CONFLICT (session_id, seq) DO UPDATE SET role = EXCLUDED.role, kind = EXCLUDED.kind, body = EXCLUDED.body,
                           files = EXCLUDED.files""",
                    [(ev["id"], m[0], m[1], m[2], m[3].replace("\x00", ""), m[4], json.dumps(m[5])) for m in ev["messages"]])


# ------------------------------------------------------------------ recording (called from the places that run things)

def _ctx() -> Tuple[Optional[str], Optional[str]]:
    try:
        from app.core import costs
        return costs.project.get(), costs.step.get()
    except Exception:  # noqa: BLE001
        return None, None


def failure(source: str, error, *, agent: str = "", step: str = "", project: Optional[str] = None, session: Optional[str] = None,
            model: str = "", finish: str = "", prompt: str = "", fix_action: Optional[dict] = None) -> Optional[str]:
    """Record that something failed. Returns the problem's fingerprint (to link a run to it). Never raises."""
    try:
        ctx_project, ctx_step = _ctx()
        err = redact(str(error))[:1500]
        category, why, fix = classify(err, finish)
        agent = agent or ctx_step or source
        key = re.sub(r"\s+", " ", err)[:200]
        seen = _recent.get(key)
        if seen and time.time() - seen[0] < 30 and source in ("step", "agent-task", "chat-task") and not prompt:
            return seen[1]                      # already recorded (with its prompt) a moment ago by the call that failed
        fp = fingerprint(category, agent, err)
        _recent[key] = (time.time(), fp)
        if len(_recent) > 200:
            _recent.clear()
        project = project or ctx_project
        red = redact(prompt or "")
        excerpt = None
        if red:
            excerpt = red if len(red) <= PROMPT_HEAD + PROMPT_TAIL else red[:PROMPT_HEAD] + "\n…[middle left out]…\n" + red[-PROMPT_TAIL:]
        if fix_action is None and project and source in ("step", "agent-task") and category not in ("safety_block", "auth", "disk"):
            fix_action = {"label": "Resume", "method": "POST", "url": f"/api/projects/{project}/resume"}
        _emit({"t": "failure", "fp": fp, "category": category, "source": source, "agent": agent[:80], "step": (step or ctx_step or "")[:80],
               "project": project, "session": session, "model": model[:80], "error": err, "finish": finish[:80], "why": why, "fix": fix,
               "fix_action": fix_action, "prompt_hash": hashlib.sha1(red.encode(), usedforsecurity=False).hexdigest()[:16] if red else None,
               "prompt_excerpt": excerpt, "prompt_chars": len(red), "at": time.time()})
        return fp
    except Exception as e:  # noqa: BLE001
        log.debug("failure not recorded: %s", str(e)[:100])
        return None


def run(run_id: str, state: str, *, source: str = "studio", kind: str = "", name: str = "", scope: Optional[str] = None,
        project: Optional[str] = None, session: Optional[str] = None, message: str = "", error: str = "", usd: Optional[float] = None,
        fp: Optional[str] = None) -> None:
    """Record a change in an agent run (queued, running, done, error, stopped, interrupted). Never raises."""
    try:
        _emit({"t": "run", "id": run_id, "state": state, "source": source, "kind": kind[:60], "name": (name or "")[:160] or None,
               "scope": scope, "project": project, "session": session, "message": redact(message)[:300] or None,
               "error": redact(error)[:600] or None, "usd": usd, "fp": fp, "at": time.time()})
    except Exception:  # noqa: BLE001
        pass


def chat_changed(sid: str, d: dict, full: bool = False) -> None:
    """Copy a chat's new messages to the database (the files stay the working copy). Never raises."""
    try:
        msgs = d.get("messages") or []
        start = 0 if full else max(0, _synced.get(sid, 0) - 3)       # the last few again: a message may have been edited
        rows = [(i, m.get("role"), m.get("kind") or "", m.get("text") or "", m.get("at") or d.get("created") or time.time(),
                 m.get("files") or []) for i, m in enumerate(msgs) if i >= start]
        _synced[sid] = len(msgs)
        _emit({"t": "chat", "id": sid, "title": (d.get("title") or "")[:200], "created": d.get("created") or time.time(),
               "updated": d.get("updated") or time.time(), "state": (d.get("turn") or {}).get("state"), "count": len(msgs),
               "memory": d.get("memory"), "messages": rows})
    except Exception as e:  # noqa: BLE001
        log.debug("chat not copied: %s", str(e)[:100])


def chat_removed(sid: str) -> None:
    """A deleted chat is hidden from search (its history stays in the database until you purge it)."""
    try:
        _synced.pop(sid, None)
        if _db_on() and not _sink:
            from app import db
            db.execute("UPDATE chat_sessions SET removed = true WHERE id = %s", (sid,))
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ reading (the Tracking page)

def available() -> bool:
    return _db_on()


def overview() -> dict:
    from app import db
    if not _db_on():
        return {"database": False, "running": [], "health": [], "failing": [], "open_failures": 0, "by_category": [],
                "spooled": SPOOL.exists() and SPOOL.stat().st_size > 0}
    e = "EXTRACT(EPOCH FROM {})::float8"
    running = db.query(f"""SELECT id, source, kind, name, scope, project_slug, session_id, state, message, {e.format('created')} AS created,
                          {e.format('started')} AS started FROM agent_runs WHERE state IN ('queued','running') ORDER BY created DESC LIMIT 60""")  # noqa: S608 - only fixed column text is formatted in; values are parameters
    health = db.query("""SELECT kind, count(*) FILTER (WHERE state = 'done') AS ok, count(*) FILTER (WHERE state = 'error') AS bad,
                         count(*) FILTER (WHERE state = 'interrupted') AS cut,
                         round(avg(duration_ms) FILTER (WHERE state = 'done'))::bigint AS avg_ms,
                         round(sum(usd), 3)::float8 AS usd, EXTRACT(EPOCH FROM max(created))::float8 AS last
                         FROM agent_runs WHERE created > now() - interval '7 days' GROUP BY kind ORDER BY count(*) FILTER (WHERE state = 'error') DESC, kind""")
    failing = db.query(f"""SELECT r.id, r.kind, r.name, r.project_slug, r.session_id, r.error, {e.format('r.finished')} AS finished, r.failure_id
                          FROM agent_runs r WHERE r.state = 'error' AND r.created > now() - interval '2 days' ORDER BY r.finished DESC LIMIT 25""")  # noqa: S608 - only fixed column text is formatted in; values are parameters
    cats = db.query("SELECT category, count(*) AS n, sum(occurrences) AS times FROM failures WHERE status = 'open' GROUP BY category ORDER BY sum(occurrences) DESC")
    n_open = sum(c["n"] for c in cats)
    return {"database": True, "running": running, "health": health, "failing": failing, "open_failures": n_open,
            "by_category": cats, "spooled": SPOOL.exists() and SPOOL.stat().st_size > 0}


def failures(status: str = "open", limit: int = 100) -> List[dict]:
    from app import db
    e = "EXTRACT(EPOCH FROM {})::float8"
    return db.query(f"""SELECT id, category, source, agent, step, project_slug, session_id, model, error, finish_reason, why, fix, fix_action,
                       prompt_excerpt, prompt_chars, status, occurrences, {e.format('first_seen')} AS first_seen,
                       {e.format('last_seen')} AS last_seen, resolved_note FROM failures WHERE status = %s
                       ORDER BY last_seen DESC LIMIT %s""", (status, max(1, min(limit, 300))))  # noqa: S608 - only fixed column text is formatted in; values are parameters


def resolve(fid: int, note: str = "") -> bool:
    from app import db
    rows = db.query("UPDATE failures SET status = 'resolved', resolved_at = now(), resolved_note = %s WHERE id = %s AND status = 'open' RETURNING id",
                    (note[:300], fid))
    return bool(rows)


def search_chats(q: str, limit: int = 40) -> List[dict]:
    from app import db
    q = (q or "").strip()[:200]
    if not q:
        return []
    return db.query("""SELECT m.session_id, s.title, m.seq, m.role,
                       ts_headline('simple', m.body, plainto_tsquery('simple', %s), 'MaxFragments=1,MinWords=8,MaxWords=28') AS snippet,
                       EXTRACT(EPOCH FROM m.at)::float8 AS at
                       FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id
                       WHERE m.tsv @@ plainto_tsquery('simple', %s) AND NOT s.removed ORDER BY m.at DESC LIMIT %s""", (q, q, max(1, min(limit, 100))))


def chats_in_database() -> List[dict]:
    from app import db
    return db.query("""SELECT id, title, message_count, state, removed, EXTRACT(EPOCH FROM updated)::float8 AS updated
                       FROM chat_sessions ORDER BY updated DESC LIMIT 300""")


def restore_chat(sid: str) -> bool:
    """Rebuild a chat's file from the database copy (messages and summary; its files and task details are not in the database)."""
    from app import db
    from app.bhim import store
    if not re.fullmatch(r"[a-z0-9]{6,32}", sid or ""):
        return False
    s = db.query("""SELECT id, title, EXTRACT(EPOCH FROM created)::float8 AS created, memory FROM chat_sessions WHERE id = %s""", (sid,))
    if not s:
        return False
    if (store.SESSIONS / sid / "session.json").exists():
        return False                                     # never overwrite a chat that is still there
    rows = db.query("""SELECT role, kind, body, EXTRACT(EPOCH FROM at)::float8 AS at, files FROM chat_messages WHERE session_id = %s ORDER BY seq""", (sid,))
    d = {"id": sid, "title": s[0]["title"] or "Restored chat", "created": s[0]["created"] or time.time(), "updated": time.time(),
         "messages": [{"role": r["role"], "kind": r["kind"] or "answer", "text": r["body"], "at": r["at"], "files": r["files"] or []} for r in rows],
         "tasks": [], "files": [], "notes": [], "cancel": False, "turn": {"state": "idle"}, "memory": s[0]["memory"]}
    (store.SESSIONS / sid).mkdir(parents=True, exist_ok=True)
    store.save(sid, d)
    return True


# ------------------------------------------------------------------ start-up housekeeping

def startup() -> dict:
    """After the database is migrated: close runs the last session left open, load the spool, copy every chat, prune old rows."""
    out = {"interrupted": 0, "spooled": 0, "chats": 0}
    if not _db_on():
        return out
    from app import db
    try:
        rows = db.query("UPDATE agent_runs SET state = 'interrupted', finished = now(), message = 'The studio stopped while this was running' "
                        "WHERE state IN ('queued','running') RETURNING id")
        out["interrupted"] = len(rows)
        if SPOOL.exists():
            lines = SPOOL.read_text(encoding="utf-8").splitlines()
            SPOOL.unlink()
            for ln in lines:
                try:
                    apply(json.loads(ln))
                    out["spooled"] += 1
                except Exception:  # noqa: BLE001
                    pass
        from app.bhim import store
        for p in store.SESSIONS.glob("*/session.json"):
            try:
                chat_changed(p.parent.name, json.loads(p.read_text(encoding="utf-8")), full=True)
                out["chats"] += 1
            except Exception:  # noqa: BLE001
                continue
        db.execute("DELETE FROM agent_runs WHERE created < now() - interval '120 days'")
        db.execute("DELETE FROM failures WHERE status = 'resolved' AND resolved_at < now() - interval '180 days'")
    except Exception as e:  # noqa: BLE001
        log.warning("tracking start-up skipped: %s", str(e)[:150])
    return out
