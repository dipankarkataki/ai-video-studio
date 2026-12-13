"""The channel's character library (PE3.1): characters you can use again in any new video of the channel.

workspace/channels/<channel>/characters/<id>/
    character.json          name, description, appearance, voice, things to avoid, where it came from
    sheet-<hash>.png        the turnaround sheet      (named by content, never written over)
    face-<hash>.png         the expression sheet

A new video takes a COPY of each chosen character (files under its own library/ folder, data in its project.json), so
editing or removing a library character changes no video already made or being made. Nothing here calls an AI: a
library character is imported from files you already have, and reusing one needs no drawing and no casting.
"""
import json
import re
import time
import uuid
from pathlib import Path
from typing import List, Optional

from app.ai import voices
from app.studio import assets, channels, episodes, storage, world

APPEARANCE = {"build": "Height and build", "face": "Face", "hair": "Hair", "eyes": "Eyes", "skin": "Skin",
              "distinctive": "Distinctive features", "outfit": "Signature outfit"}
TEXT = {"name": 80, "description_en": 2000, "personality": 300, "avoid": 600}
GENDERS, AGES = ("", "male", "female"), ("", "child", "young", "adult", "old")
SHEETS = {"sheet": "char", "face": "face"}          # our file → the project's file prefix
MAX_PER_VIDEO = 6
_ID = re.compile(r"[a-z0-9_\-]{1,60}")


def _root(cid: str) -> Path:
    if not channels.get(cid):
        raise FileNotFoundError("Channel not found")
    return channels.DIR / cid / "characters"


def _folder(cid: str, eid: str) -> Path:
    if not _ID.fullmatch(eid or ""):
        raise FileNotFoundError("Character not found")
    return _root(cid) / eid


def _read(cid: str, eid: str) -> Optional[dict]:
    try:
        return json.loads((_folder(cid, eid) / "character.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def _write(cid: str, e: dict) -> None:
    folder = _folder(cid, e["id"])
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f".{uuid.uuid4().hex}.tmp"
    part.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(folder / "character.json")


def get(cid: str, eid: str) -> Optional[dict]:
    e = _read(cid, eid)
    if e:
        for kind in SHEETS:
            e[f"{kind}_url"] = f"/channel-files/{cid}/characters/{eid}/{e[kind]}" if e.get(kind) else None
    return e


def list_all(cid: str) -> List[dict]:
    root = _root(cid)
    found = [get(cid, p.parent.name) for p in root.glob("*/character.json") if _ID.fullmatch(p.parent.name)] if root.is_dir() else []
    return sorted([e for e in found if e], key=lambda e: e["name"].casefold())


def _clean(data: dict) -> dict:
    out = {k: str(data.get(k) or "").strip()[:n] for k, n in TEXT.items()}
    if not out["name"]:
        raise ValueError("The character needs a name")
    out["gender"] = data.get("gender") if data.get("gender") in GENDERS else ""
    out["age"] = data.get("age") if data.get("age") in AGES else ""
    voice = str(data.get("voice") or "")
    if voice and not voices.is_valid(voice):
        raise ValueError("Unknown voice")
    out["voice"] = voice
    looks = data.get("appearance") or {}
    out["appearance"] = {k: str(looks.get(k) or "").strip()[:300] for k in APPEARANCE}
    out["outfits"] = world.variants(data.get("outfits"))
    return out


def edit(cid: str, eid: str, data: dict) -> dict:
    old = _read(cid, eid)
    if not old:
        raise FileNotFoundError("Character not found")
    new = {**old, **_clean({**old, **data}), "updated": time.time()}
    if any(e["id"] != eid and e["name"].casefold() == new["name"].casefold() for e in list_all(cid)):
        raise ValueError(f"The library already has a character called {new['name']}")
    _write(cid, new)
    return get(cid, eid)


def remove(cid: str, eid: str) -> None:
    """Take a character out of the library. Its folder is moved aside, not deleted."""
    folder = _folder(cid, eid)
    if not (folder / "character.json").is_file():
        raise FileNotFoundError("Character not found")
    aside = _root(cid) / ".removed"
    aside.mkdir(exist_ok=True)
    folder.rename(aside / f"{eid}-{int(time.time())}-{uuid.uuid4().hex[:4]}")


# ------------------------------------------------------------------ importing from a video you have

def _sheet(d: dict, c: dict, prefix: str) -> Optional[Path]:
    """The character's sheet: the video's own file, else its episode kit, else the long video it is a part of."""
    pdir = storage.project_dir(d["slug"])
    name = f"{prefix}-{c['id']}"
    own = c.get("ref_image" if prefix == "char" else "face_image")
    candidates = [pdir / own.split("?")[0]] if own else []
    candidates += sorted(episodes.kit_dir(d["slug"]).glob(f"{name}.*")) + sorted((pdir / "images").glob(f"{name}.*"))
    homes = [pdir]
    if d.get("part_of"):
        homes.append(storage.project_dir(d["part_of"]["id"]))
    candidates += [f for home in homes for f in sorted((home / "assets").glob(f"{name}.*"))]
    for f in candidates:
        if f.is_file() and not f.is_symlink() and f.suffix.lower() in channels.IMAGE_EXT \
                and f.resolve().is_relative_to(storage.PROJECTS_DIR.resolve()):
            return f
    return None


def sources(cid: str) -> List[dict]:
    """Videos whose characters can be saved, this channel's first."""
    saved = {e["name"].casefold() for e in list_all(cid)}
    out = []
    for row in storage.list_projects():
        try:
            p = storage.load(row["slug"])
        except (FileNotFoundError, ValueError):
            continue
        chars = (p.get("script") or {}).get("characters") or []
        if not chars:
            continue
        out.append({"slug": p["slug"], "title": p["script"].get("title_hi") or p.get("topic"),
                    "this_channel": (p.get("settings") or {}).get("channel_id") == cid,
                    "characters": [{"id": c["id"], "name": c.get("name", c["id"]), "has_sheet": bool(_sheet(p, c, "char")),
                                    "saved": c.get("name", "").casefold() in saved} for c in chars]})
    return sorted(out, key=lambda s: not s["this_channel"])


def _new_id(cid: str, wanted: str) -> str:
    base = re.sub(r"[^a-z0-9_\-]+", "_", wanted.lower()).strip("_")[:50] or "character"
    eid, n = base, 2
    while (_root(cid) / eid).exists():
        eid, n = f"{base}_{n}", n + 1
    return eid


def import_from(cid: str, slug: str, char_id: str, replace: bool = False) -> dict:
    """Save a video's character to the library. A name already there is left as it is unless `replace`."""
    d = storage.load(slug)
    c = next((c for c in (d.get("script") or {}).get("characters", []) if c.get("id") == char_id), None)
    if not c:
        raise FileNotFoundError("That video has no such character")
    name = str(c.get("name") or c["id"]).strip()
    old = next((e for e in list_all(cid) if e["name"].casefold() == name.casefold()), None)
    if old and not replace:
        raise ValueError(f"{name} is already in the library. Choose Update to take this video's version.")
    eid = old["id"] if old else _new_id(cid, c["id"])
    keep = _read(cid, eid) or {}
    voice = c.get("voice") if c.get("voice") and voices.is_valid(c["voice"]) else keep.get("voice", "")
    data = {**_clean({"name": name, "description_en": c.get("base_description") or c.get("description_en"),
                      "gender": c.get("gender"), "age": c.get("age"), "personality": c.get("personality"), "voice": voice,
                      "avoid": c.get("avoid") or keep.get("avoid"), "appearance": c.get("appearance") or keep.get("appearance"),
                      "outfits": keep.get("outfits")})}
    entry = {**keep, **data, "id": eid, "created": keep.get("created", time.time()), "updated": time.time(),
             "source": {"project": slug, "character": char_id, "style": (d.get("script") or {}).get("style_bible", "")}}
    folder = _folder(cid, eid)
    folder.mkdir(parents=True, exist_ok=True)
    for kind, prefix in SHEETS.items():
        src = _sheet(d, c, prefix)
        if src:
            stored = f"{kind}-{assets._sha(src)[:16]}{src.suffix.lower()}"
            assets._add(src, folder / stored)        # never written over: an earlier sheet stays beside it
            entry[kind] = stored
    _write(cid, entry)
    return get(cid, eid)


# ------------------------------------------------------------------ using them in a video

def describe(e: dict) -> str:
    """The description every picture is drawn from: the text, then the structured facts."""
    facts = [f"{APPEARANCE[k]}: {v}" for k, v in (e.get("appearance") or {}).items() if v and k in APPEARANCE]
    return "; ".join(x.rstrip(". ") for x in [e.get("description_en", ""), *facts] if x)


def chosen(cid: Optional[str], ids: List[str]) -> List[dict]:
    """The library characters picked for a new video. Raises ValueError if any can't be used."""
    ids = list(dict.fromkeys(ids or []))
    if not ids:
        return []
    if not cid or not channels.get(cid):
        raise ValueError("Choose the channel whose characters you want to use")
    if len(ids) > MAX_PER_VIDEO:
        raise ValueError(f"A video can use up to {MAX_PER_VIDEO} library characters")
    out = [_read(cid, i) if _ID.fullmatch(i) else None for i in ids]
    if not all(out):
        raise ValueError("A chosen character is no longer in the library - reload the page")
    return [{**e, "channel": cid} for e in out]


def brief(cast: List[dict]) -> str:
    """Added to the video's instructions, so the script is written for these characters in the same single call."""
    if not cast:
        return ""
    lines = "; ".join(f"{e['id']} = {e['name']}: {describe(e)}" + (f" (personality: {e['personality']})" if e["personality"] else "")
                      for e in cast)
    return ("USE THESE EXISTING CHARACTERS from the channel's library (exactly these ids, names and descriptions) "
            f"wherever the story calls for them: {lines}")


def place(slug: str, cast: List[dict]) -> None:
    """Give a new video its own copy of the chosen characters."""
    if not cast:
        return
    root = storage.project_dir(slug)
    copies = []
    for e in cast:
        copy = {k: e.get(k) for k in ("id", "name", "description_en", "personality", "avoid", "gender", "age", "voice",
                                       "appearance", "outfits", "channel")}
        for kind in SHEETS:
            src = _folder(e["channel"], e["id"]) / e[kind] if e.get(kind) else None
            if src and src.is_file():
                rel = f"library/{e['id']}-{e[kind]}"
                assets.put(src, root / rel)
                copy[kind] = rel
        copies.append(copy)
    storage.update(slug, lambda d: d.__setitem__("library_cast", copies))


def hand_down(from_slug: str, to_slug: str) -> None:
    """A part of a long video gets the long video's copies."""
    cast = storage.load(from_slug).get("library_cast") or []
    if not cast:
        return
    for e in cast:
        for kind in SHEETS:
            if e.get(kind):
                assets.put(storage.project_dir(from_slug) / e[kind], storage.project_dir(to_slug) / e[kind])
    storage.update(to_slug, lambda d: d.__setitem__("library_cast", cast))


def apply(d: dict, script: dict) -> dict:
    """After the script is written: the chosen characters keep their library look and voice. No AI call."""
    cast = d.get("library_cast") or []
    if not cast:
        return script
    by_id = {e["id"]: e for e in cast}
    by_name = {e["name"].casefold(): e for e in cast}
    remap = {}
    for c in script.get("characters", []):
        e = by_id.get(c.get("id")) or by_name.get(str(c.get("name", "")).strip().casefold())
        if not e:
            continue
        remap[c["id"]] = e["id"]
        c.update(id=e["id"], name=e["name"], description_en=describe(e), base_description=e.get("description_en", ""),
                 appearance=e.get("appearance") or {}, library=e["id"])
        for k in ("gender", "age", "personality", "avoid"):
            if e.get(k):
                c[k] = e[k]
        if e.get("voice") and voices.is_valid(e["voice"]):
            c["voice"], c["voice_why"] = e["voice"], "from your character library"
    for sc in script.get("scenes", []):
        sc["characters"] = list(dict.fromkeys(remap.get(x, x) for x in sc.get("characters") or []))
        for b in sc.get("beats") or []:
            if b.get("speaker") in remap:
                b["speaker"] = remap[b["speaker"]]
    return script


def project_sheet(d: dict, c: dict, kind: str) -> Optional[Path]:
    """This video's copy of a library character's sheet ("sheet" or "face"), if the character came from the library."""
    e = next((e for e in d.get("library_cast") or [] if e["id"] == c.get("library")), None)
    f = storage.project_dir(d["slug"]) / e[kind] if e and e.get(kind) else None
    return f if f and f.is_file() else None
