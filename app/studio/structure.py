"""Screenplay structure for long stories (DQ.1): three acts, timed turns, who carries the story, how much is dialogue.

The plan is worked out here (no AI call). It goes to the script writer in the call that writes the script (and to the
outline of a long video made in parts); the review call that already runs says which turns and arcs it found. Everything
countable is counted here, on the current draft. It only advises: you approve the script.
"""
from typing import List, Optional

from app.studio import dialogue, genres, storage

MIN_MINUTES = 10                       # shorter videos are carried by the beat sheet alone
ACTS = [("Act 1 · set-up", 0.0, 0.25), ("Act 2 · rising to the climax", 0.25, 0.6), ("Act 3 · cost and ending", 0.6, 1.0)]
# the climax sits where the beat sheet puts it, so the two plans never pull against each other
TURNS = [(0.08, "The event that starts the trouble"), (0.25, "The point of no return"), (0.54, "Climax confrontation"),
         (0.75, "The lowest point - what it costs"), (0.97, "Ending and final turn")]
DIALOGUE = (0.35, 0.70)                # share of spoken words that characters say
NARRATOR_STRETCH_S = 120               # narrator alone for longer than this is listed
MAIN_SHARE = 0.08                      # a character with this share of the characters' words carries an arc


def _is_story(genre: str) -> bool:
    g = genres.get(genre)
    return bool(g["fiction"] or g["id"] in ("devotional", "kids"))


def _whole(d: dict) -> tuple:
    """(minutes of the complete video, the slice of it this project is: 0..1)."""
    part = d.get("part_of")
    if part:
        try:
            main = storage.load(part["id"])
            return float(main["settings"]["duration_min"]), ((part["k"] - 1) / part["n"], part["k"] / part["n"])
        except (FileNotFoundError, KeyError):
            pass
    return float((d.get("settings") or {}).get("duration_min") or 0), (0.0, 1.0)


def _clock(minutes: float) -> str:
    s = int(round(minutes * 60))
    return f"{s // 60}:{s % 60:02}"


def plan(minutes: float, genre: str, window: tuple = (0.0, 1.0)) -> Optional[dict]:
    """The acts and turns of a story of this length, or the slice of them one part carries. None if it doesn't apply."""
    if minutes < MIN_MINUTES or not _is_story(genre):
        return None
    lo, hi = window
    acts = [{"name": n, "from": _clock(a * minutes), "to": _clock(b * minutes)} for n, a, b in ACTS if a < hi and b > lo]
    turns = [{"name": n, "at": _clock(t * minutes)} for t, n in TURNS if lo <= t < hi or (hi >= 1 and t >= lo)]
    return {"minutes": minutes, "from": _clock(lo * minutes), "to": _clock(hi * minutes), "whole": window == (0.0, 1.0),
            "acts": acts, "turns": turns, "dialogue": list(DIALOGUE)}


def for_project(d: dict) -> Optional[dict]:
    minutes, window = _whole(d)
    return plan(minutes, (d.get("settings") or {}).get("genre", ""), window)


def brief(p: Optional[dict]) -> str:
    """The instruction given with the script (or outline) call. "" when there is no plan."""
    if not p:
        return ""
    here = "" if p["whole"] else (f" This script is only {p['from']}-{p['to']} of the whole {p['minutes']:g}-minute story: "
                                  "write these acts and turns, not the others.")
    return ("SCREENPLAY STRUCTURE (times within the whole story)." + here + "\nActs: "
            + "; ".join(f"{a['name']} {a['from']}-{a['to']}" for a in p["acts"])
            + ("\nTurns: " + "; ".join(f"{t['name']} at about {t['at']}" for t in p["turns"]) if p["turns"] else "")
            + "\nGive each main character a want, a choice they pay for, and a change by the end. Characters' own dialogue "
              f"should be about {int(p['dialogue'][0] * 100)}-{int(p['dialogue'][1] * 100)}% of the spoken words; do not let "
              "the narrator carry long stretches alone.")


def check(d: dict, p: dict) -> dict:
    """What can be counted on the current draft."""
    script = d.get("script") or {}
    wpm = genres.get((d.get("settings") or {}).get("genre", ""))["wpm"]
    names = {c["id"]: c.get("name", c["id"]) for c in script.get("characters", [])}
    lines: List[tuple] = []          # (scene id, speaker, words)
    for sc in script.get("scenes", []):
        for b in dialogue.lines(sc):
            lines.append((sc.get("id"), b.get("speaker"), len(str(b.get("text_hi") or "").split())))
    total = sum(w for _, _, w in lines) or 1
    acted = [(s, who, w) for s, who, w in lines if who and who != dialogue.NARRATOR]
    share = sum(w for _, _, w in acted) / total
    notes: List[str] = []
    if share < p["dialogue"][0]:
        notes.append(f"Characters say {share:.0%} of the words; a drama usually needs {p['dialogue'][0]:.0%} or more")
    elif share > p["dialogue"][1]:
        notes.append(f"Characters say {share:.0%} of the words; above {p['dialogue'][1]:.0%} the story can lose its thread")

    run, first, longest, at = 0, None, 0, None
    for scene, who, words in lines + [(None, "end", 0)]:
        if who == dialogue.NARRATOR:
            run, first = run + words, first if run else scene
            continue
        if run > longest:
            longest, at = run, first
        run = 0
    if longest / wpm * 60 > NARRATOR_STRETCH_S:
        notes.append(f"The narrator speaks alone for about {_clock(longest / wpm)} from scene {at}")

    spoken: dict = {}
    done = 0
    for scene, who, words in lines:
        if who in names:
            row = spoken.setdefault(who, {"words": 0, "first": done / total, "last": done / total, "first_scene": scene,
                                          "last_scene": scene})
            row["words"] += words
            row["last"], row["last_scene"] = (done + words) / total, scene
        done += words
    acted_total = sum(r["words"] for r in spoken.values()) or 1
    arcs = []
    for who, row in sorted(spoken.items(), key=lambda x: -x[1]["words"]):
        main = row["words"] / acted_total >= MAIN_SHARE
        arcs.append({"name": names[who], "share": round(row["words"] / acted_total, 2), "first_scene": row["first_scene"],
                     "last_scene": row["last_scene"], "main": main})
        if main and p["whole"]:
            if row["last"] < 0.6:
                notes.append(f"{names[who]} does not speak after scene {row['last_scene']}, so their story has no ending")
            if row["first"] > 0.6:
                notes.append(f"{names[who]} first speaks in scene {row['first_scene']}, in the last act")
    return {"dialogue_share": round(share, 2), "characters": arcs, "notes": notes,
            "scenes": len(script.get("scenes", [])), "length": _clock(total / wpm)}


def view(d: dict) -> dict:
    p = for_project(d)
    if not p:
        return {"applies": False}
    if not (d.get("script") or {}).get("scenes"):
        return {"applies": True, "plan": p}
    review = d.get("review") or {}
    return {"applies": True, "plan": p, "check": check(d, p), "review": review.get("structure"),
            "review_is_current": review.get("version") == d.get("script_version")}
