"""What a video is likely to cost, before anything is spent (PE1.2).

READ-ONLY: nothing here calls an AI, writes a ledger line, holds money or changes a project or a setting.

- Token counts per kind of call come from your own ledger (10th / 50th / 90th percentile, from 5 calls up),
  otherwise from the assumptions in OPS. They are priced with the SAME prices the ledger uses (costs.price).
- minimum  = one successful take of everything still missing, no redo.
- expected = the typical call, pictures redrawn as often as in your finished videos.
- maximum  = every automatic retry plus one spare take of each picture and clip, at the high token counts.
  It does not include calls whose answer is lost (each try is counted in full by the ledger) or your own extra redos.
These are estimates. Google's bill is the truth.
"""
import os
import statistics
import time
from collections import defaultdict
from types import SimpleNamespace
from typing import Optional

from app.core import config, costs
from app.studio import genres, prefs, series, storage

SPARE_TAKES = 1            # per picture and per clip, in the maximum (approved decision)
MIN_SAMPLES = 5
LOW, TYPICAL, HIGH = 0, 1, 2
TTS_TOKENS_PER_SECOND = 25          # assumed: how many output tokens a second of speech is
VOICE_SPREAD = (0.85, 1.0, 1.25)    # a narrator may speak faster or slower than the genre's words per minute

# op: (label, tier, ledger steps it is learned from, assumed (tokens in, tokens out), the call's answer limit)
OPS = {
    "plan": ("Content plan", "main", ("content plan",), (4000, 1500), 32768),
    "safety": ("Content-rule check", "fast", (), (1500, 200), 2000),
    "research": ("Web research (search + facts)", "main", ("research",), (3000, 6000), 65536),
    "script": ("Script draft", "main", ("script",), (9000, 12000), 65536),
    "review": ("AI check of the script", "fast", ("script review",), (8000, 1500), 12000),
    "cast": ("Voices for the characters", "fast", (), (4000, 800), 6000),
    "shots": ("Shot planning", "main", ("test image",), (15000, 10000), 65536),
    "sound": ("Sound design", "fast", (), (5000, 2500), 16000),
    "voice_check": ("Voice checks and sound search, per scene", "fast", ("voice",), (2000, 200), 65536),
    "inspect": ("Picture inspector", "fast", ("images",), (1800, 250), 65536),
    "reword": ("Reword a blocked prompt", "fast", (), (800, 300), 8000),
    "picture": ("Picture", "image", ("images", "test image"), (1500, 1500), 0),
    "outline": ("Outline of a long video", "main", (), (3000, 2000), 8000),
    "metadata": ("YouTube title, description, tags", "main", ("finalize",), (5000, 2500), 32768),
    "read_text": ("Read the thumbnail title back", "main", (), (600, 40), 65536),
    "thumb_check": ("Thumbnail check", "fast", ("finalize",), (1500, 500), 65536),
}
JOBS = {"research": "Research", "script": "Script", "voice": "Voice recording", "pictures": "Pictures",
        "clips": "AI video clips", "publish": "Publish kit (after you approve)"}
EXCLUDED = [
    "Your own redos beyond one spare take per picture and clip: rejections and re-recordings, and more script "
    "revisions than usual",
    "Calls whose answer is lost: the ledger counts each try in full, so a bad network day can cost more than the maximum",
    "Instagram / WhatsApp images, shorts and extra title ideas (made only when you ask)",
    "The video assistant, BHIM chats and agents, channel analysis, story research, reference study, voice previews",
    "Any Google fee for web-search grounding (not recorded by the studio at all)",
    "Taxes, currency conversion and any difference between these prices and your Google bill",
]


def _model(tier: str) -> str:
    return {"main": config.GEMINI_TEXT_MODEL, "fast": config.GEMINI_FAST_MODEL, "image": config.GEMINI_IMAGE_MODEL,
            "voice": config.GEMINI_TTS_MODEL}[tier]


def _rate(tier: str) -> str:
    if tier == "fast":
        return "text_fast" if config.GEMINI_FAST_MODEL != config.GEMINI_TEXT_MODEL else "text"
    return "text" if tier == "main" else tier


def _quantiles(values: list) -> tuple:
    v = sorted(values)
    return tuple(v[min(len(v) - 1, int(len(v) * p))] for p in (0.1, 0.5, 0.9))


def _history() -> dict:
    """Token counts of finished calls in the ledger, by operation. Holds that are still open or uncertain are worst
    cases, not measurements, and a whole economy batch is not one picture: both are left out."""
    fast = config.GEMINI_FAST_MODEL
    seen = defaultdict(list)
    for e in costs.entries():
        if e.get("adjustment") or e.get("items") or e.get("outcome") not in (None, "charged"):
            continue
        tin, tout = e.get("in") or 0, e.get("out") or 0
        if not (tin or tout):
            continue
        step = e.get("step") or ""
        step = "images" if step.startswith("image ") else step
        kind = e.get("kind")
        tier = "image" if kind == "image" else "voice" if kind == "voice" else \
            "fast" if e.get("model") == fast or "flash" in str(e.get("model")) else "main"
        seen[(tier, step)].append((tin, tout, e.get("model")))
    out = {}
    for op, (_, tier, steps, _, _) in OPS.items():
        rows = [r for s in steps for r in seen.get((tier, s), [])]
        own = [r for r in rows if r[2] == _model(tier)]     # token counts differ between models: the current one first
        rows = own if len(own) >= MIN_SAMPLES else rows
        if len(rows) >= MIN_SAMPLES:
            out[op] = (_quantiles([r[0] for r in rows]), _quantiles([r[1] for r in rows]), len(rows))
    return out


class Prices:
    """What one call of each kind costs: low, typical, high - and the most the gate would hold for it."""

    def __init__(self):
        self.history = _history()

    def call(self, op: str, level: int) -> float:
        _, tier, _, assumed, _ = OPS[op]
        got = self.history.get(op)
        if got:
            tin, tout = got[0][level], got[1][level]
        else:
            factor = (0.6, 1.0, 1.8)[level]
            tin, tout = assumed[0] * factor, assumed[1] * factor
        return costs.price(_rate(tier), tin, tout)

    def calls(self, op: str, n: tuple) -> tuple:
        """n = how many calls (minimum, expected, maximum)."""
        return tuple(self.call(op, i) * n[i] for i in (LOW, TYPICAL, HIGH))

    def hold(self, op: str) -> float:
        _, tier, _, assumed, limit = OPS[op]
        got = self.history.get(op)
        tin = got[0][HIGH] if got else assumed[0] * 1.8
        cfg = SimpleNamespace(max_output_tokens=limit or None)
        return costs.price(_rate(tier), tin, 0) + costs.bound(_model(tier), "", cfg)[0]

    def voice(self, seconds: float, chars: int, level: int) -> float:
        return costs.price("voice", chars / 2, seconds * TTS_TOKENS_PER_SECOND * VOICE_SPREAD[level])


def _zero() -> list:
    return [0.0, 0.0, 0.0]


def _add(into: list, more) -> None:
    for i in range(3):
        into[i] += more[i]


def redraw_rate() -> float:
    """Drawing calls per picture in your finished videos (1.0 = never redrawn). Between 1 and 2."""
    calls = defaultdict(int)
    for e in costs.entries():
        step = e.get("step") or ""
        if e.get("kind") == "image" and not e.get("items") and not e.get("adjustment") \
                and (step == "images" or step.startswith("image ")):
            calls[e.get("project")] += 1
    ratios = []
    for slug, n in calls.items():
        try:
            d = storage.load(slug)
        except (FileNotFoundError, ValueError):
            continue
        shots = storage.all_shots(d)
        if shots and all(s.get("image_status") == "done" for s in shots):
            ratios.append(n / len(shots))
    return round(min(2.0, max(1.0, statistics.median(ratios))), 2) if ratios else 1.15


def script_calls() -> tuple:
    """(typical, maximum) main-model script calls per video. Typical is the median in your ledger (first draft,
    retries and your usual revisions); the maximum is twice that - long revision sessions are your own redos."""
    calls = defaultdict(int)
    fast = config.GEMINI_FAST_MODEL
    for e in costs.entries():
        if e.get("step") == "script" and e.get("kind") == "text" and e.get("model") != fast \
                and "flash" not in str(e.get("model")) and not e.get("adjustment") \
                and e.get("project") not in (None, "other"):
            calls[e["project"]] += 1
    if len(calls) < MIN_SAMPLES:
        return 1, 2
    mid = max(1, _quantiles(list(calls.values()))[TYPICAL])
    return mid, max(2, 2 * mid)


# ------------------------------------------------------------------ what the video is made of

def _scenes(d: dict, everything: bool, minutes: Optional[float]) -> tuple:
    """(scenes, characters, rough). Before there is a script the scenes are a guess from the target length."""
    g = genres.get((d.get("settings") or {}).get("genre"))
    sc = d.get("script")
    out = []
    if sc and sc.get("scenes"):
        from app.pipeline.jobs import shots_for
        start = 0.0
        for s in sc["scenes"]:
            text = s.get("narration_hi", "")
            seconds = float(s.get("scene_duration") or s.get("audio_duration") or s.get("est_seconds")
                            or len(text.split()) / g["wpm"] * 60)
            beats = [b for b in s.get("beats") or [] if b.get("kind") == "line"]
            shots = s.get("shots") or []
            if shots:
                todo_p = len(shots) if everything else sum(x.get("image_status") != "done" for x in shots)
                clips = [float(x.get("duration") or 0) for x in shots if everything or x.get("clip_status") != "done"]
            else:
                n, per = shots_for(seconds, d.get("settings") or {}, start)
                todo_p, clips = n, [per] * n
            out.append({"id": s.get("id"), "seconds": round(seconds, 1), "chars": len(text),
                        "lines": max(1, len(beats)), "tagged": sum(bool(b.get("emotion")) for b in beats),
                        "voice_done": bool(s.get("audio")) and not everything,
                        "pictures": todo_p, "clips": clips, "planned": bool(shots)})
            start += seconds
        return out, sc.get("characters") or [], False
    from app.pipeline.jobs import shots_for
    minutes = float(minutes or (d.get("settings") or {}).get("duration_min") or 5)
    n = max(1, round(minutes * 2.2))
    seconds = minutes * 60 / n
    for i in range(n):
        shots, per = shots_for(seconds, d.get("settings") or {}, i * seconds)
        out.append({"id": i + 1, "seconds": round(seconds, 1), "chars": int(seconds / 60 * g["wpm"] * 5), "lines": 2,
                    "tagged": 0, "voice_done": False, "pictures": shots, "clips": [per] * shots, "planned": False})
    return out, [{"id": f"c{i}"} for i in range(3)], True


def _video(d: dict, prices: Prices, rate: float, everything: bool = False, minutes: Optional[float] = None,
           new_characters: bool = True, drafts: Optional[tuple] = None) -> dict:
    """One video's estimate: per step (= one job for the job limit) and per scene. everything=True ignores what is
    already made (the whole production from scratch)."""
    settings = d.get("settings") or {}
    scenes, chars, rough = _scenes(d, everything, minutes)
    stage = d.get("stage")
    fresh = lambda done: everything or not done          # noqa: E731
    inspect_on = prefs.for_video(d, "INSPECT_PICTURES")
    stills = config.STILLS_MODE
    stages = {k: {"id": k, "label": v, "items": [], "cost": _zero(), "largest_hold": 0.0} for k, v in JOBS.items()}
    per_scene = {s["id"]: {"id": s["id"], "seconds": s["seconds"], "voice_lines": 0, "pictures": 0, "clips": 0,
                           "cost": _zero()} for s in scenes}

    def item(stage_id: str, label: str, units, cost, hold: float = 0.0):
        if not any(cost):
            return
        st = stages[stage_id]
        st["items"].append({"label": label, "units": units, "cost": list(cost)})
        _add(st["cost"], cost)
        st["largest_hold"] = max(st["largest_hold"], hold)

    def calls(stage_id: str, op: str, n: tuple):
        item(stage_id, OPS[op][0], n[TYPICAL], prices.calls(op, n), prices.hold(op))

    own_words = bool(settings.get("own_script"))
    wrote = bool(d.get("script"))
    if fresh(wrote or d.get("brief")):
        calls("research" if not own_words else "script", "plan", (1, 1, 1))
        calls("research" if not own_words else "script", "safety", (0, 0, 1))
    researched = d.get("research") or {}
    skipped = researched.get("skipped") or (not researched and (stage != "research" or own_words))
    if not skipped and fresh(researched.get("facts") or wrote):
        calls("research", "research", (2, 2, 3))
    if fresh(wrote):
        typical, high = drafts or script_calls()
        calls("script", "script", (1, typical, high))
        if prefs.for_video(d, "AUTO_SCRIPT_REVIEW"):
            calls("script", "review", (1, 1, 1))
    recorded = wrote and all(s.get("audio") for s in d["script"].get("scenes", []))
    if len(chars) > 0 and fresh(recorded or any(c.get("voice") for c in chars)):
        calls("voice", "cast", (1, 1, 1))

    # voice: each line once; at most once more for each (spoken delivery tag, or no audio came back)
    voice_total, lines = _zero(), 0
    for s in scenes:
        if s["voice_done"]:
            continue
        one = [prices.voice(s["seconds"], s["chars"], i) for i in (LOW, TYPICAL, HIGH)]
        take = (one[LOW], one[TYPICAL], one[HIGH] * 2)
        checks = prices.calls("voice_check", (0, 1, 2))
        row = per_scene[s["id"]]
        row["voice_lines"] = s["lines"]
        _add(row["cost"], [take[i] + checks[i] for i in (0, 1, 2)])
        _add(voice_total, take)
        lines += s["lines"]
    if lines:
        longest = max(s["chars"] / max(1, s["lines"]) for s in scenes if not s["voice_done"])
        hold = costs.bound(config.GEMINI_TTS_MODEL, "x" * int(longest), SimpleNamespace(max_output_tokens=None))[0]
        item("voice", "Voice lines", lines, voice_total, hold)
        n = sum(not s["voice_done"] for s in scenes)
        item("voice", OPS["voice_check"][0], n, prices.calls("voice_check", (0, n, 2 * n)), prices.hold("voice_check"))

    planned = wrote and all(s["planned"] for s in scenes)
    if fresh(planned):
        calls("pictures", "shots", (1, 1, 2))
        calls("pictures", "sound", (1, 1, 1))

    # pictures: minimum one draw; maximum = draw, reworded draw, different-framing redraw, inspector redraw, spare
    detail = settings.get("studio", {}).get("IMAGE_DETAIL", prefs.value("IMAGE_DETAIL"))
    sharp = 1.5 if detail == "all" else 1.0
    one = [prices.call("picture", i) * sharp for i in (LOW, TYPICAL, HIGH)]
    expressions = prefs.for_video(d, "EXPRESSION_SHEETS")
    sheets = sum(1 for c in chars if fresh(c.get("ref_image"))) if new_characters else 0
    if sheets:
        k = sheets * (2 if expressions else 1)
        item("pictures", "Character and expression sheets", k,
             (one[LOW] * k, one[TYPICAL] * k, one[HIGH] * k * (2 + SPARE_TAKES)), prices.hold("picture") * sharp)
    n_pictures = sum(s["pictures"] for s in scenes)
    economy = (config.ECONOMY_BATCHES and (settings.get("image_mode") or prefs.value("IMAGE_MODE_DEFAULT")) == "economy"
               and n_pictures >= 3)
    half = 0.5 if economy else 1.0
    max_draws, max_checks = 4 + SPARE_TAKES, (2 + SPARE_TAKES) if inspect_on else 0
    checks = prices.calls("inspect", (1, 1, max_checks) if inspect_on else (0, 0, 0))
    each = (one[LOW] * half + checks[LOW],
            one[TYPICAL] * (half + rate - 1) + checks[TYPICAL] * rate,
            one[HIGH] * (half + max_draws - 1) + checks[HIGH] + prices.call("reword", HIGH))
    for s in scenes:
        if not s["pictures"]:
            continue
        row = per_scene[s["id"]]
        row["pictures"] = s["pictures"]
        _add(row["cost"], [x * s["pictures"] for x in each])
    if n_pictures:
        batch_hold = n_pictures * prices.hold("picture") * sharp * 0.5 if economy else 0.0
        item("pictures", "Pictures with inspection" + (" (first draw at half price, economy)" if economy else ""),
             n_pictures, [x * n_pictures for x in each], max(prices.hold("picture") * sharp, batch_hold))

    n_clips, clip_price = 0, 0.0
    if not stills:
        p = config.VEO_PRICE_PER_SECOND
        total = _zero()
        for s in scenes:
            if not s["clips"]:
                continue
            base = sum(s["clips"]) * p
            cost = (base, base, base * (1 + SPARE_TAKES))
            row = per_scene[s["id"]]
            row["clips"] = len(s["clips"])
            _add(row["cost"], cost)
            _add(total, cost)
            n_clips += len(s["clips"])
            clip_price = max(clip_price, max(s["clips"]) * p)
        if n_clips:
            item("clips", "AI video clips", n_clips, total, clip_price)

    if fresh(stage == "done"):
        calls("publish", "metadata", (1, 1, 1))
        thumbs = (one[LOW] * 2, one[TYPICAL] * 2, one[HIGH] * (2 + 7))   # thumbnail + title; retries and one redraw
        item("publish", "Thumbnail and title picture", 2, thumbs, prices.hold("picture"))
        calls("publish", "read_text", (1, 1, 6))
        calls("publish", "thumb_check", (1, 1, 2))

    out_stages = [s for s in stages.values() if s["items"]]
    total = _zero()
    for s in out_stages:
        _add(total, s["cost"])
    return {"stages": out_stages, "scenes": [r for r in per_scene.values() if any(r["cost"])], "cost": total,
            "rough": rough, "pictures": n_pictures, "clips": n_clips, "voice_lines": lines}


# ------------------------------------------------------------------ actual spending (the ledger, not estimates)

def spent(slugs: list) -> dict:
    """What the ledger already counts for these projects: settled prices, and holds with no known outcome."""
    want = set(slugs)
    charged = uncertain = 0.0
    for e in costs.entries():
        if e.get("project") not in want or e.get("request_id"):
            continue
        if e.get("outcome") in ("reserved", "uncertain", "batch-open"):
            uncertain += e.get("usd", 0.0)
        else:
            charged += e.get("usd", 0.0)
    for slug in want:
        for r in costs.video_requests(slug).values():
            unsure = r.get("outcome") in ("submitted", "unknown") or (
                r.get("outcome") == "confirmed_failure" and r.get("may_have_charged"))
            if unsure:
                uncertain += r.get("counted_usd", 0.0)
            else:
                charged += r.get("counted_usd", 0.0)
    return {"charged": charged, "uncertain": uncertain, "total": charged + uncertain}


# ------------------------------------------------------------------ limits

def limits(stages: list, remaining: list) -> dict:
    """How the settings bear on this estimate. A limit is compared with what the gate compares: what is already
    counted plus the hold of the next call (the worst case of that one call, released to the real price after it)."""
    on = bool(prefs.value("BUDGET_STOP"))
    job = float(prefs.value("MAX_JOB_USD") or 0)
    month = prefs.budget()
    used = costs.month_total()
    steps = []
    for s in stages:
        if not job:
            break
        need = s["largest_hold"]
        verdict = "fits"
        if s["cost"][TYPICAL] > job or need > job:
            verdict = "expected to pass the job limit"
        elif s["cost"][HIGH] + need > job:
            verdict = "may pass the job limit"
        row = {"id": s["id"], "label": s["label"], "expected": s["cost"][TYPICAL], "maximum": s["cost"][HIGH],
               "largest_hold": need, "verdict": verdict}
        if s["id"] == "clips" and verdict != "fits" and s["items"]:
            clips = s["items"][0]["units"]
            row["clips_before_pause"] = int(job // (s["cost"][LOW] / clips)) if s["cost"][LOW] else clips
        steps.append(row)
    room = month - used if month else None
    verdict = "no monthly budget"
    if month:
        biggest = max([s["largest_hold"] for s in stages] or [0.0])
        verdict = ("already passed" if used >= month else "expected to pass it" if remaining[TYPICAL] > room
                   else "may pass it" if remaining[HIGH] + biggest > room else "fits")
    return {"enforced": on, "job_limit": job, "steps": steps,
            "month": {"budget": month or None, "counted": used, "room": room, "verdict": verdict},
            "note": ("These limits stop paid work." if on else
                     "'Stop at the budget' is off: these limits only warn here; nothing is stopped by them.")}


# ------------------------------------------------------------------ the whole answer

def _assumptions(prices: Prices, rate: float) -> list:
    typical, high = script_calls()
    out = [f"Pictures are redrawn {rate}× on average (your finished videos)",
           f"A script takes {typical} main-model call(s), at most {high} in the maximum (typical from your ledger, maximum twice that)",
           f"Speech is priced at {TTS_TOKENS_PER_SECOND} output tokens per second (assumed)",
           "Economy batch pictures cost half (assumed, as the ledger records them)",
           "One price per kind of model: the settings have one for the main text model, not one per model"]
    env = [k for k in ("PRICE_TEXT_INPUT", "PRICE_FAST_INPUT", "PRICE_IMAGE_INPUT", "PRICE_TTS_INPUT") if os.environ.get(k)]
    saved = prefs.saved()
    if not env and not any(k in saved for k in ("PRICE_TEXT", "PRICE_FAST", "PRICE_IMAGE", "PRICE_VOICE")):
        out.append("Token prices are the studio's built-in defaults - not checked against Google's price list")
    if not config.STILLS_MODE:
        out.append(f"AI video: ${config.VEO_PRICE_PER_SECOND}/second for every model and resolution - check Google's price")
    assumed = [OPS[k][0] for k in OPS if k not in prices.history]
    if assumed:
        out.append("No history yet, so token counts are assumed for: " + ", ".join(assumed))
    return out


def _round(x):
    if isinstance(x, float):
        return round(x, 4)
    if isinstance(x, dict):
        return {k: _round(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_round(v) for v in x]
    return x


def estimate(slug: str) -> dict:
    """The estimate for a video, or for a long video all its parts. Reads only."""
    d = storage.load(slug)
    prices, rate = Prices(), redraw_rate()
    slugs = [slug]
    parts_out = []
    if d.get("kind") == "series":
        info = d.get("series") or {}
        rows = info.get("parts") or []
        minutes = float((d.get("settings") or {}).get("duration_min") or 0) / max(1, len(rows)) or None
        videos = []
        for i, p in enumerate(rows):
            child = None
            if p.get("slug"):
                try:
                    child = storage.load(p["slug"])
                    slugs.append(p["slug"])
                except FileNotFoundError:
                    pass
            data = child or {"settings": d.get("settings"), "stage": "research" if info.get("research") else "script"}
            left = _video(data, prices, rate, minutes=minutes, new_characters=i == 0)
            for s in left["stages"]:
                s["label"] = f"Part {p.get('k')} · {s['label']}"          # each part's step is its own job
            whole = _video(data, prices, rate, everything=True, minutes=minutes, new_characters=i == 0)
            videos.append((left, whole))
            parts_out.append({"k": p.get("k"), "slug": p.get("slug"), "remaining": left["cost"], "whole": whole["cost"],
                              "rough": left["rough"]})
        left, whole = _zero(), _zero()
        for a, b in videos:
            _add(left, a["cost"])
            _add(whole, b["cost"])
        stages = [s for a, _ in videos for s in a["stages"]]
        scenes, counts = [], {k: sum(a[k] for a, _ in videos) for k in ("pictures", "clips", "voice_lines")}
        rough = any(a["rough"] for a, _ in videos)
    else:
        first = not d.get("part_of") or d["part_of"].get("k") == 1
        a = _video(d, prices, rate, new_characters=first)
        b = _video(d, prices, rate, everything=True, new_characters=first)
        left, whole, stages, scenes, rough = a["cost"], b["cost"], a["stages"], a["scenes"], a["rough"]
        counts = {k: a[k] for k in ("pictures", "clips", "voice_lines")}
    so_far = spent(slugs)
    units = {
        "picture": {"label": "Picture (one draw)", "cost": [prices.call("picture", i) for i in (0, 1, 2)]},
        "voice_line": {"label": "Voice line (8 seconds)", "cost": [prices.voice(8, 120, i) for i in (0, 1, 2)]},
        "scene": {"label": "Scene still to make (average)",
                  "cost": [sum(s["cost"][i] for s in scenes) / len(scenes) for i in (0, 1, 2)] if scenes else None},
    }
    if not config.STILLS_MODE:
        units["clip"] = {"label": "AI clip (8 seconds)", "cost": [8 * config.VEO_PRICE_PER_SECOND] * 3}
    return _round({
        "slug": slug, "at": time.time(), "rough": rough, "mode": "stills" if config.STILLS_MODE else "ai",
        "remaining": left, "from_scratch": whole,
        "spent": so_far, "projected_total": [so_far["total"] + x for x in left],
        "largest_hold": max([s["largest_hold"] for s in stages] or [0.0]),
        "stages": stages if d.get("kind") != "series" else [], "scenes": scenes, "parts": parts_out, "counts": counts,
        "units": units, "limits": limits(stages, left), "assumptions": _assumptions(prices, rate),
        "excluded": EXCLUDED,
        "basis": {OPS[k][0]: f"{v[2]} calls in your ledger" for k, v in prices.history.items()},
    })


def new_video(minutes: float, genre: str, research: bool) -> dict:
    """A rough estimate for a video that doesn't exist yet (the New video page). Reads only; nothing is created."""
    prices, rate = Prices(), redraw_rate()
    minutes = float(minutes)
    parts = series.parts_needed(minutes) if minutes > config.VIDEO_TARGET_MIN else 1
    d = {"settings": {"duration_min": minutes / parts, "genre": genres.normalize(genre) or genres.DEFAULT_GENRE},
         "stage": "research" if research else "script"}
    videos = [_video(d, prices, rate, everything=True, minutes=minutes / parts, new_characters=i == 0)
              for i in range(parts)]
    total, by_step = _zero(), {}
    for v in videos:
        _add(total, v["cost"])
        for s in v["stages"]:
            row = by_step.setdefault(s["id"], {"label": s["label"], "cost": _zero()})
            _add(row["cost"], s["cost"])
    hold = max([s["largest_hold"] for v in videos for s in v["stages"]] or [0.0])
    outline = list(prices.calls("outline", (1, 1, 1))) if parts > 1 else None
    if outline:
        _add(total, outline)
        hold = max(hold, prices.hold("outline"))
    first = "research" if research else "script"
    return _round({
        "parts": parts, "remaining": total, "steps": list(by_step.values()), "outline": outline,
        "outline_hold": prices.hold("outline") if outline else 0.0,
        "first_step": next(([s["label"], s["cost"]] for s in videos[0]["stages"] if s["id"] == first), None),
        "planning": prices.call("plan", TYPICAL),        # "Let BHIM plan it": paid before any video exists
        "largest_hold": hold, "enforced": bool(prefs.value("BUDGET_STOP")),
        "assumptions": _assumptions(prices, rate),
    })
