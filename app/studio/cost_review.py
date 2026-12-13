"""What each video really cost, why, what to keep and avoid - and a one-click fix that teaches the agents.

All numbers come from the spend ledger (estimates from your price settings; Google's bill is the truth) and from the
video's own files. Nothing here calls an AI, so reading it costs nothing.

- overview(): the cost of every video (a long video's parts are added to it), the total, and the per-minute average.
- review(slug): one video - where the money went by step, what it paid for that it did not need (pictures drawn
  twice, extra script drafts, rejected pictures, many test pictures), what saved money (half-price drawing, pictures
  reused from memory), and the fix plan.
- apply(slug) / undo(slug): the fix turns this video's real numbers into permanent playbook rules, which every script,
  storyboard, picture and title step reads. Undo removes exactly the rules it added.
"""
import re
import time
from collections import Counter, defaultdict
from typing import Dict, List, Optional

from app.core import costs
from app.studio import growth, playbook, storage

STEP_LABELS = (("research", "Research"), ("content plan", "Content plan"), ("script", "Script"), ("voice", "Voice recording"),
               ("test image", "Test picture"), ("images", "Pictures"), ("clips", "AI video clips"), ("assemble", "Putting the video together"),
               ("publish", "YouTube kit and thumbnails"), ("final", "YouTube kit and thumbnails"), ("titles", "Titles"),
               ("assistant", "Video assistant"), ("shorts", "Shorts"))
_ledger_cache: Dict[str, object] = {"sig": None, "data": None}


def label(step: str) -> str:
    s = (step or "").lower()
    return next((lab for key, lab in STEP_LABELS if key in s), step or "Other")


# ------------------------------------------------------------------ the ledger, read once per change

def _sig():
    d = costs.DIR
    if not d.exists():
        return (str(d), ())
    return (str(d), tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in sorted(d.glob("*.jsonl"))))


def _blank() -> dict:
    return {"usd": 0.0, "calls": 0, "by_step": defaultdict(float), "by_kind": defaultdict(float), "images": 0, "image_usd": 0.0,
            "full_images": 0, "full_image_usd": 0.0, "batch_images": 0, "test_images": 0, "test_usd": 0.0, "voice_usd": 0.0}


def totals() -> Dict[str, dict]:
    """{project slug: sums} from the whole ledger (cached until the ledger changes)."""
    sig = _sig()
    if _ledger_cache["sig"] == sig and _ledger_cache["data"] is not None:
        return _ledger_cache["data"]
    out: Dict[str, dict] = defaultdict(_blank)
    for e in costs.entries():
        t = out[e.get("project") or "other"]
        usd = e.get("usd", 0.0)
        t["usd"] += usd
        t["by_step"][e.get("step") or "other"] += usd
        t["by_kind"][e.get("kind") or "text"] += usd
        if e.get("adjustment"):        # a follow-up line on a video request is money, not another call
            continue
        t["calls"] += 1
        if e.get("kind") == "image":
            t["images"] += 1
            t["image_usd"] += usd
            if "batch" in (e.get("note") or ""):
                t["batch_images"] += 1
            elif str(e.get("step", "")).startswith("test"):
                t["test_images"] += 1
                t["test_usd"] += usd
            else:
                t["full_images"] += 1
                t["full_image_usd"] += usd
        elif e.get("kind") == "voice":
            t["voice_usd"] += usd
    _ledger_cache["sig"], _ledger_cache["data"] = sig, out
    return out


def family(d: dict) -> List[str]:
    """A video's slug and, for a long video, the slugs of its parts (their cost belongs to it)."""
    return [d["slug"]] + [p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug")]


def _sum(slugs: List[str]) -> dict:
    tot = totals()
    s = _blank()
    for slug in slugs:
        t = tot.get(slug)
        if not t:
            continue
        for k in ("usd", "calls", "images", "image_usd", "full_images", "full_image_usd", "batch_images", "test_images",
                  "test_usd", "voice_usd"):
            s[k] += t[k]
        for k, v in t["by_step"].items():
            s["by_step"][k] += v
        for k, v in t["by_kind"].items():
            s["by_kind"][k] += v
    return s


def _minutes(d: dict) -> float:
    secs = float((d.get("final") or {}).get("duration") or 0)
    if not secs:
        for p in (d.get("series") or {}).get("parts", []):
            if p.get("slug"):
                try:
                    secs += float((storage.load(p["slug"]).get("final") or {}).get("duration") or 0)
                except (FileNotFoundError, ValueError):
                    pass
    return round(secs / 60, 2)


def brief(d: dict) -> dict:
    """The cost of one video, in one line: {usd, calls, minutes, per_minute}."""
    s = _sum(family(d))
    m = _minutes(d)
    return {"usd": round(s["usd"], 4), "calls": s["calls"], "minutes": m, "per_minute": round(s["usd"] / m, 3) if m else None}


def overview() -> dict:
    """The cost of all videos: the total, the average, the per-minute average of finished videos, and spend not tied to a video."""
    tot = totals()
    video_slugs = set()
    finished_usd = finished_min = 0.0
    finished = n_videos = 0
    for p in storage.list_projects():
        if p.get("part_of"):
            continue
        try:
            d = storage.load(p["slug"])
        except (FileNotFoundError, ValueError):
            continue
        video_slugs.update(family(d))
        n_videos += any(x in tot for x in family(d))
        if d.get("stage") == "done":
            b = brief(d)
            if b["minutes"]:
                finished += 1
                finished_usd += b["usd"]
                finished_min += b["minutes"]
    deleted = [s for s in tot if s not in video_slugs and not s.startswith(("bhim:", "other"))]
    on_videos = sum(tot[s]["usd"] for s in video_slugs if s in tot)
    other = sum(t["usd"] for s, t in tot.items() if s not in video_slugs)
    return {"videos_usd": round(on_videos, 2), "videos": n_videos, "finished": finished,
            "per_finished_minute": round(finished_usd / finished_min, 3) if finished_min else None,
            "per_finished_video": round(finished_usd / finished, 2) if finished else None,
            "other_usd": round(other, 2), "deleted_videos_usd": round(sum(tot[s]["usd"] for s in deleted), 2)}


# ------------------------------------------------------------------ one video: why it cost this much

def _kind_of_fix(text: str) -> str:
    t = (text or "").lower()
    for k in ("wrong people count", "duplicate person", "character mismatch", "out of place", "text in image", "anatomy",
              "wrong subject", "too similar"):
        if t.startswith(k):
            return k
    return "other"


def _facts(d: dict, s: dict) -> dict:
    """What happened in this video that cost money twice, counted from its own files."""
    shots = storage.all_shots(d) if d.get("script") else []
    done = [x for x in shots if x.get("image_status") == "done"]
    redrawn = [x for x in done if (x.get("qa") or {}).get("auto_fixed")]
    kinds = Counter(_kind_of_fix(x["qa"]["auto_fixed"]) for x in redrawn)
    avg_pic = s["image_usd"] / s["images"] if s["images"] else 0.0
    rejected = sum(1 for e in d.get("log", []) if re.search(r"rejected", e.get("event", ""), re.I))
    drafts = int(d.get("script_version") or 0)
    script_usd = sum(v for k, v in s["by_step"].items() if "script" in k.lower())
    try:
        from app.ai import picture_memory
        saved = picture_memory.savings_for(family(d))
    except Exception:  # noqa: BLE001 - the memory is a bonus
        saved = {"reuses": 0, "saved_usd": 0.0}
    return {"shots": len(shots), "pictures_done": len(done), "redrawn": len(redrawn), "redraw_kinds": kinds,
            "avg_picture": avg_pic, "rejected": rejected, "drafts": drafts, "script_usd": script_usd,
            "reused": saved["reuses"], "reused_usd": saved["saved_usd"], "chars": len((d.get("script") or {}).get("characters", []))}


def _tips(d: dict, s: dict, f: dict, avg_per_min: Optional[float], per_min: Optional[float]) -> List[dict]:
    tips: List[dict] = []

    def add(kind, title, detail, usd=0.0, fix=False):
        tips.append({"kind": kind, "title": title, "detail": detail, "usd": round(usd, 2), "fix": fix})
    if f["redrawn"]:
        usd = f["redrawn"] * f["avg_picture"]
        top = f["redraw_kinds"].most_common(2)
        add("avoid", f"{f['redrawn']} of {f['pictures_done']} pictures were drawn twice",
            "The inspector found a problem and a second picture was paid for. Most often: "
            + ", ".join(f"{k} ({n})" for k, n in top) + ". Exact shot descriptions prevent it.", usd, fix=f["redrawn"] >= 3)
    if f["drafts"] >= 3:
        usd = f["script_usd"] * (f["drafts"] - 1) / f["drafts"]
        add("avoid", f"The script took {f['drafts']} drafts",
            "Every draft is a full paid script. Changing a few words in the editor is free; asking for a whole new draft is not.",
            usd, fix=True)
    if f["rejected"] >= 3:
        add("avoid", f"{f['rejected']} pictures or drafts were rejected and made again",
            "Each rejection throws away a paid picture. Redraw only the single pictures you dislike, with a clear note.",
            f["rejected"] * f["avg_picture"])
    if s["test_images"] > 2:
        add("avoid", f"The test picture was drawn {s['test_images']} times",
            "The test picture sets the look of the whole video, so a few tries are worth it, but each one is a full-price picture.",
            s["test_usd"] * (s["test_images"] - 2) / s["test_images"], fix=s["test_images"] >= 4)
    if s["full_images"] >= 6 and s["full_image_usd"] >= 0.5:
        add("info", f"{s['full_images']} pictures were drawn at full price",
            "Economy draws the very same pictures at half price; it only takes longer. Your choice at the test picture.",
            s["full_image_usd"] / 2)
    if s["batch_images"]:
        saved = s["batch_images"] * f["avg_picture"] if f["avg_picture"] else 0
        add("keep", f"{s['batch_images']} pictures were drawn at half price (Economy)",
            "Same pictures, half the price. Keep using Economy for videos that are not needed within the hour.", saved)
    if f["reused"]:
        add("keep", f"{f['reused']} pictures were reused from memory for free",
            "A picture asked for again with the same description costs nothing. Edit lines instead of re-running steps to keep this.",
            f["reused_usd"])
    if not f["redrawn"] and f["pictures_done"] >= 8:
        add("keep", "No picture needed a redraw", "The shot descriptions were right the first time. Keep this style of description.")
    if f["drafts"] == 1:
        add("keep", "The script was right in one draft", "The plan, length target and review did their job.")
    if per_min and avg_per_min and per_min > avg_per_min * 1.25:
        add("avoid", f"${per_min:.2f} per minute is {int((per_min / avg_per_min - 1) * 100)}% above your average (${avg_per_min:.2f})",
            "Compare the steps below with a cheaper video of yours to see which one grew.")
    elif per_min and avg_per_min and per_min < avg_per_min * 0.8:
        add("keep", f"${per_min:.2f} per minute is below your average (${avg_per_min:.2f})", "Whatever you did differently here works.")
    order = {"avoid": 0, "keep": 1, "info": 2}
    return sorted(tips, key=lambda t: (order[t["kind"]], -t["usd"]))


def _plan(d: dict, s: dict, f: dict) -> List[dict]:
    """The rules the fix would add, from this video's real numbers: [{area, rule, evidence}]."""
    title = (d.get("script") or {}).get("title_en") or d.get("topic") or d["slug"]
    rules = []
    if f["redrawn"] >= 3 and f["pictures_done"] and f["redrawn"] / f["pictures_done"] >= 0.12:
        kinds = [k for k, _ in f["redraw_kinds"].most_common(2) if k != "other"]
        how = " ".join(growth.INSPECTOR_RULES.get(k.replace(" ", "_"), "") for k in kinds).strip()
        rules.append({"area": "visuals", "rule": ("Draw each picture right the first time - every redraw is a second full-price picture. "
                                                  + (f"Most redraws were: {', '.join(kinds)}. {how}" if kinds else
                                                     "Describe the people, place and light of every shot exactly.")).strip()[:380],
                      "evidence": f"'{title}': {f['redrawn']} of {f['pictures_done']} pictures redrawn (about ${f['redrawn'] * f['avg_picture']:.2f})"})
    if f["drafts"] >= 3:
        rules.append({"area": "length", "rule": ("Get the script right in one draft: hit the length target (plan by scenes of about 55 words), "
                                                  "follow the content plan's structure and keep the hook in the first 5 seconds - "
                                                  "each extra draft is a full paid script.")[:380],
                      "evidence": f"'{title}': {f['drafts']} drafts (about ${f['script_usd'] * (f['drafts'] - 1) / f['drafts']:.2f} extra)"})
    if s["test_images"] >= 4:
        rules.append({"area": "visuals", "rule": ("Make the style bible concrete enough that the first test picture sets the look: name the "
                                                  "medium, the colour palette, the light and the level of detail.")[:380],
                      "evidence": f"'{title}': the test picture was drawn {s['test_images']} times (about ${s['test_usd']:.2f})"})
    return rules[:3]


def review(slug: str) -> dict:
    d = storage.load(slug)
    s = _sum(family(d))
    f = _facts(d, s)
    ov = overview()
    b = brief(d)
    total = s["usd"] or 1e-9
    steps = sorted(((k, v) for k, v in s["by_step"].items()), key=lambda x: -x[1])
    merged: Dict[str, float] = defaultdict(float)
    for k, v in steps:
        merged[label(k)] += v
    rows = [{"label": k, "usd": round(v, 3), "share": round(v / total, 3)} for k, v in sorted(merged.items(), key=lambda x: -x[1])]
    plan = _plan(d, s, f)
    return {"slug": slug, "title": (d.get("final") or {}).get("youtube", {}).get("title") or (d.get("script") or {}).get("title_hi") or d.get("topic"),
            **b, "by_kind": {k: round(v, 3) for k, v in s["by_kind"].items()}, "steps": rows,
            "tips": _tips(d, s, f, ov["per_finished_minute"], b["per_minute"]),
            "facts": {"pictures": f["pictures_done"], "pictures_paid": s["images"], "redrawn": f["redrawn"], "drafts": f["drafts"],
                      "rejected": f["rejected"], "test_pictures": s["test_images"]},
            "fix": {"plan": plan, "applied": d.get("cost_fix"), "can_apply": bool(plan) and not d.get("cost_fix")},
            "estimate_note": "Estimates from your price settings; Google's bill is the truth."}


# ------------------------------------------------------------------ the one-click fix

def apply(slug: str) -> dict:
    """Turn this video's real numbers into permanent playbook rules (read by every script, storyboard, picture and title step)."""
    d = storage.load(slug)
    if d.get("cost_fix"):
        raise ValueError("This video's fix is already applied. Undo it first to apply again.")
    plan = _plan(d, _sum(family(d)), _facts(d, _sum(family(d))))
    if not plan:
        raise ValueError("Nothing in this video's cost needs a fix.")
    cid = (d.get("settings") or {}).get("channel_id") or None
    added = []
    for r in plan:
        item = playbook.add(cid, r["area"], r["rule"], r["evidence"], confidence=0.7, source="fix")
        added.append({"id": item["id"], "area": r["area"], "rule": r["rule"]})
    rec = {"at": time.time(), "channel": cid, "rules": added}
    storage.update(slug, lambda x: x.__setitem__("cost_fix", rec))
    storage.log(slug, f"Cost fix applied: {len(added)} rule(s) added for the agents")
    return rec


def undo(slug: str) -> dict:
    d = storage.load(slug)
    rec = d.get("cost_fix")
    if not rec:
        raise ValueError("No cost fix is applied to this video.")
    for r in rec["rules"]:
        try:
            playbook.remove(rec.get("channel"), r["id"])
        except Exception:  # noqa: BLE001 - already gone
            pass

    def drop(x):                      # storage.update keeps what the function returns, so return nothing
        x.pop("cost_fix", None)
    storage.update(slug, drop)
    storage.log(slug, "Cost fix undone: its rules were removed")
    return {"removed": len(rec["rules"])}
