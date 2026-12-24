"""The Studio Doctor: an independent auditor that keeps checking the whole studio and says how to fix and improve it.

It costs nothing to run: every check reads data the studio already has (the spend ledger, the projects and their
logs, the picture inspector's verdicts, the settings, the log file, this computer) - no AI calls. It runs every
20 minutes in the background (a quiet task on Runs & queue) and whenever the creator presses Check now.

Each finding says what is wrong in plain words, the measured evidence, what fixing it saves, and the fix:
  setting - one click applies it (the same validated path as the Settings page)
  heal    - the Doctor repairs it in the studio itself (e.g. a step left 'running' by a crash)
  code    - a ready brief to paste into Claude Code, which makes the code change
  steps   - what to do in the studio
Fixes marked auto (safe and reversible) are applied by the Doctor itself when "Doctor fixes safe problems" is on;
each is listed with Undo, and a fix the creator undid is never applied by itself again.
A finding can be snoozed for 30 days; it comes back if the problem is still there. An error whose cause was fixed
can be marked fixed: its card closes, and it comes back by itself if the error happens again after that moment.
"""
import json
import math
import re
import shutil
import threading
import time
import uuid
from collections import Counter, defaultdict
from typing import Dict, List, Optional

from app.core import config, costs, logs, provider_health
from app.db.autonomy import AutonomyStore

FILE = config.ROOT / "workspace" / "doctor.json"
EVERY_MINUTES = 20
EVERY_HOURS = EVERY_MINUTES / 60
SNOOZE_DAYS = 30
WINDOW_DAYS = 30
_lock = threading.Lock()
log = logs.get("doctor")

RULE = ("Project rule: always save resources - no new or extra paid AI calls; fold anything new into calls that "
        "already happen, or use plain code. Keep the creator-facing text in simple English. Add or update tests in "
        "tests/ and run them.")


def emit_upgrade_proposal(category: str, title: str, description: str, *, evidence=None, store=None) -> dict:
    category, title = " ".join(category.split())[:80], " ".join(title.split())[:200]
    if not category or not title or not description.strip():
        raise ValueError("A proposal needs a category, title and description")
    store = store or AutonomyStore()
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"doctor:{category.casefold()}:{title.casefold()}").hex
    return (store.create("upgrade_proposals", record_id=key, source="doctor", category=category, title=title,
                         description=description[:2000], status="pending", eval_json={"evidence": evidence or []})
            or store.get("upgrade_proposals", key))


def _code(task: str, evidence: List[str], files: List[str]) -> dict:
    """A brief for Claude in the IDE: what to change, why (the measured evidence), where to start."""
    text = (f"Studio Doctor found this in the Hindi video studio (this repository):\n\n{task}\n\n"
            "Evidence (measured by the studio):\n" + "\n".join(f"- {e}" for e in evidence)
            + "\n\nStart with: " + ", ".join(files) + f"\n\n{RULE}")
    return {"kind": "code", "prompt": text}


def _f(fid: str, area: str, severity: str, title: str, detail: str, evidence: List[str], fix: Optional[dict] = None,
       saving: Optional[float] = None) -> dict:
    return {"id": fid, "area": area, "severity": severity, "title": title, "detail": detail, "evidence": evidence,
            "fix": fix, "saving_usd_month": round(saving, 2) if saving else None}


# ------------------------------------------------------------------ data

def _ledger(days: int = WINDOW_DAYS) -> List[dict]:
    since = time.time() - days * 86400
    return [e for e in costs.entries() if e.get("at", 0) >= since]


def _projects() -> List[dict]:
    from app.studio import storage
    out = []
    for p in storage.list_projects():
        try:
            out.append(storage.load(p["slug"]))
        except Exception:  # noqa: BLE001
            continue
    return out


def _month_factor(days: int = WINDOW_DAYS) -> float:
    return 30 / days


# ------------------------------------------------------------------ the checks

def _why_extra_pictures(d: dict) -> Dict[str, int]:
    """Why a video drew pictures more than once, read from its own log (free): {cause: how many times}.
    Causes: style (the visual style was changed after pictures existed), your_redraws (you rejected pictures),
    auto_redraws (the inspector redrew a bad one), reruns (the script or the pictures step was run again after pictures existed)."""
    log = [e for e in (d.get("log") or []) if isinstance(e, dict)]
    first_pic = next((e["at"] for e in log if "Economy batch started" in e.get("event", "") or "Images generated" in e.get("event", "")
                      or "Test image #" in e.get("event", "")), None)
    out: Dict[str, int] = Counter()
    for e in log:
        t = e.get("event", "")
        if "Visual style updated" in t and first_pic and e["at"] > first_pic:
            out["style"] += 1
        if "Reject & redraw this image" in t:
            out["your_redraws"] += 1
        if "inspector found" in t and "redrawing once" in t:
            out["auto_redraws"] += 1
        if first_pic and e["at"] > first_pic and re.match(r"Script draft v\d+ written", t):
            out["reruns"] += 1
    return {k: v for k, v in out.items() if v}


def _why_text(why: Dict[str, int]) -> List[str]:
    lines = []
    if why.get("style") and why.get("your_redraws"):
        lines.append(f"The visual style was changed after pictures were drawn, and {why['your_redraws']} picture(s) were rejected and "
                     "redrawn one by one. Settle the look on the test picture: every picture drawn before a style change is drawn again.")
    elif why.get("your_redraws"):
        lines.append(f"{why['your_redraws']} picture(s) were rejected and redrawn at your request.")
    if why.get("reruns"):
        lines.append(f"The script was written again {why['reruns']} time(s) after pictures existed - new descriptions mean every picture is drawn again.")
    if why.get("auto_redraws"):
        lines.append(f"{why['auto_redraws']} picture(s) were redrawn by the picture inspector (it found a problem).")
    return lines


def check_repeat_pictures(led: List[dict], projects: List[dict]) -> List[dict]:
    """Pictures paid for more than once: a project paying for many more pictures than it shows."""
    from app.studio import storage
    paid = defaultdict(lambda: [0, 0.0])
    for e in led:
        if e.get("kind") == "image":
            paid[e["project"]][0] += 1
            paid[e["project"]][1] += e.get("usd", 0)
    rows = []
    for d in projects:
        if not d.get("script"):
            continue
        needed = len(storage.all_shots(d)) + len(d["script"].get("characters", [])) + 1   # shots + sheets + test
        n, usd = paid.get(d["slug"], (0, 0.0))
        if needed > 1 and n > needed * 1.4 and n - needed >= 5:
            waste = usd * (n - needed) / n
            rows.append((d, needed, n, waste))
    if not rows:
        return []
    waste = sum(r[3] for r in rows)
    ev, causes = [], Counter()
    for d, need, n, w in sorted(rows, key=lambda r: -r[3])[:5]:
        ev.append(f"'{(d.get('script') or {}).get('title_en') or d['slug']}': needs ~{need} pictures, paid for {n} (~${w:.2f} extra)")
        why = _why_extra_pictures(d)
        causes.update(why)
        ev += [f"   why: {x}" for x in _why_text(why)] or ["   why: the log shows no single cause (several runs of the pictures step)"]
    steps = []
    if causes.get("style") or causes.get("your_redraws"):
        steps.append("Decide the visual style before you approve the test picture. Changing it later redraws every picture already drawn.")
    if causes.get("reruns"):
        steps.append("Change words on the Script/Voice step, or rewrite only the scenes that need it, instead of re-running the whole script.")
    steps += ["Redraw single pictures you don't like instead of restarting the pictures step.",
              "The picture memory already reuses any picture asked for again with the same description, for free."]
    return [_f("repeat-pictures", "cost", "high" if waste > 3 else "medium",
               "Pictures were paid for more than once",
               "Some videos paid for their pictures two or three times. The reasons found in each video's own log are listed "
               "under it. The picture memory reuses any picture asked for again with the same description for free; a changed "
               "look or a new script means new descriptions, so those pictures are drawn again.", ev,
               {"kind": "steps", "steps": steps},
               waste * _month_factor())]


def check_full_price_pictures(led: List[dict]) -> List[dict]:
    from app.core import config
    from app.studio import prefs
    if not config.ECONOMY_BATCHES:
        return []          # never suggest, or apply by itself, an option that is switched off
    imgs = [e for e in led if e.get("kind") == "image" and not str(e.get("step", "")).startswith("test")]
    full = [e for e in imgs if "batch" not in (e.get("note") or "")]
    usd_full = sum(e["usd"] for e in full)
    if len(imgs) < 10 or usd_full < 1 or len(full) / len(imgs) < 0.4:
        return []
    ev = [f"{len(full)} of {len(imgs)} pictures in the last {WINDOW_DAYS} days were at full price (${usd_full:.2f})"]
    if prefs.value("IMAGE_MODE_DEFAULT") != "economy":
        fix = {"kind": "setting", "changes": {"IMAGE_MODE_DEFAULT": "economy"}, "label": "Make Economy the default",
               "auto": True}
        ev.append("Default way to draw pictures: Now (full price)")
    else:
        fix = {"kind": "steps", "steps": ["When you approve the test picture, choose 💰 Economy (half price).",
                                          "Use ⚡ Draw now only when a video must be ready within the hour."]}
    return [_f("full-price-pictures", "cost", "medium", "Most pictures were drawn at full price",
               "Economy draws the very same pictures at half price; it only takes longer (minutes to a few hours).",
               ev, fix, usd_full / 2 * _month_factor())]


def _kind_of_fix(text: str) -> str:
    t = (text or "").lower()
    for k in ("wrong people count", "duplicate person", "character mismatch", "out of place", "text in image",
              "anatomy", "wrong subject"):
        if t.startswith(k):
            return k
    return "other"


def check_inspector_redraws(projects: List[dict]) -> List[dict]:
    from app.studio import storage
    shots = fixed = 0
    kinds: Counter = Counter()
    examples: Dict[str, str] = {}
    for d in projects:
        for sh in storage.all_shots(d) if d.get("script") else []:
            shots += 1
            af = (sh.get("qa") or {}).get("auto_fixed")
            if af:
                fixed += 1
                k = _kind_of_fix(af)
                kinds[k] += 1
                examples.setdefault(k, af[:180])
    if shots < 20 or fixed / shots < 0.12:
        return []
    price = costs.price("image", 1500, 1300)
    ev = [f"{fixed} of {shots} pictures ({fixed / shots:.0%}) were drawn twice because the inspector found a problem"]
    ev += [f"{k}: {n} times - e.g. \"{examples[k]}\"" for k, n in kinds.most_common(4)]
    top = kinds.most_common(1)[0][0]
    return [_f("inspector-redraws", "quality", "medium", f"{fixed / shots:.0%} of pictures needed an automatic redraw",
               f"Most often: {top}. Each redraw is a second paid picture. Better shot descriptions prevent the problem "
               "before the first picture is drawn.", ev,
               _code(f"Too many pictures are redrawn by the picture inspector (most often '{top}'). Improve the shot "
                     "planning instructions (SHOTS_SYSTEM) and the picture prompt (_shot_prompt) so the first picture "
                     "is right. Keep main characters exact; background people and props are ambience and must never "
                     "cause a redraw.", ev, ["app/ai/llm.py (SHOTS_SYSTEM)", "app/pipeline/images.py (_shot_prompt)",
                                             "app/ai/inspect.py"]),
               fixed * price * _month_factor() / 2)]


def check_test_attempts(projects: List[dict]) -> List[dict]:
    tries = [((d.get("test") or {}).get("image") or {}).get("n", 0) for d in projects]
    tries = [n for n in tries if n]
    if len(tries) < 2 or sum(tries) / len(tries) <= 2:
        return []
    avg = sum(tries) / len(tries)
    ev = [f"The test picture took {avg:.1f} attempts on average over {len(tries)} videos (max {max(tries)})"]
    return [_f("test-attempts", "quality", "low", "The test picture usually needs several tries",
               "Each try is a paid picture, and it shows the look isn't right first time. Describe the look you like "
               "once in the channel's style, so every video starts from it.", ev,
               _code("The first test picture is rejected too often. Use what the creator rejected (the feedback in "
                     "each project's log) to improve the style bible the script step writes and the picture prompt, "
                     "and reuse the channel's approved style picture as the reference for new videos.", ev,
                     ["app/pipeline/images.py (make_test_image)", "app/ai/llm.py (style_bible in the script prompt)",
                      "app/studio/series.py"]))]


def check_script_rewrites(projects: List[dict]) -> List[dict]:
    rows = [(d, d.get("script_version", 0)) for d in projects if d.get("script_version")]
    if len(rows) < 2:
        return []
    avg = sum(v for _, v in rows) / len(rows)
    if avg <= 2:
        return []
    feedback = []
    for d, _ in rows:
        for e in d.get("log", []):
            m = re.search(r"\(feedback: (.+)\)$", e.get("event", ""))
            if m and "Script draft" in e["event"]:
                feedback.append(m.group(1)[:160])
    ev = [f"Scripts took {avg:.1f} drafts on average over {len(rows)} videos"] + [f"Your feedback: \"{x}\"" for x in feedback[:6]]
    return [_f("script-rewrites", "quality", "medium" if avg > 3 else "low", "Scripts often need several drafts",
               "Every draft is a paid AI call and your time. The same feedback again and again means the script "
               "instructions should already say it.", ev,
               _code("Scripts are rewritten too often. Read the creator's repeated feedback below and build it into "
                     "the script-writing instructions (or the channel brief) so first drafts already follow it.", ev,
                     ["app/ai/llm.py (generate_script)", "app/pipeline/script.py", "app/studio/playbook.py"]))]


def check_errors() -> List[dict]:
    """Errors in logs/app.log during the last 7 days, grouped by message. Occurrences up to the moment an error was
    marked fixed don't count; a new one after it reopens the card."""
    since = time.time() - 7 * 86400
    resolved = _read().get("resolved") or {}
    groups: Dict[str, List[str]] = defaultdict(list)
    files = sorted(logs.LOG_DIR.glob("app.log*")) if logs.LOG_DIR.exists() else []
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (ERROR|CRITICAL)\s+(\S+): (.*)", line)
            if not m or _from_tests(lines, i):
                continue
            try:
                at = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
            if at < since:
                continue
            sig = f"{m.group(3)}: " + re.sub(r"[0-9a-f]{6,}|\d+", "#", m.group(4))[:120]
            if at <= resolved.get(_error_id(sig), 0):
                continue
            groups[sig].append(line[:400])
    out = []
    for sig, lines in sorted(groups.items(), key=lambda x: -len(x[1]))[:5]:
        n = len(lines)
        out.append(_f(_error_id(sig), "reliability", "high" if n >= 3 else "medium",
                      f"An error happened {n} time{'s' if n > 1 else ''} this week",
                      sig, [f"Last: {lines[-1]}"],
                      _code("Find and fix the cause of this error from the studio's log (logs/app.log has the full "
                            "traceback next to these lines). Make the fix safe for videos already in progress.",
                            [f"{n} times in 7 days", *lines[-3:]], ["logs/app.log", "the module named in the error"])))
    return out


def _error_id(sig: str) -> str:
    return "error-" + re.sub(r"\W+", "-", sig.lower())[:60]


def _from_tests(lines: List[str], i: int) -> bool:
    """An error raised on purpose by the test suite (its traceback runs through tests/) is not a studio problem."""
    for nxt in lines[i + 1:i + 80]:
        if re.match(r"\d{4}-\d\d-\d\d \d\d:", nxt):
            return False
        if "/tests/" in nxt or "conftest.py" in nxt:
            return True
    return False


def check_stuck_batches(projects: List[dict]) -> List[dict]:
    out = []
    for d in projects:
        b = d.get("image_batch") or {}
        if b.get("at") and time.time() - b["at"] > 26 * 3600:
            out.append(_f(f"stuck-batch-{d['slug']}", "reliability", "high", "An economy picture batch is waiting too long",
                          "Google finishes batches within 24 hours. This one is older - draw the pictures now or restart the step.",
                          [f"'{d['slug']}': waiting {int((time.time() - b['at']) / 3600)} hours for {len(b.get('ids', []))} pictures"],
                          {"kind": "steps", "steps": [f"Open the video '{d['slug']}' and press ⚡ Draw now on the Pictures step."],
                           "link": f"#p/{d['slug']}"}))
    return out


def check_budget(led: List[dict]) -> List[dict]:
    from app.studio import prefs
    month = time.strftime("%Y-%m")
    spent = costs.summary(month).get("usd", 0)
    budget = prefs.budget()
    day = int(time.strftime("%d"))
    days_in = 31 if time.strftime("%m") in ("01", "03", "05", "07", "08", "10", "12") else 30
    pace = spent / max(day, 1) * days_in
    if not budget:
        if spent < 5:
            return []
        suggest = int(math.ceil(max(pace, spent) * 1.2 / 5) * 5)
        return [_f("no-budget", "cost", "low", "No monthly budget is set",
                   "A budget warns you when spending runs ahead, so a mistake (like a loop redrawing pictures) is noticed "
                   "the same day. It stops work only if 'Stop at the budget' is on.",
                   [f"Spent ${spent:.2f} so far this month; at this pace ~${pace:.0f} by the month's end"],
                   {"kind": "setting", "changes": {"MONTHLY_BUDGET_USD": suggest}, "label": f"Set a ${suggest} budget",
                    # with 'Stop at the budget' on, a budget is a limit: only the creator sets one
                    "auto": not prefs.value("BUDGET_STOP")})]
    if pace > budget * 1.1 and day >= 5:
        return [_f("over-budget-pace", "cost", "medium", "Spending is running ahead of the budget",
                   "At this pace the month ends over budget. The biggest costs are shown on Settings → Usage & spend.",
                   [f"${spent:.2f} spent by day {day}; pace ~${pace:.0f} vs budget ${budget:.0f}"],
                   {"kind": "steps", "steps": ["Use 💰 Economy for pictures.", "Check Settings → Usage & spend → By step."]})]
    return []


def check_experiments(led: List[dict]) -> List[dict]:
    """Paid calls that made no video: tests and model trials."""
    rows = defaultdict(float)
    for e in led:
        s = str(e.get("step") or "")
        if "test" in s and s != "test image":
            rows[s] += e.get("usd", 0)
    usd = sum(rows.values())
    if usd < 1:
        return []
    return [_f("experiments", "cost", "low", f"${usd:.2f} went on trials, not videos",
               "Model and feature trials are useful, but they cost the same as real work. Try on one picture, not a batch.",
               [f"{k}: ${v:.2f}" for k, v in sorted(rows.items(), key=lambda x: -x[1])[:5]])]


def check_settings() -> List[dict]:
    from app.studio import prefs
    out = []
    if not prefs.value("INSPECT_PICTURES"):
        out.append(_f("inspector-off", "quality", "medium", "The picture inspector is off",
                      "It costs a fraction of a cent per picture and catches a wrong main character, text or broken "
                      "hands before you see them - cheaper than a rejection round.",
                      ["Settings → Cost & budget → Picture inspector: off"],
                      {"kind": "setting", "changes": {"INSPECT_PICTURES": True}, "label": "Turn the inspector on"}))
    if config.GEMINI_FAST_MODEL == config.GEMINI_TEXT_MODEL:
        out.append(_f("no-fast-model", "cost", "low", "Light tasks use the main (expensive) text model",
                      "Checks and sorting can run on a cheaper flash model at a fraction of the price.",
                      [f"Fast model = main model = {config.GEMINI_TEXT_MODEL}"],
                      {"kind": "steps", "steps": ["Settings → AI models & prices → set 'Fast model' to a flash model."]}))
    return out


def check_system() -> List[dict]:
    out = []
    try:
        du = shutil.disk_usage(config.PROJECTS_DIR)
    except OSError:
        return out
    free = du.free / 1024 ** 3
    if free < 15:
        out.append(_f("disk-low", "system", "high" if free < 5 else "medium", f"Only {free:.0f} GB of disk left",
                      "Rendering a video needs several GB of working space; a full disk stops a render half-way.",
                      [f"{free:.1f} GB free of {du.total / 1024 ** 3:.0f} GB"],
                      {"kind": "steps", "steps": ["Library → Trash → delete old videos forever.",
                                                  "Move finished videos you've uploaded to another drive."]}))
    if not shutil.which(config.FFMPEG):
        out.append(_f("no-ffmpeg", "system", "high", "FFmpeg is missing", "Videos can't be put together without it.",
                      ["ffmpeg not found"], {"kind": "steps", "steps": ["Install it: brew install ffmpeg"]}))
    return out


def check_memory_working() -> List[dict]:
    from app.ai import picture_memory
    s = picture_memory.savings(time.time() - WINDOW_DAYS * 86400)
    if not s["reuses"]:
        return []
    st = picture_memory.stats()
    return [_f("memory-savings", "cost", "good", f"The picture memory saved ${s['saved_usd']:.2f}",
               "Pictures asked for again with the same description were reused instead of paid for again.",
               [f"{s['reuses']} pictures reused in the last {WINDOW_DAYS} days",
                f"{st['pictures']} pictures remembered ({st['mb']} MB, all kept)"])]


def check_stale_jobs(projects: List[dict]) -> List[dict]:
    """A step the record says is running, with no worker behind it (left by a crash) - the video looks busy forever."""
    from app.pipeline import jobs
    out = []
    for d in projects:
        j = d.get("job") or {}
        if j.get("state") == "running" and d["slug"] not in jobs._active and not d.get("queue"):
            out.append(_f(f"stale-job-{d['slug']}", "reliability", "high", "A video looks busy but nothing is working on it",
                          "Its step was cut off (the studio stopped or crashed) - it would stay 'running' forever and "
                          "block its buttons. Marking it stopped keeps all finished work; Resume continues from there.",
                          [f"'{(d.get('script') or {}).get('title_en') or d['slug']}': '{j.get('name', '?')}' shows running, no worker"],
                          {"kind": "heal", "action": "stale-job", "slug": d["slug"], "auto": True,
                           "label": "Mark it stopped (Resume continues)", "link": f"#p/{d['slug']}"}))
    return out


def check_expired_trash() -> List[dict]:
    from app.studio import trash
    cutoff = time.time() - trash.TRASH_DAYS * 86400
    n = sum(1 for it in trash.items() if it["deleted_at"] < cutoff) + sum(1 for it in trash.file_items() if it["at"] < cutoff)
    if not n:
        return []
    return [_f("expired-trash", "system", "low", f"{n} deleted item(s) are past their {trash.TRASH_DAYS} days in the Trash",
               "Videos and files you deleted stay in the Trash for a while in case you change your mind; these are past "
               "that time and only take disk space.", [f"{n} item(s) older than {trash.TRASH_DAYS} days"],
               {"kind": "heal", "action": "purge-trash", "auto": True, "label": "Clear them"})]


def _heal(fix: dict) -> str:
    """Repairs the Doctor makes in the studio itself (free, local)."""
    if fix["action"] == "stale-job":
        from app.studio import storage

        def fn(d):
            j = d.get("job") or {}
            if j.get("state") == "running":
                j.update(state="stopped", message="Stopped by the Studio Doctor (the step was cut off). Resume continues from here.")
                d.setdefault("log", []).append({"at": time.time(), "event": "Studio Doctor: step was left running with no worker - marked stopped"})
        storage.update(fix["slug"], fn)
        return f"'{fix['slug']}' marked stopped"
    if fix["action"] == "purge-trash":
        from app.studio import trash
        return f"{trash.purge_expired()} expired item(s) cleared from the Trash"
    if fix["action"] == "retire-tool":
        from app.bhim import tools
        tools.retire(fix["tool"], "retired by the Studio Doctor")
        return f"tool '{fix['tool']}' retired (archived - Undo restores it)"
    raise ValueError("Unknown repair")



# ------------------------------------------------------------------ UX: what the creator actually runs into

SLOW_MS = 1500            # a page/action slower than this (95th percentile) is felt as slow
MIN_CALLS = 10


def check_ux() -> List[dict]:
    """Slow pages, actions that often fail, and errors on screen - measured locally (app/core/metrics.py)."""
    from app.core import metrics
    live = metrics.summary(time.time() - 7 * 86400)
    routes = live["routes"] or (metrics.saved().get("routes") or {})
    errors = live["errors"] or (metrics.saved().get("errors") or [])
    out = []
    for key, r in sorted(routes.items(), key=lambda x: -x[1]["p95_ms"]):
        method, path = key.split(" ", 1)
        if r["calls"] >= MIN_CALLS and r["p95_ms"] > SLOW_MS and method == "GET":
            out.append(_f(f"slow-{_slug(key)}", "ux", "medium" if r["p95_ms"] > 3000 else "low",
                          f"A screen is slow to load ({r['p95_ms'] / 1000:.1f} s)",
                          f"{path} takes {r['p95_ms'] / 1000:.1f} s for 1 in 20 loads (typical {r['p50_ms'] / 1000:.1f} s). "
                          "Anything over ~1 s feels sluggish.",
                          [f"{key}: {r['calls']} calls, median {r['p50_ms']:.0f} ms, 95th percentile {r['p95_ms']:.0f} ms"],
                          _code(f"Make {key} fast: find what is slow (repeated file/DB reads, work that could be cached or "
                                "done in the background, too much data returned) and fix the cause. Keep its response "
                                "the same.", [f"p95 {r['p95_ms']:.0f} ms over {r['calls']} calls"], [f"the router serving {path}"])))
        failed = r["client_errors"] + r["server_errors"]
        if method != "GET" and failed >= 5 and failed / r["calls"] >= 0.25:
            server = r["server_errors"] >= r["client_errors"]
            out.append(_f(f"failing-{_slug(key)}", "ux" if not server else "reliability", "medium",
                          f"An action fails {failed / r['calls']:.0%} of the time",
                          ("It breaks on the server." if server else
                           "The studio offers it, then refuses it - the button should be disabled or explain itself "
                           "before it is pressed."),
                          [f"{key}: {failed} of {r['calls']} calls failed ({r['client_errors']} refused, {r['server_errors']} errors)"],
                          _code(("Fix the server error behind " if server else "Stop offering an action that will be "
                                 "refused: disable or hide the control when it can't work and say why, for ") + key + ".",
                                [f"{failed}/{r['calls']} failed"], [f"the router serving {path}", "static/js (the page that calls it)"])))
    for e in errors[:5]:
        out.append(_f(f"page-error-{_slug(e['message'] + e['where'])}", "ux", "medium" if e["count"] >= 3 else "low",
                      f"The page hit an error {e['count']} time{'s' if e['count'] > 1 else ''}",
                      e["message"], [f"at {e['where'] or 'unknown place'} on {', '.join(e['pages'])}"],
                      _code("Fix this error in the studio's page code; make the screen keep working if it happens.",
                            [e["message"], f"at {e['where']}", f"{e['count']} times on {', '.join(e['pages'])}"],
                            ["static/js (the file named above)"])))
    return out


def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:60]


# ------------------------------------------------------------------ agents, tools and memory

def check_agents() -> List[dict]:
    """Agents that keep failing (studio agents and BHIM's temporary ones), budget stops."""
    from app.bhim import factory
    from app.core import tasks
    out = []
    since = time.time() - 86400
    fails: Dict[str, List[dict]] = defaultdict(list)
    for t in tasks.listing("*"):
        if t["state"] == "error" and (t.get("finished") or 0) >= since:
            fails[t["kind"]].append(t)
    for kind, rows in fails.items():
        if len(rows) >= 2:
            out.append(_f(f"agent-failing-{kind}", "agents", "high" if len(rows) >= 4 else "medium",
                          f"The {rows[0]['title'].split(':')[0]} agent failed {len(rows)} times today",
                          "Work it should have done didn't happen.", [r["error"] or r["message"] for r in rows[:4]],
                          _code(f"The '{kind}' agent keeps failing. Find the cause from the errors (logs/app.log has the "
                                "full traceback by error id) and make it robust.", [r["error"] or "" for r in rows[:4]],
                                ["app/studio/hub.py", "logs/app.log"])))
    recent = [r for r in factory.history(300) if r.get("at", 0) >= time.time() - 30 * 86400]
    budget = [r for r in recent if r.get("status") == "failed" and (r.get("usd") or 0) >= r.get("budget_usd", 1) * 0.95]
    if len(budget) >= 3:
        out.append(_f("temp-agents-budget", "agents", "low", f"{len(budget)} temporary agents stopped at their budget",
                      "BHIM designs small budgets on purpose; if the same kind of work keeps hitting the cap, it needs "
                      "a standing agent or a larger cap.", [f"{r['name']}: ${r.get('usd') or 0:.2f} of ${r['budget_usd']:.2f}" for r in budget[:5]],
                      {"kind": "steps", "steps": ["Look at what they were doing in the chats listed on Runs & queue.",
                                                  "If it is recurring, promote the design (below) or raise Settings → "
                                                  "Cost → Most a temporary agent may spend."]}))
    for c in factory.promotion_candidates():
        out.append(_f(f"promote-{c['key']}", "agents", "low", f"Keep '{c['name']}' as a permanent agent?",
                      f"BHIM created this specialist {c['created']} times ({c['succeeded']} succeeded, about "
                      f"${c['usd_avg']:.3f} each). A permanent agent is assigned directly - no new design each time.",
                      [f"Purpose: {c['purpose']}", f"Tools: {', '.join(c['design']['tools'])}",
                       f"Model: {c['design']['model']}, budget ${c['design']['budget_usd']:.2f}"],
                      {"kind": "promote", "key": c["key"], "label": "Make it permanent"}))
    return out


TOOL_UNUSED_DAYS = 60
TOOL_FAILED_DAYS = 7


def check_tools() -> List[dict]:
    """Tools agents built: failed ones and ones nobody used for a long time are retired (archived, restorable)."""
    from app.bhim import tools
    out = []
    now = time.time()
    for m in tools.lifecycle():
        if m.get("status") == "failed" and now - (m.get("created") or now) > TOOL_FAILED_DAYS * 86400:
            out.append(_f(f"tool-failed-{m['name']}", "agents", "low", f"Tool '{m['name']}' never passed its test",
                          "It was never usable; it only clutters the tools list agents read.", [m.get("description") or ""],
                          {"kind": "heal", "action": "retire-tool", "tool": m["name"], "auto": True, "label": "Retire it"}))
        elif m.get("status") == "ready" and now - (m.get("last_used") or m.get("created") or now) > TOOL_UNUSED_DAYS * 86400:
            out.append(_f(f"tool-unused-{m['name']}", "agents", "low", f"Tool '{m['name']}' unused for {TOOL_UNUSED_DAYS}+ days",
                          "Every registered tool is described to the agents on every call - unused ones cost tokens "
                          "and attention. Retired tools are archived and can be restored.",
                          [f"{m.get('uses') or 0} uses in total; last used "
                           + (time.strftime('%Y-%m-%d', time.localtime(m['last_used'])) if m.get("last_used") else "never")],
                          {"kind": "heal", "action": "retire-tool", "tool": m["name"], "auto": True, "label": "Retire it"}))
    return out


def check_memory() -> List[dict]:
    """The playbook: lessons that can't reach the prompts. Repeats are retired by the growth analysis that runs on
    its own schedule (no extra call), so only lessons still waiting after such an analysis are worth raising -
    those are distinct advice crowded out, which only the creator can rank."""
    from app.studio import channels, growth, playbook
    out = []
    for c in [{"id": None, "name": "Studio-wide"}] + channels.list_all():
        ins = growth.insights_for(c["id"])
        if "lessons_merged" not in ins:       # no analysis has tidied this playbook yet: the next one will
            continue
        left = [x for x in playbook.selection(c["id"])["left_out"] if x.get("at", 0) < ins.get("at", 0)]
        if len(left) >= 5:
            out.append(_f(f"memory-left-out-{c['id'] or 'studio'}", "memory", "low",
                          f"{len(left)} lessons of '{c['name']}' don't reach the scripts",
                          "Each step gets the strongest lessons per area; the rest wait. Repeats were already "
                          "retired by the last analysis, so these are different pieces of advice competing for space.",
                          [f"[{x['area']}] {x['lesson'][:110]} - {x['why']}" for x in left[:5]],
                          {"kind": "steps", "steps": ["Grow → Playbook: switch off the lessons that matter least, "
                                                      "so the ones you want are used."],
                           "link": "#grow"}))
    return out


def check_capabilities() -> List[dict]:
    """What BHIM couldn't do for you in the last 30 days - the capabilities the platform lacks."""
    from app.bhim import store as bstore
    since = time.time() - 30 * 86400
    gaps = []
    for s in bstore.list_sessions()[:200]:
        if s["updated"] < since:
            break
        try:
            d = bstore.load(s["id"])
        except (OSError, ValueError):
            continue
        for t in d.get("tasks", []):
            r = t.get("result") or {}
            if t.get("status") == "failed" and (t.get("finished") or 0) >= since:
                why = (r.get("errors") or r.get("summary") or "")[:200]
                if not re.search(r"budget|cancel", why, re.I):
                    gaps.append(f"'{t.get('objective', '')[:90]}' ({t.get('agent_name') or t.get('agent')}): {why}")
    if len(gaps) < 2:
        return []
    return [_f("capability-gaps", "improvement", "medium", f"BHIM couldn't finish {len(gaps)} tasks this month",
               "These are things you asked for that the platform can't do yet - the clearest list of what to build next.",
               gaps[:8],
               _code("BHIM failed these tasks. For each recurring kind, decide what the platform lacks (a standing agent, "
                     "a built-in tool, a capability in the Video Studio) and build it properly, with tests.", gaps[:8],
                     ["app/bhim/agents.py", "app/bhim/tools.py", "app/bhim/orchestrator.py"]))]


def check_improvements() -> List[dict]:
    """Ideas from the self-check agent (its existing AI recommendations - reused here, no new call)."""
    from app.studio import selfcheck
    last = selfcheck.last() or {}
    out = []
    for i, r in enumerate((last.get("recommendations") or [])[:5]):
        needs = r.get("needs") or []
        fix = (_code(f"Build this improvement: {r.get('title')}. Steps: " + "; ".join(r.get("steps") or []),
                     [r.get("expected_impact", "")], ["see the self-check (Grow → How BHIM gets smarter)"])
               if any("code" in n.lower() for n in needs) else
               {"kind": "steps", "steps": r.get("steps") or [], "link": "#grow"})   # yours to do: a setting, data, time
        out.append(_f(f"idea-{_slug(r.get('title', str(i)))}", "improvement", "low", r.get("title", "An improvement"),
                      r.get("expected_impact", ""), [f"Needs: {', '.join(needs)}"], fix))
    return out


def check_instructions(projects: List[dict]) -> List[dict]:
    """The instructions the studio gives its AI: open concerns, amendments that made videos worse, and the mistakes
    scripts keep making (found by free text checks). All local, no AI call."""
    from app.studio import guidelines, quality
    out = []
    drift = guidelines.audit()
    for x in drift:
        out.append(_f(f"instruction-worse-{x['id']}-{x['version']}-{x['metric']}", "quality", "medium",
                      f"Version {x['version']} of '{guidelines.CATALOG[x['id']].title}' may have made videos worse",
                      f"{x['metric'].replace('_', ' ')} went from {x['from']:g} to {x['to']:g} after the change. "
                      "Other instructions may have changed at the same time, so check before undoing.",
                      [f"{x['metric']}: {x['from']:g} → {x['to']:g}"],
                      {"kind": "steps", "steps": ["Open the instruction on the Guidelines page and read the history.",
                                                  "Undo the last change, or draft a better one from the concern."],
                       "link": f"#guidelines/{x['id']}"}))
    open_n = sum(len(guidelines.detail(g)["concerns"]) for g in guidelines.CATALOG)
    if open_n and not drift:
        out.append(_f("instruction-concerns", "quality", "low", f"{open_n} concern(s) wait on the Guidelines page",
                      "The analysis or an agent flagged instructions that may be wrong. Reading them is free; drafting a "
                      "change is one AI call and only when you ask.", [f"{open_n} open concern(s)"],
                      {"kind": "steps", "steps": ["Open Guidelines and read the concerns."], "link": "#guidelines"}))
    scripts = [d for d in projects if (d.get("script") or {}).get("scenes")][-20:]
    if len(scripts) >= 5:
        kinds: Counter = Counter()
        for d in scripts:
            for k in set(quality.metrics(d)["lint_kinds"]):
                kinds[k] += 1
        common = [(k, n) for k, n in kinds.most_common() if n / len(scripts) >= 0.4 and k != "latin_in_speech"]
        if common:
            ev = [f"{k.replace('_', ' ')}: {n} of {len(scripts)} scripts" for k, n in common[:5]]
            out.append(_f("script-lint-common", "quality", "medium", "The same script mistakes keep appearing",
                          "Free text checks found these in many recent scripts. If the script writer's instructions "
                          "already say not to, the wording may need to be firmer or give an example.", ev,
                          _code("Recent scripts keep breaking rules the script writer is told. Read the examples in "
                                "workspace/evals/script-failures.jsonl and make the instruction clearer (an example of "
                                "the right and the wrong way works best). Add a test.", ev,
                                ["app/ai/llm.py (SCRIPT_SYSTEM)", "app/studio/quality.py", "workspace/evals/script-failures.jsonl"])))
    return out


def check_auto_corrections() -> List[dict]:
    """What the studio is correcting by itself right now (learned from its own results, no AI call). Shown so it is never silent."""
    from app.studio import calibration
    st = calibration.status("")
    if not st:
        return []
    way = "long" if st["ratio"] > 1 else "short"
    pct = abs(round((st["ratio"] - 1) * 100))
    return [_f("auto-length", "quality", "good", f"The studio is correcting script length by itself ({pct}% too {way})",
               f"The AI's first drafts have been coming back about {pct}% too {way}, so each new script now asks for "
               f"{round(st['asks'] * 100)}% of the target length. This saves the rewrite you would otherwise ask for.",
               [f"Median of the last {st['samples']} first drafts: {st['ratio']:.2f} × the length asked for",
                "Switch it off in Settings: 'The studio corrects the script length by itself'"])]


def check_ai_efficiency(led: List[dict]) -> List[dict]:
    """Which kinds of AI call send a lot of text and get none of it back at the cached price. Measured from the spend
    ledger (no AI call). A repeated START of a prompt is billed at a quarter; so a step that sends thousands of tokens every
    time with none cached has a prompt whose changing part comes before its fixed part, or whose fixed part is too short."""
    steps: Dict[str, dict] = {}
    for e in led:
        if e.get("kind") != "text":
            continue
        name = re.sub(r"\s*\d+[a-z]?$", "", (e.get("step") or "other")).strip() or "other"
        if name.startswith("agent:"):
            name = "agents"
        b = steps.setdefault(name, {"n": 0, "in": 0, "cached": 0, "usd": 0.0})
        b["n"] += 1
        b["in"] += int(e.get("in", 0))
        b["usd"] += float(e.get("usd", 0))
        m = re.match(r"(\d+) cached", e.get("note", "") or "")
        b["cached"] += int(m.group(1)) if m else 0
    out = []
    for name, b in sorted(steps.items(), key=lambda x: -x[1]["usd"]):
        avg = b["in"] // max(1, b["n"])
        share = b["cached"] / max(1, b["in"])
        # what caching could save: about half of such a prompt is fixed text, billed at a quarter instead of in full
        save = b["in"] / 1e6 * config.PRICES["text"][0] * 0.5 * 0.75 * (30 / WINDOW_DAYS)
        if b["n"] < 15 or avg < 4000 or share >= 0.05 or save < 1.0:        # not worth a finding below $1 a month
            continue
        out.append(_f(f"ai-prefix-{_slug(name)}", "cost", "medium", f"'{name}' AI calls send {avg:,} tokens each, none at the cached price",
                      "Gemini bills the repeated start of a prompt at a quarter of the price, but only when that start is identical "
                      "every time. Here nothing was reused, so each call pays full input price.",
                      [f"{b['n']} calls in {WINDOW_DAYS} days, about {avg:,} input tokens each ({b['in'] / 1e6:.2f}M in total)",
                       f"Spent ${b['usd']:.2f}; cached input: {share * 100:.0f}%"],
                      _code(f"Reorder the '{name}' prompt so everything that stays the same between calls (instructions, rules, "
                            "rosters, the channel brief) comes first and everything that changes (the chat, the topic, the newest "
                            "feedback) comes last. Keep the first part byte-identical between calls. Then check the cached share here.",
                            [f"{b['n']} calls, ~{avg:,} input tokens each, {share * 100:.0f}% cached"], ["app/ai/llm.py", "app/bhim/orchestrator.py"]), save))
    return out[:4]


def check_ai_failures() -> List[dict]:
    """Prompts and runs that keep failing (from the Tracking page), each with why it fails and what to do. Needs the database."""
    try:
        from app.studio import tracking
        rows = tracking.failures("open", 50) if tracking._db_on() else []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in [x for x in rows if x["occurrences"] >= 3][:5]:
        out.append(_f(f"track-{r['id']}", "reliability", "high" if r["occurrences"] >= 6 else "medium",
                      f"{r['agent'] or r['source']} keeps failing ({r['occurrences']} times): {r['why'][:80]}", r["why"],
                      [f"What to do: {r['fix']}", f"Error: {str(r['error'])[:200]}"],
                      {"kind": "steps", "steps": [r["fix"], "Details and the prompt that failed: Tracking → Failures."], "link": "#tracking"}))
    return out


def check_chat_memory() -> List[dict]:
    """BHIM chats that grew very large. The AI only sees a trimmed view of them, but the file is read and written on every message."""
    from app.bhim import store as bstore
    out = []
    try:
        for s in bstore.list_sessions():
            p = bstore.sdir(s["id"]) / "session.json"
            mb = p.stat().st_size / 1e6 if p.exists() else 0
            if mb >= 2:
                out.append(_f(f"chat-big-{s['id']}", "memory", "low", f"The chat '{s['title'][:40]}' has grown to {mb:.1f} MB",
                              "Every message rewrites this file, so it gets slower as it grows. BHIM still sees only its recent part plus a summary.",
                              [f"{mb:.1f} MB on disk"],
                              {"kind": "steps", "steps": ["Start a new chat for new work; BHIM carries nothing over except what you tell it.",
                                                          "Nothing is deleted from this chat."], "link": f"#chat/{s['id']}"}))
    except Exception:  # noqa: BLE001
        return []
    return out[:3]


CHECKS = [check_instructions, check_repeat_pictures, check_full_price_pictures, check_inspector_redraws, check_test_attempts,
          check_script_rewrites, check_errors, check_stuck_batches, check_budget, check_experiments, check_settings,
          check_system, check_memory_working, check_stale_jobs, check_expired_trash, check_ux, check_agents,
          check_tools, check_memory, check_capabilities, check_improvements, check_ai_efficiency, check_ai_failures,
          check_chat_memory, check_auto_corrections]
ORDER = {"high": 0, "medium": 1, "low": 2, "good": 3}


# ------------------------------------------------------------------ run, store, act

def _read() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


HISTORY_CHECKS = {"check_repeat_pictures": ("led", "projects"), "check_full_price_pictures": ("led",), "check_inspector_redraws": ("projects",),
                  "check_test_attempts": ("projects",), "check_script_rewrites": ("projects",), "check_budget": ("led",),
                  "check_experiments": ("led",), "check_ai_efficiency": ("led",), "check_instructions": ("projects",)}
STATE_ARGS = {"check_stuck_batches": ("projects",), "check_stale_jobs": ("projects",)}
FIXED_KEEP_DAYS = 60


def _touched(d: dict) -> float:
    """When a video last had a script draft written or was created (what a fix can have changed)."""
    t = 0.0
    try:
        t = time.mktime(time.strptime(str(d.get("created_at")), "%Y-%m-%d %H:%M:%S"))
    except (ValueError, TypeError):
        pass
    return max([t] + [float(e.get("at", 0)) for e in (d.get("log") or []) if isinstance(e, dict)])


def _args(chk, led: List[dict], projects: List[dict], since: float = 0.0) -> tuple:
    """The data a check reads; with `since`, only what happened after that moment (after the creator's fix)."""
    if since:
        led = [e for e in led if e.get("at", 0) >= since]
        projects = [d for d in projects if _touched(d) >= since]
    pool = {"led": led, "projects": projects}
    return tuple(pool[k] for k in {**HISTORY_CHECKS, **STATE_ARGS}.get(chk.__name__, ()))


def audit() -> dict:
    """Run every check (free - local data only) and store the report."""
    led = _ledger()
    projects = _projects()
    from app.core import metrics
    metrics.save()                  # the UX evidence survives a restart
    fixed_at = _read().get("fixed_at") or {}
    found: List[dict] = []
    coverage = []
    for chk in CHECKS:
        try:
            got = chk(*_args(chk, led, projects))
            if chk.__name__ in HISTORY_CHECKS:
                # a problem the creator said they fixed counts only what happened AFTER the fix: it stays closed until it happens again
                got = [f for f in got if f["id"] not in fixed_at
                       or any(g["id"] == f["id"] for g in chk(*_args(chk, led, projects, since=fixed_at[f["id"]])))]
            found += got
            coverage.append({"check": chk.__name__.replace("check_", ""), "ok": True, "found": len(got)})
        except Exception as e:  # noqa: BLE001 - one broken check never hides the others
            log.warning("check %s failed: %s", chk.__name__, str(e)[:200])
            coverage.append({"check": chk.__name__.replace("check_", ""), "ok": False, "error": str(e)[:200]})
    found.sort(key=lambda f: (ORDER.get(f["severity"], 9), -(f.get("saving_usd_month") or 0)))
    for f in found:
        if f["severity"] == "high" and (f.get("fix") or {}).get("kind") == "code":
            try:
                emit_upgrade_proposal(f["area"], f"Review Doctor finding {f['id']}",
                                      "A high-severity finding requires code review; inspect the local Doctor report.",
                                      evidence=[{"finding": f["id"], "severity": f["severity"]}])
            except Exception as e:  # noqa: BLE001 - proposal storage must not break an audit
                log.warning("Upgrade proposal not recorded: %s", type(e).__name__)
    with _lock:
        old = _read()
        snoozed = {k: v for k, v in (old.get("snoozed") or {}).items() if v > time.time()}
        resolved = {k: v for k, v in (old.get("resolved") or {}).items() if v > time.time() - 8 * 86400}
        fixed_keep = {k: v for k, v in fixed_at.items() if v > time.time() - FIXED_KEEP_DAYS * 86400}
        report = {"at": time.time(), "fixed_at": fixed_keep, "findings": found, "snoozed": snoozed, "applied": old.get("applied", [])[-50:],
                  "declined": old.get("declined", []), "resolved": resolved, "coverage": coverage}
        _write(report)
    return report


def scan(auto: bool = True) -> Optional[str]:
    """Check everything, then apply the safe, reversible fixes by itself (when allowed). Returns what it fixed."""
    from app.studio import prefs
    r = audit()
    if not auto or not prefs.value("DOCTOR_AUTOFIX"):
        return None
    done = []
    snoozed, declined = r.get("snoozed") or {}, set(r.get("declined") or [])
    for f in r["findings"]:
        fix = f.get("fix") or {}
        if not fix.get("auto") or f["id"] in declined or snoozed.get(f["id"], 0) > time.time():
            continue
        try:
            apply(f["id"], by="doctor", recheck=False)
            done.append(f["title"])
        except Exception as e:  # noqa: BLE001 - one fix failing never stops the others
            log.warning("auto-fix %s failed: %s", f["id"], str(e)[:200])
    if done:
        audit()
        log.info("Studio Doctor fixed by itself: %s", "; ".join(done))
        return "Fixed by itself: " + "; ".join(done)
    return None


def report(max_age_h: float = EVERY_HOURS * 3) -> dict:
    r = _read()
    if not r.get("at") or time.time() - r["at"] > max_age_h * 3600:
        r = audit()
    snoozed = r.get("snoozed") or {}
    active = [f for f in r["findings"] if snoozed.get(f["id"], 0) <= time.time()]
    return {"at": r["at"], "findings": active, "snoozed": [f for f in r["findings"] if snoozed.get(f["id"], 0) > time.time()],
            "providers": provider_health.status(),
            "applied": r.get("applied", [])[-12:], "every_minutes": EVERY_MINUTES, "coverage": r.get("coverage", []),
            "summary": {k: sum(1 for f in active if f["severity"] == k) for k in ORDER},
            "saving_usd_month": round(sum(f.get("saving_usd_month") or 0 for f in active if f["severity"] != "good"), 2)}


def _find(fid: str) -> dict:
    for f in _read().get("findings", []):
        if f["id"] == fid:
            return f
    raise KeyError(fid)


def apply(fid: str, by: str = "you", recheck: bool = True) -> dict:
    """Apply a setting fix (validated like the Settings page) or a repair, record it (with the old values, for
    Undo), then check again."""
    from app.studio import prefs
    f = _find(fid)
    fix = f.get("fix") or {}
    entry = {"key": uuid.uuid4().hex[:12], "at": time.time(), "id": fid, "title": f["title"], "by": by,
             "changes": {}, "old": {}}
    if fix.get("kind") == "setting":
        entry["old"] = {k: prefs.value(k) for k in fix["changes"]}
        prefs.save(fix["changes"])
        entry["changes"] = fix["changes"]
    elif fix.get("kind") == "heal":
        entry["did"] = _heal(fix)
        entry["undoable"] = False
        if fix["action"] == "retire-tool":
            entry["restore_tool"] = fix["tool"]
    elif fix.get("kind") == "promote":
        from app.bhim import factory
        spec = factory.promote(fix["key"])
        entry["did"] = f"'{spec['name']}' is now a permanent agent ({spec['id']})"
    else:
        raise ValueError("This finding has no one-click fix - follow its steps or copy its brief for Claude Code.")
    with _lock:
        r = _read()
        r.setdefault("applied", []).append(entry)
        _write(r)
    return audit() if recheck else r


def recheck(fid: str) -> dict:
    """'I fixed it - check again': look at this problem again now. Problems that count history (old scripts, old spend) count only
    what happened after this moment, so a real fix clears them; a problem that is about the studio's current state is simply
    measured again. Fixed -> it is logged under Fixed and hidden (it comes back by itself if it happens again).
    Returns {"fixed": bool, "finding": the problem if it is still there, else None}."""
    r = _read()
    before = next((f for f in r.get("findings", []) if f["id"] == fid), None)
    if before is None:
        raise KeyError(fid)
    with _lock:
        r = _read()
        r.setdefault("fixed_at", {})[fid] = time.time()
        if fid.startswith("error-"):
            r.setdefault("resolved", {})[fid] = time.time()          # an error is closed the same way as 'Mark fixed'
        _write(r)
    after = audit()
    still = next((f for f in after["findings"] if f["id"] == fid), None)
    if still is None:
        with _lock:
            r = _read()
            r.setdefault("applied", []).append({"key": uuid.uuid4().hex[:12], "at": time.time(), "id": fid, "title": before["title"],
                                                "by": "you", "changes": {}, "old": {}, "undoable": False,
                                                "did": "Checked again: the problem is gone"})
            _write(r)
    return {"fixed": still is None, "finding": still}


def undo(key: str) -> dict:
    """Put a setting fix back (by its record key); a fix undone by the creator is never auto-applied again."""
    from app.studio import prefs
    with _lock:
        r = _read()
        e = next((x for x in r.get("applied", []) if x.get("key") == key), None)
        if not e or e.get("undone_at") or not (e.get("old") or e.get("restore_tool")):
            raise KeyError(key)
        if e.get("old"):
            prefs.save(dict(e["old"]))
        if e.get("restore_tool"):
            from app.bhim import tools
            tools.restore(e["restore_tool"])
        e["undone_at"] = time.time()
        r.setdefault("declined", [])
        if e["id"] not in r["declined"]:
            r["declined"].append(e["id"])
        _write(r)
    return audit()


def snooze(fid: str, days: int = SNOOZE_DAYS) -> None:
    with _lock:
        r = _read()
        r.setdefault("snoozed", {})[fid] = time.time() + (days * 86400 if days else 0)
        _write(r)


def resolve(fid: str) -> dict:
    """Mark an error fixed (its cause was fixed in the code): the card closes; a new occurrence reopens it."""
    if not fid.startswith("error-"):
        raise KeyError(fid)
    with _lock:
        r = _read()
        r.setdefault("resolved", {})[fid] = time.time()
        _write(r)
    return audit()


def start_background() -> None:
    """Every 20 minutes: a quiet background task (shown on Runs & queue while it works; kept there only when it
    fixed something). Runs alongside every other agent."""
    from app.studio import hub

    def loop():
        time.sleep(90)                      # let the studio start first
        while True:
            hub.start("doctor", title="Studio Doctor check", quiet=True)
            time.sleep(EVERY_MINUTES * 60)
    threading.Thread(target=loop, daemon=True, name="studio-doctor").start()
