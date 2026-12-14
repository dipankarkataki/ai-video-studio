"""Shot type, camera angle and place of each planned shot, and repetitive framing per scene (DQ.2).

The planner stores the three fields with the shot. Older plans don't have them, so they are read from the picture's
description where it says ("a wide shot…", "low angle…"). Counting only: nothing is changed and no AI is asked.
"""
import re
from collections import Counter

# the first pattern that matches wins, so the longer phrase comes before the shorter one inside it
_TYPES = (("extreme_close_up", r"extreme[ -]close[ -]?up|macro"), ("close_up", r"close[ -]?up"),
          ("wide", r"wide|establishing|long shot"), ("medium", r"medium|mid[ -]shot|waist[ -]up"))
_ANGLES = (("over_shoulder", r"over[ -]the[ -]shoulder"), ("pov", r"\bpov\b|point[ -]of[ -]view"),
           ("top_down", r"top[ -]down|bird'?s[ -]eye|overhead"), ("low", r"low[ -]angle"), ("high", r"high[ -]angle"),
           ("eye_level", r"eye[ -]level"))
FEW_SHOTS = 4           # a scene needs this many before one framing dominating it means anything
DOMINANT = 0.75


def _read(patterns, text: str):
    low = str(text or "").lower()
    return next((name for name, rx in patterns if re.search(rx, low)), None)


def shot_type(sh: dict):
    return sh.get("shot_type") or _read(_TYPES, sh.get("image_prompt_en"))


def angle(sh: dict):
    return sh.get("angle") or _read(_ANGLES, sh.get("image_prompt_en"))


def place(sh: dict) -> str:
    led = sh.get("ledger") or {}
    return (led.get("place") or {}).get("name") or sh.get("location") or led.get("location") or ""


def describe(sh: dict) -> str:
    parts = [(shot_type(sh) or "framing not said").replace("_", " "), (angle(sh) or "").replace("_", " "), place(sh)]
    return " · ".join(p for p in parts if p)


def check(d: dict) -> dict:
    """Per scene: how its shots are framed and where that repeats."""
    scenes, total, known = [], 0, 0
    for sc in (d.get("script") or {}).get("scenes", []):
        shots = sc.get("shots") or []
        if not shots:
            continue
        total += len(shots)
        keys = [(shot_type(s), angle(s), tuple(sorted(s.get("people_in_frame") or []))) for s in shots]
        types = Counter(k[0] for k in keys if k[0])
        known += sum(types.values())
        notes = []
        for a, b, ka, kb in zip(shots, shots[1:], keys, keys[1:], strict=False):
            if ka[0] and ka == kb:
                notes.append(f"Shots {a['id']} and {b['id']} are framed the same (same size, angle and people)")
        if len(shots) >= FEW_SHOTS and types:
            most, n = types.most_common(1)[0]
            if n / len(shots) >= DOMINANT:
                notes.append(f"{n} of {len(shots)} shots are {most.replace('_', ' ')}")
        scenes.append({"scene": sc["id"], "types": dict(types), "notes": notes,
                       "places": sorted({place(s) for s in shots if place(s)})})
    return {"shots": total, "known": known, "scenes": scenes}
