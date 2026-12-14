"""The continuity report (PE3.3): what differs, by shot, for each character and place.

Read-only. It is worked out from what the video already holds - the picture inspector's findings on each shot, the
scenes' continuity ledgers and the earlier episodes or parts - so it costs nothing, is stored nowhere and never changes
a picture.
"""
import re
from typing import List, Optional

from app.studio import framing, storage

KINDS = {"character_mismatch": "A character does not look like their sheet", "duplicate_person": "A character appears twice",
         "wrong_people_count": "A main character is missing or doubled", "out_of_place": "Something does not belong in the place"}
EARLIER = 6         # how many earlier episodes or parts are compared


def _same(a: str, b: str) -> bool:
    """Wording compared loosely: case, punctuation and articles don't make two outfits different."""
    def words(t):
        return [w for w in re.findall(r"\w+", str(t or "").casefold()) if w not in ("a", "an", "the")]
    return words(a) == words(b)


def _problems(qa: dict) -> List[dict]:
    """The inspector's findings on a shot's current picture. Older records kept them as one line of text."""
    if "problems" in qa:
        return qa["problems"]
    out = []
    for part in str(qa.get("fix") or "").split("; "):
        kind, _, detail = part.partition(": ")
        if kind.replace(" ", "_") in KINDS:
            out.append({"kind": kind.replace(" ", "_"), "detail": detail})
    return out if qa.get("ok") is False else []


def _checked(shot: dict) -> bool:
    qa = shot.get("qa") or {}
    return shot.get("image_status") == "done" and qa.get("checked", "ok" in qa and "reused_from" not in qa)


def _outfits(d: dict) -> List[tuple]:
    """(character id, scene id, shot id, ledger wardrobe entry) once per character and scene."""
    out, seen = [], set()
    for sc in (d.get("script") or {}).get("scenes", []):
        for sh in sc.get("shots") or []:
            for w in (sh.get("ledger") or {}).get("wardrobe") or []:
                key = (w.get("character"), sc["id"])
                if w.get("outfit") and key not in seen:
                    seen.add(key)
                    out.append((w.get("character"), sc["id"], sh["id"], w))
    return out


def _earlier(d: dict) -> List[dict]:
    """The videos this one continues, nearest first: earlier parts of a long video, else earlier episodes."""
    out, seen = [], {d.get("slug")}
    part = d.get("part_of")
    if part:
        try:
            parts = (storage.load(part["id"]).get("series") or {}).get("parts", [])
        except FileNotFoundError:
            parts = []
        slugs = [p["slug"] for p in sorted(parts, key=lambda p: -p["k"]) if p["k"] < part["k"] and p.get("slug")]
    else:
        slugs = [(d.get("episode") or {}).get("prev")]
    while slugs and len(out) < EARLIER:
        slug = slugs.pop(0)
        if not slug or slug in seen:
            continue
        seen.add(slug)
        try:
            p = storage.load(slug)
        except (FileNotFoundError, ValueError):
            continue
        out.append(p)
        if not part:
            slugs.append((p.get("episode") or {}).get("prev"))
    return out


def report(d: dict) -> dict:
    scenes = (d.get("script") or {}).get("scenes", [])
    chars = {c["id"]: c.get("name", c["id"]) for c in (d.get("script") or {}).get("characters", [])}
    by_name = {n.casefold(): i for i, n in chars.items()}
    people = {i: {"id": i, "name": n, "shots": 0, "mismatches": 0} for i, n in chars.items()}
    places: dict = {}
    findings: List[dict] = []
    shots = checked = 0

    def place_of(shot: dict) -> Optional[str]:
        led = shot.get("ledger") or {}
        return (led.get("place") or {}).get("name") or led.get("location") or None

    for sc in scenes:
        for sh in sc.get("shots") or []:
            shots += 1
            here = sh.get("people_in_frame", sc.get("characters", []))
            where = place_of(sh)
            if where:
                p = places.setdefault(where.casefold(), {"name": where, "scenes": [], "shots": 0, "mismatches": 0})
                p["shots"] += 1
                if sc["id"] not in p["scenes"]:
                    p["scenes"].append(sc["id"])
            for c in here:
                if c in people:
                    people[c]["shots"] += 1
            if not _checked(sh):
                continue
            checked += 1
            for problem in _problems(sh.get("qa") or {}):
                if problem.get("kind") not in KINDS:
                    continue
                named = by_name.get(str(problem.get("who") or "").strip().casefold())
                who = [named] if named else [c for c in here if c in people] if problem["kind"] != "out_of_place" else []
                findings.append({"scene": sc["id"], "shot": sh["id"], "kind": problem["kind"], "title": KINDS[problem["kind"]],
                                 "detail": str(problem.get("detail") or ""), "characters": [chars[c] for c in who], "place": where,
                                 "image": sh.get("image")})
                for c in who:
                    people[c]["mismatches"] += 1
                if where:
                    places[where.casefold()]["mismatches"] += 1

    changes: List[dict] = []          # the plan's own wording, between scenes and between videos
    first: dict = {}
    for cid, scene, shot, w in _outfits(d):
        if cid not in chars:
            continue
        if w.get("planner_wrote"):
            changes.append({"scene": scene, "shot": shot, "what": chars[cid], "kind": "replaced",
                            "detail": f"The plan said “{w['planner_wrote']}”; the saved outfit was used"})
        if w.get("variant"):          # on purpose: not compared
            continue
        if cid not in first:
            first[cid] = (scene, w["outfit"])
        elif not _same(first[cid][1], w["outfit"]):
            changes.append({"scene": scene, "shot": shot, "what": chars[cid], "kind": "outfit",
                            "detail": f"Wears “{w['outfit']}”; in scene {first[cid][0]} it was “{first[cid][1]}”"})
    for before in _earlier(d):
        theirs: dict = {}
        for cid, _, _, w in _outfits(before):
            if not w.get("variant"):
                theirs[cid] = w["outfit"]            # their last usual outfit
        title = (before.get("script") or {}).get("title_hi") or before.get("topic") or before["slug"]
        for cid, (scene, outfit) in list(first.items()):
            if cid in theirs and not _same(theirs[cid], outfit) and not any(
                    c["kind"] == "episode" and c["what"] == chars[cid] for c in changes):
                changes.append({"scene": scene, "shot": None, "what": chars[cid], "kind": "episode",
                                "detail": f"Wears “{outfit}”; at the end of «{title}» it was “{theirs[cid]}”"})
        # only the nearest earlier video that shows a character counts for them
        first = {c: v for c, v in first.items() if c not in theirs}
    return {"shots": shots, "checked": checked, "not_checked": shots - checked, "findings": findings, "changes": changes,
            "characters": sorted((p for p in people.values() if p["shots"]), key=lambda p: (-p["mismatches"], p["name"])),
            "places": sorted(places.values(), key=lambda p: (-p["mismatches"], p["name"])), "framing": framing.check(d)}
