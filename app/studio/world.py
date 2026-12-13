"""Outfits, places and props as named variants (PE3.2).

workspace/channels/<channel>/world/<id>.json     one saved place or prop: its usual look and named variants
characters/<id>/character.json  "outfits"        the named outfits of a library character (its usual one is in appearance)

A new video takes a COPY (project.json "library_world"), so editing the library changes no video. The shot planner picks
by name inside the one call it already makes; `resolve` then puts the saved wording into the continuity ledger:
a named variant is a deliberate change, anything else is compared with the usual look, which is used - and what the
planner wrote instead is kept beside it for the continuity report. Nothing here calls an AI.
"""
import json
import re
import time
import uuid
from pathlib import Path
from typing import List, Optional

from app.studio import channels, storage

KINDS = ("location", "prop")
MAX_ENTRIES = 30            # of each kind: they are all offered to the planner
MAX_VARIANTS = 8
_ID = re.compile(r"[a-z0-9]{10}")


def _key(name) -> str:
    return str(name or "").strip().casefold()


def variants(rows) -> List[dict]:
    """Named variants as stored: each needs a name and a description, names are unique."""
    out, seen = [], set()
    for row in rows or []:
        name = str((row or {}).get("name") or "").strip()[:60]
        text = str((row or {}).get("description") or "").strip()[:300]
        if not name and not text:
            continue
        if not name or not text:
            raise ValueError("Every variant needs a name and a description, as “name: description”")
        if _key(name) in seen:
            raise ValueError(f"Two variants are called {name}")
        seen.add(_key(name))
        out.append({"name": name, "description": text})
    if len(out) > MAX_VARIANTS:
        raise ValueError(f"Up to {MAX_VARIANTS} variants each")
    return out


# ------------------------------------------------------------------ the channel's places and props

def _root(cid: str) -> Path:
    if not channels.get(cid):
        raise FileNotFoundError("Channel not found")
    return channels.DIR / cid / "world"


def _file(cid: str, eid: str) -> Path:
    if not _ID.fullmatch(eid or ""):
        raise FileNotFoundError("Not found")
    return _root(cid) / f"{eid}.json"


def list_all(cid: str) -> List[dict]:
    root = _root(cid)
    found = []
    for f in root.glob("*.json") if root.is_dir() else []:
        if _ID.fullmatch(f.stem):
            try:
                found.append(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    return sorted(found, key=lambda e: (e["kind"], _key(e["name"])))


def save(cid: str, data: dict, eid: Optional[str] = None) -> dict:
    """Add a place or prop, or change one (`eid`)."""
    old = {}
    if eid:
        try:
            old = json.loads(_file(cid, eid).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise FileNotFoundError("Not found") from None
    kind = data.get("kind") or old.get("kind")
    if kind not in KINDS:
        raise ValueError("Choose a place or a prop")
    name = str(data.get("name") or "").strip()[:80]
    description = str(data.get("description") or "").strip()[:600]
    if not name or not description:
        raise ValueError("It needs a name and a description")
    others = [e for e in list_all(cid) if e["kind"] == kind and e["id"] != eid]
    if any(_key(e["name"]) == _key(name) for e in others):
        raise ValueError(f"The library already has {name}")
    if len(others) >= MAX_ENTRIES:
        raise ValueError(f"A channel can keep up to {MAX_ENTRIES} of each")
    entry = {"id": eid or uuid.uuid4().hex[:10], "kind": kind, "name": name, "description": description,
             "variants": variants(data["variants"] if data.get("variants") is not None else old.get("variants")),
             "updated": time.time()}
    path = _file(cid, entry["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.parent / f".{uuid.uuid4().hex}.tmp"
    part.write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(path)
    return entry


def remove(cid: str, eid: str) -> None:
    """Take it out of the library. The file is moved aside, not deleted."""
    path = _file(cid, eid)
    if not path.is_file():
        raise FileNotFoundError("Not found")
    aside = _root(cid) / ".removed"
    aside.mkdir(exist_ok=True)
    path.rename(aside / f"{eid}-{int(time.time())}-{uuid.uuid4().hex[:4]}.json")


# ------------------------------------------------------------------ a video's copy

def place(slug: str, cid: Optional[str]) -> None:
    """Give a new video its own copy of the channel's places and props."""
    entries = list_all(cid) if cid and channels.get(cid) else []
    if entries:
        storage.update(slug, lambda d: d.__setitem__("library_world", entries))


def hand_down(from_slug: str, to_slug: str) -> None:
    entries = storage.load(from_slug).get("library_world")
    if entries:
        storage.update(to_slug, lambda d: d.__setitem__("library_world", entries))


def _people(d: dict) -> dict:
    """{character id in the script: the video's copy of the library character}."""
    cast = {e["id"]: e for e in d.get("library_cast") or []}
    return {c["id"]: cast[c["library"]] for c in (d.get("script") or {}).get("characters", []) if c.get("library") in cast}


def _offer(entry: dict, usual: str) -> str:
    named = "; ".join(f"«{v['name']}» = {v['description']}" for v in entry.get("variants") or entry.get("outfits") or [])
    return usual + (f" | variants: {named}" if named else "")


def planner_block(d: dict) -> str:
    """The saved names the shot planner may choose from ("" when the video has none: the call is then unchanged)."""
    outfits = [f"- {cid}: usual = {_offer(e, (e.get('appearance') or {}).get('outfit') or 'as described')}"
               for cid, e in _people(d).items() if e.get("outfits")]
    world = d.get("library_world") or []
    places = [f"- «{e['name']}»: {_offer(e, e['description'])}" for e in world if e["kind"] == "location"]
    props = [f"- «{e['name']}»: {_offer(e, e['description'])}" for e in world if e["kind"] == "prop"]
    if not (outfits or places or props):
        return ""
    out = ["SAVED OUTFITS, PLACES AND PROPS. Use their names exactly. A variant is for a change the story really makes; "
           "otherwise leave \"variant\" empty and the usual look is used."]
    if outfits:
        out += ["Outfits (ledger wardrobe \"variant\"):", *outfits]
    if places:
        out += ["Places (ledger \"saved_place\", both fields empty if the scene is somewhere else):", *places]
    if props:
        out += ["Props (ledger \"saved_props\", only those in the scene):", *props]
    return "\n".join(out)


def _find(rows, name) -> Optional[dict]:
    return next((r for r in rows or [] if name and _key(r["name"]) == _key(name)), None)


def resolve(d: dict, ledger: Optional[dict]) -> Optional[dict]:
    """The planned ledger with the saved wording put in. Returns a new dict; `ledger` is not changed."""
    if not ledger:
        return ledger
    out = dict(ledger)
    named_place, named_props = out.pop("saved_place", None), out.pop("saved_props", None)
    people, wardrobe = _people(d), []
    for w in ledger.get("wardrobe") or []:
        w = dict(w)
        asked, e = w.pop("variant", None), people.get(w.get("character"))
        if e:
            pick = _find(e.get("outfits"), asked)
            usual = (e.get("appearance") or {}).get("outfit")
            if pick:
                w = {"character": w["character"], "outfit": pick["description"], "variant": pick["name"]}
            elif usual:
                wrote = w.get("outfit")
                w = {"character": w["character"], "outfit": usual}
                if wrote and _key(wrote) != _key(usual):
                    w["planner_wrote"] = wrote
        wardrobe.append(w)
    if "wardrobe" in ledger:
        out["wardrobe"] = wardrobe
    world = d.get("library_world") or []
    named_place = named_place or {}
    entry = _find([e for e in world if e["kind"] == "location"], named_place.get("name"))
    if entry:
        pick = _find(entry.get("variants"), named_place.get("variant"))
        wording = f"{entry['name']}: {(pick or entry)['description']}"
        if ledger.get("location") and _key(ledger["location"]) != _key(wording):
            out["planner_wrote_location"] = ledger["location"]
        out["location"] = wording
        out["place"] = {"name": entry["name"], **({"variant": pick["name"]} if pick else {})}
    used, saved = [], []
    for row in named_props or []:
        entry = _find([e for e in world if e["kind"] == "prop"], (row or {}).get("name"))
        if not entry or any(s["name"] == entry["name"] for s in saved):
            continue
        pick = _find(entry.get("variants"), row.get("variant"))
        used.append(f"{entry['name']}: {(pick or entry)['description']}")
        saved.append({"name": entry["name"], **({"variant": pick["name"]} if pick else {})})
    if saved:
        names = [_key(s["name"]) for s in saved]
        out["props"] = used + [p for p in ledger.get("props") or [] if not any(n in _key(p) for n in names)]
        out["saved_props"] = saved
    return out


def changed_outfits(ledger: Optional[dict], people_ids: List[str]) -> dict:
    """{character id: what they deliberately wear in this shot instead of their usual outfit}."""
    return {w["character"]: w["outfit"] for w in (ledger or {}).get("wardrobe") or []
            if w.get("variant") and w.get("character") in people_ids}


def notes(ledger: Optional[dict], names: dict) -> List[str]:
    """For the scene plan: what was changed on purpose, and what the planner wrote that was not used."""
    ledger = ledger or {}
    wear = ledger.get("wardrobe") or []
    on_purpose = [f"{names.get(w['character'], w['character'])} wears «{w['variant']}»" for w in wear if w.get("variant")]
    for entry in [ledger.get("place") or {}, *(ledger.get("saved_props") or [])]:
        if entry.get("variant"):
            on_purpose.append(f"{entry['name']} «{entry['variant']}»")
    unused = [f"{names.get(w['character'], w['character'])}: {w['planner_wrote']}" for w in wear if w.get("planner_wrote")]
    if ledger.get("planner_wrote_location"):
        unused.append(f"place: {ledger['planner_wrote_location']}")
    out = []
    if on_purpose:
        out.append("Changed on purpose: " + "; ".join(on_purpose))
    if unused:
        out.append("The saved look was used instead of: " + "; ".join(unused))
    return out
