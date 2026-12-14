"""Comparing, approving, locking and rolling back takes (PE2.3).

Nothing is stored here: the takes are the files PE2.2 keeps under takes/, described by the PE2.1 records and the slot
events in the same asset-records.jsonl. A "slot" is one working file of the video - a shot's picture or clip, a
scene's voice-over, a character sheet. Using an earlier take copies it, byte for byte, back to the working name;
the take that was there stays.
"""
import contextvars
import re
import threading
import time
from pathlib import Path
from typing import List, Optional

from app.media import ffmpeg as media
from app.studio import assets, genres, storage

CONFIRMED: contextvars.ContextVar[bool] = contextvars.ContextVar("replace_approved", default=False)
_ops = threading.RLock()


class NeedsConfirm(Exception):
    """Approved work would be replaced, and you have not said yes."""


class Refused(Exception):
    """The request cannot be done as asked (stale view, missing take, wrong step)."""


# ------------------------------------------------------------------ slots

def _rel(value) -> str:
    return str(value or "").split("?")[0]


def shot_slots(shot: dict) -> List[str]:
    stem = storage.shot_stem(shot)
    return [f"images/{stem}.png", f"video/{stem}.mp4"]


def scene_voice(scene_id: int) -> str:
    return f"audio/scene-{scene_id:03}.wav"


def scene_slots(scene: dict) -> List[str]:
    return [scene_voice(scene["id"])] + [p for sh in scene.get("shots") or [] for p in shot_slots(sh)]


def slots(d: dict) -> List[dict]:
    """Every working file of this video that can have takes, in story order."""
    out = []
    script = d.get("script") or {}
    for c in script.get("characters", []):
        for name, label in (("char", "sheet"), ("face", "expressions")):
            path = f"images/{name}-{c['id']}.png"
            out.append({"path": path, "type": "picture", "label": f"{c.get('name', c['id'])} · {label}",
                        "character": c["id"], "field": "ref_image" if name == "char" else "face_image"})
    for sc in script.get("scenes", []):
        out.append({"path": scene_voice(sc["id"]), "type": "voice", "label": f"Scene {sc['id']} · voice-over",
                    "scene": sc["id"]})
        for sh in sc.get("shots") or []:
            picture, clip = shot_slots(sh)
            out.append({"path": picture, "type": "picture", "label": f"Scene {sc['id']} · shot {sh['id']} · picture",
                        "scene": sc["id"], "shot": sh["id"]})
            out.append({"path": clip, "type": "clip", "label": f"Scene {sc['id']} · shot {sh['id']} · clip",
                        "scene": sc["id"], "shot": sh["id"]})
    return out


def slot(d: dict, path: str) -> dict:
    """Only the video's own slots can be named: no other path is ever read or written from a request."""
    for s in slots(d):
        if s["path"] == path:
            return s
    raise Refused("That is not a picture, voice-over or clip of this video.")


# ------------------------------------------------------------------ the takes of a slot

def _sha_of(root: Path, shas: Optional[dict], rel: str) -> Optional[str]:
    if shas is not None and rel in shas:
        return shas[rel]
    f = root / rel
    if not f.is_file():
        return None
    val = assets._sha(f)
    if shas is not None:
        shas[rel] = val
    return val


def _folder_files(folders: Optional[dict], folder: Path) -> List[Path]:
    key = str(folder)
    if folders is not None and key in folders:
        return folders[key]
    files = sorted(f for f in folder.iterdir() if f.is_file()) if folder.is_dir() else []
    if folders is not None:
        folders[key] = files
    return files


def _candidates(slug: str, s: dict, *, records: Optional[List[dict]] = None,
                shas: Optional[dict] = None, folders: Optional[dict] = None) -> dict:
    """{content hash: {"file", "record"}} of everything that has ever stood, or waits to stand, in this slot."""
    root = storage.project_dir(slug)
    path = s["path"]
    p = Path(path)
    stem, ext = p.stem, p.suffix
    found: dict = {}
    all_records = assets.records(slug) if records is None else records

    def add(sha: str, file: str, record=None):
        got = found.setdefault(sha, {"file": file, "record": None})
        if record and not got["record"]:
            got["record"] = record

    test = {"picture": "images/image-test-", "clip": "video/video-test-"}.get(s["type"])
    for a in all_records:
        if a["type"] != s["type"] or not a.get("made"):
            continue
        mine = a["path"] == path or (s.get("shot") and a.get("shot") == s["shot"] and test and a["path"].startswith(test))
        if not mine:
            continue
        for file, sha in ((a.get("take"), a.get("take_sha")), *((c, a["sha256"]) for c in a.get("copies", []))):
            if file and _sha_of(root, shas, file) == sha:
                add(sha, file, a)
    exact = re.compile(rf"{re.escape(stem)}-[0-9a-f]{{16}}([0-9a-f]{{48}})?{re.escape(ext)}")
    for folder, pattern in ((root / assets.TAKES / p.parent, exact),
                            (root / p.parent / "kept", re.compile(rf"{re.escape(stem)}-.+{re.escape(ext)}"))):
        for f in _folder_files(folders, folder):
            if pattern.fullmatch(f.name):
                rel = f.relative_to(root).as_posix()
                sha = _sha_of(root, shas, rel)
                if sha:
                    add(sha, rel)
    now = root / path
    if now.is_file() and now.stat().st_size:
        sha = _sha_of(root, shas, path)
        if sha:
            add(sha, path)
            for a in reversed(all_records):          # a converted file (no take of its own bytes) keeps its record
                if a.get("sha256") == sha and a["path"] == path:
                    add(sha, path, a)
                    break
    return found


def current(slug: str, path: str) -> Optional[str]:
    """The hash of what stands in the slot now; None if nothing does."""
    f = storage.project_dir(slug) / path
    return assets._sha(f) if f.is_file() else None


def _decisions(slug: str, path: str, sha: str, records: List[dict],
               events: Optional[List[dict]] = None) -> List[tuple]:
    """Every approval and rejection of this content, oldest first: (at, status, by)."""
    ev = assets.slot_events(slug, path) if events is None else events
    out = [(e["at"], e["event"], e.get("by", "")) for e in ev
           if e.get("sha256") == sha and e["event"] in ("approved", "rejected")]
    for a in records:
        if a.get("sha256") == sha or a.get("take_sha") == sha:
            out += [(h["at"], h["event"], h.get("by", "")) for h in a["history"] if h["event"] in ("approved", "rejected")]
    return sorted(out)


def _standing(decisions: List[tuple], brought_back: float) -> Optional[str]:
    """The status that holds now. Choosing to use a take again withdraws an earlier rejection of it; an approval you
    gave before then stands."""
    live = [status for at, status, _ in decisions if not (status == "rejected" and at < brought_back)]
    return live[-1] if live else None


def _brought_back(events: List[dict], sha: str) -> float:
    return max((e["at"] for e in events if e["event"] == "used" and e.get("sha256") == sha), default=0.0)


def _step_approval(d: dict, kind: str, file: Path) -> Optional[tuple]:
    """A step you approved covers the files that were in use then, also for videos made before takes had records."""
    steps = {"picture": ("images", "final"), "voice": ("voice", "final"), "clip": ("final",)}[kind]
    for key in steps:
        got = (d.get("approvals") or {}).get(key) or {}
        if got.get("status") == "approved" and file.is_file() and file.stat().st_mtime <= got.get("at", 0):
            return (got["at"], "approved", got.get("by", "creator"))
    return None


def approval(slug: str, path: str, d: Optional[dict] = None, *, records: Optional[List[dict]] = None,
             events: Optional[List[dict]] = None, shas: Optional[dict] = None) -> Optional[str]:
    """"approved", "rejected" or None for what stands in the slot now."""
    root = storage.project_dir(slug)
    sha = _sha_of(root, shas, path)
    if not sha:
        return None
    d = d or storage.load(slug)
    kind = "voice" if path.startswith("audio/") else "clip" if path.startswith("video/") else "picture"
    all_records = assets.records(slug) if records is None else records
    ev = assets.slot_events(slug, path) if events is None else events
    got = _decisions(slug, path, sha, [a for a in all_records if a["type"] == kind and a["path"] == path], ev)
    if got:
        return _standing(got, _brought_back(ev, sha))
    step = _step_approval(d, kind, root / path)
    return step[1] if step else None


def note_step(slug: str, step: str, by: str = "creator") -> None:
    """You (or Autopilot) approved a step: write down which take was in use in every file that step covers, so it still
    shows as approved after something else takes its place."""
    covers = {"test_image": "picture", "images": "picture", "voice": "voice", "test_video": "clip", "final": None}
    if step not in covers:
        return
    d = storage.load(slug)
    only = ((d.get("test") or {}).get("image" if step == "test_image" else "video") or {}).get("shot_id")
    for s in slots(d):
        if covers[step] not in (None, s["type"]) or (step.startswith("test") and s.get("shot") != only):
            continue
        sha = current(slug, s["path"])
        if sha:
            assets.slot_event(slug, s["path"], "approved", sha256=sha, by=by, step=step)


def require(slug: str, paths, what: str) -> None:
    """Before an action of yours changes these files: refuse locked ones, and approved ones until you confirm."""
    from app.pipeline import jobs
    paths = [_rel(p) for p in paths if p]
    assets.require_unlocked(slug, paths, what)
    if CONFIRMED.get() and jobs.BY.get() != "autopilot":
        return
    d = storage.load(slug)
    records = assets.records(slug)
    by_slot: dict = {}
    for e in assets.slot_events(slug):
        by_slot.setdefault(e.get("path"), []).append(e)
    shas: dict = {}
    hit = [p for p in paths
           if approval(slug, assets.slot_of(p), d, records=records, events=by_slot.get(assets.slot_of(p), []), shas=shas) == "approved"]
    if hit:
        raise NeedsConfirm(f"{what}: this replaces approved work ({', '.join(hit[:4])}{'…' if len(hit) > 4 else ''}). "
                           "The approved version is kept and you can go back to it in the Takes tab. Replace it?")


def _money(records_used: List[dict]) -> dict:
    refs = {r for a in records_used for r in assets._ledger_refs(a)}
    money = assets.costs.billing(refs)
    got = [assets._billing(a, money) for a in records_used]
    if not got:
        return {"status": "unknown", "usd": None}
    order = ("uncertain", "unknown", "confirmed", "not charged", "none")
    return {"status": min((g["status"] for g in got), key=order.index),
            "usd": round(sum(g["usd"] or 0 for g in got), 6)}


def _locked_from(events: List[dict]) -> bool:
    locked = False
    for e in events:
        if e["event"] == "locked":
            locked = True
        elif e["event"] == "unlocked":
            locked = False
    return locked


def takes(slug: str, path: str) -> dict:
    """The slot's takes, newest first, with what is known about each. Writes nothing."""
    d = storage.load(slug)
    s = slot(d, path)
    root = storage.project_dir(slug)
    shas: dict = {}
    now = _sha_of(root, shas, path)
    events = assets.slot_events(slug, path)
    records = [a for a in assets.records(slug) if a["type"] == s["type"]]
    voices = {e["sha256"]: e for e in events if e["event"] == "voiceover"}
    money = assets.costs.billing({r for a in records for r in assets._ledger_refs(a)})
    out = []
    for sha, c in _candidates(slug, s, records=records, shas=shas).items():
        a = c["record"]
        item = {"sha256": sha, "file": c["file"], "current": sha == now, "bytes": (root / c["file"]).stat().st_size,
                "at": a["at"] if a else (root / c["file"]).stat().st_mtime, "recorded": bool(a)}
        if a:
            item.update(prompt=a.get("prompt", ""), model=a.get("model", ""), settings=a.get("settings") or {},
                        purpose=a.get("purpose"), origin=a["operation"].get("kind"), billing=assets._billing(a, money))
        v = voices.get(sha)
        if v:
            lines = [a for a in records if a.get("take_sha") in set(v.get("lines") or [])]
            item.update(at=v["at"], recorded=True, origin="recording", prompt=v["fields"].get("spoken_text") or "",
                        model=", ".join(sorted({a["model"] for a in lines})),
                        settings={"voice": v.get("voice"), "seconds": v["fields"].get("audio_duration"),
                                  "lines": len(v.get("lines") or [])}, billing=_money(lines))
        decisions = _decisions(slug, path, sha, records, events)
        if not decisions and sha == now:
            step = _step_approval(d, s["type"], root / path)
            decisions = [step] if step else []
        item["status"] = _standing(decisions, _brought_back(events, sha))
        item["approved_before"] = any(status == "approved" for _, status, _ in decisions)
        item["decisions"] = [{"at": at, "status": status, "by": by} for at, status, by in decisions]
        out.append(item)
    out.sort(key=lambda x: x["at"], reverse=True)
    return {"slot": s, "current": now, "locked": _locked_from(events), "takes": out,
            "history": [{k: v for k, v in e.items() if k not in ("id", "fields", "lines")} for e in events if e["event"] != "using"]}


def overview(slug: str) -> List[dict]:
    """Every slot that has something in it or behind it, with its take count, lock and approval."""
    d = storage.load(slug)
    root = storage.project_dir(slug)
    by_type: dict = {}
    for a in assets.records(slug):
        by_type.setdefault(a["type"], []).append(a)
    by_slot: dict = {}
    held: set = set()
    for e in assets.slot_events(slug):
        p = e.get("path")
        by_slot.setdefault(p, []).append(e)
        if e["event"] == "locked":
            held.add(p)
        elif e["event"] == "unlocked":
            held.discard(p)
    shas: dict = {}
    folders: dict = {}
    out = []
    for s in slots(d):
        recs = by_type.get(s["type"], [])
        n = len(_candidates(slug, s, records=recs, shas=shas, folders=folders))
        if n:
            ev = by_slot.get(s["path"], [])
            out.append({**s, "takes": n, "locked": s["path"] in held,
                        "status": approval(slug, s["path"], d, records=recs, events=ev, shas=shas),
                        "in_use": (root / s["path"]).is_file()})
    return out


# ------------------------------------------------------------------ what you do

def _take(slug: str, s: dict, sha: str) -> dict:
    got = _candidates(slug, s).get(sha)
    if not got:
        raise Refused("That take is not there (any more). Reload the takes.")
    return got


def decide(slug: str, path: str, sha: str, status: str, by: str = "creator") -> None:
    """Approve or reject one take. No file changes."""
    with _ops:
        s = slot(storage.load(slug), path)
        _take(slug, s, sha)
        if status == "rejected" and current(slug, path) == sha:
            raise Refused("This take is the one in use. Choose another take first, or use Reject & redraw.")
        assets.slot_event(slug, path, status, sha256=sha, by=by)


def lock(slug: str, path: str) -> None:
    with _ops:
        slot(storage.load(slug), path)
        if path in assets.locks(slug):
            return
        sha = current(slug, path)
        if not sha:
            raise Refused("There is nothing in use here to lock.")
        assets.preserve(storage.project_dir(slug) / path)
        assets.slot_event(slug, path, "locked", sha256=sha, by="creator")


def unlock(slug: str, path: str) -> None:
    with _ops:
        slot(storage.load(slug), path)
        if path in assets.locks(slug):
            assets.slot_event(slug, path, "unlocked", by="creator")


def _noted(slug: str, path: str, sha: str) -> bool:
    return any(e["event"] == "voiceover" and e["sha256"] == sha for e in assets.slot_events(slug, path))


def note_mix(slug: str, scene_id: int, mixed: Path, effects: Optional[Path], fields: dict, voice: str, lines: list) -> None:
    """A new scene recording, before it is put in place: keep it and write down what belongs to it."""
    path = scene_voice(scene_id)
    sha = assets._sha(mixed)
    assets.stash(slug, mixed, path)
    kept = {k: fields.get(k) for k in ("audio_duration", "spoken_text", "timeline")}
    if effects:
        kept.update(sfx=assets.stash(slug, effects, path.replace(".wav", "-sfx.wav")), sfx_sha=assets._sha(effects))
    if not _noted(slug, path, sha):
        assets.slot_event(slug, path, "voiceover", sha256=sha, voice=voice, fields=kept, lines=lines, new=True)


def note_voice(slug: str, scene: dict, voice: str) -> None:
    """Write down what belongs to the scene recording that stands there now (timing, words, effects), so that using it
    again later restores all of it."""
    path = scene_voice(scene["id"])
    sha = current(slug, path)
    if not sha or _noted(slug, path, sha):
        return
    fields = {k: scene.get(k) for k in ("audio_duration", "spoken_text", "timeline")}
    effects = storage.project_dir(slug) / _rel(scene.get("sfx_audio")) if scene.get("sfx_audio") else None
    if effects and effects.is_file():
        fields.update(sfx=assets.preserve(effects), sfx_sha=assets._sha(effects))
    assets.preserve(storage.project_dir(slug) / path)
    assets.slot_event(slug, path, "voiceover", sha256=sha, voice=voice, fields=fields, lines=[])


# Changing what is in use: only at the steps where the matching redo button exists (a finished video is re-opened first)
STAGES = {"picture": ("test_image", "images", "clips", "review"), "clip": ("clips", "review"),
          "voice": ("voice", "test_image", "images", "test_video", "clips", "review")}


def _finish_use(slug: str, d: dict, s: dict, path: str, sha: str, replaced: Optional[str], clip: str) -> None:
    """The rest of a rollback once the file is back: the clip made from the other picture, the project's record."""
    from app.pipeline import jobs
    kept = jobs.delete_rejected(slug, clip, f"clip of shot {s['shot']} (an earlier picture was brought back)") if clip else None
    _point(slug, d, s, path, kept)
    assets.slot_event(slug, path, "used", sha256=sha, replaced=replaced, by="creator")


def use(slug: str, path: str, sha: str, expected: Optional[str]) -> dict:
    """Put a take back in use, byte for byte. `expected` is what you saw in the slot: if it has changed, nothing is done."""
    d = storage.load(slug)
    s = slot(d, path)
    shot = storage.find_shot(d, s["shot"]) if s.get("shot") else None
    with _ops, assets.writing(slug, [path, _rel(shot.get("clip")) if shot and s["type"] == "picture" else ""]):
        d = storage.load(slug)
        s = slot(d, path)
        if d.get("stage") not in STAGES[s["type"]]:
            raise Refused(f"Not possible at this step ({d.get('stage')}). Re-open a finished video first.")
        now = current(slug, path)
        if now != expected:
            raise Refused("This changed since you looked. Reload the takes and choose again.")
        if now == sha:
            return {"sha256": sha, "changed": False}
        take = _take(slug, s, sha)
        root = storage.project_dir(slug)
        shot = storage.find_shot(d, s["shot"]) if s.get("shot") else None
        clip = _rel(shot.get("clip")) if shot and s["type"] == "picture" else ""
        require(slug, [path, clip], "Use an earlier take")
        source = root / take["file"]
        if assets._sha(source) != sha:
            raise Refused("That take's file does not match its checksum; it was not used.")
        scene = None
        if s["type"] == "voice":
            scene = next(x for x in d["script"]["scenes"] if x["id"] == s["scene"])
            note_voice(slug, scene, scene.get("voice") or "")
        assets.slot_event(slug, path, "using", sha256=sha, replaced=now)     # so a kill can be finished at startup
        assets.put(source, root / path)
        if current(slug, path) != sha:
            raise Refused("The file could not be restored exactly; nothing was recorded.")
        _finish_use(slug, d, s, path, sha, now, clip)
        storage.log(slug, f"USER put an earlier take back in use: {path}")
        return {"sha256": sha, "changed": True}


def _point(slug: str, d: dict, s: dict, path: str, kept_clip: Optional[str]) -> None:
    """Make the project's own record say what now stands in the slot."""
    file = storage.project_dir(slug) / path
    value = storage.rel(file, slug)
    seconds = round(media.duration(file), 3) if s["type"] in ("voice", "clip") else None
    v = None
    if s["type"] == "voice":
        sha = assets._sha(file)
        v = next((e for e in reversed(assets.slot_events(slug, path)) if e["event"] == "voiceover" and e["sha256"] == sha), None)
    sfx = None
    if v:
        effects = file.with_name(file.stem + "-sfx.wav")
        kept = v["fields"].get("sfx")
        if kept and (storage.project_dir(slug) / kept).is_file():
            assets.put(storage.project_dir(slug) / kept, effects)
            sfx = f"audio/{effects.name}"
        elif effects.is_file():
            assets.discard(effects)

    def fn(x):
        if x.get("final"):
            x["final"]["stale"] = True
        x.pop("preview", None)
        if s.get("character"):
            c = next(c for c in x["script"]["characters"] if c["id"] == s["character"])
            c[s["field"]] = path
        elif s["type"] == "picture":
            sh = storage.find_shot(x, s["shot"])
            sh.update(image=value, image_status="done", error=None, focus=[], qa={})
            sh.pop("batch_picture", None)
            if kept_clip:
                sh.update(clip=None, clip_status="pending", clip_seconds=None,
                          kept_clips=[*sh.get("kept_clips", []), kept_clip])
        elif s["type"] == "clip":
            storage.find_shot(x, s["shot"]).update(clip=value, clip_status="done", clip_seconds=round(seconds, 2), error=None)
        else:
            sc = next(y for y in x["script"]["scenes"] if y["id"] == s["scene"])
            fields = {k: v["fields"].get(k) for k in ("audio_duration", "spoken_text", "timeline")} if v else {"timeline": None}
            fields["audio_duration"] = fields.get("audio_duration") or seconds
            if fields.get("spoken_text") is None:
                fields.pop("spoken_text", None)
            pause = genres.get(x["settings"].get("genre"))["pause"]
            sc.update(audio=path, audio_v=int(time.time()), sfx_audio=sfx, **fields,
                      scene_duration=round(fields["audio_duration"] + pause, 3))
            if v and v.get("voice"):
                sc["voice"] = v["voice"]
    storage.update(slug, fn)


# ------------------------------------------------------------------ after a kill (PE2.4)

def recover(slug: str) -> List[str]:
    """At startup, before anything runs: make the project's record agree with the files after a kill. Writes only where
    there is evidence of an interrupted operation; running it again does nothing."""
    done = []
    for a in assets.recover_files(slug):
        done.append(f"the {a['type']} that had arrived for {a['path']} was kept")
    if not (storage.project_dir(slug) / assets.FILE).is_file():
        return done                                 # a project from before records
    done += _adopt(slug)
    d = storage.load(slug)
    if not d.get("script"):
        return done
    open_: dict = {}
    for e in assets.slot_events(slug):
        if e["event"] == "using":
            open_[e["path"]] = e
        elif e["event"] in ("used", "abandoned"):
            open_.pop(e["path"], None)
    for path, e in open_.items():
        try:
            s = slot(d, path)
        except Refused:
            s = None
        if s and current(slug, path) == e["sha256"]:
            shot = storage.find_shot(d, s["shot"]) if s.get("shot") else None
            clip = _rel(shot.get("clip")) if shot and s["type"] == "picture" else ""
            _finish_use(slug, d, s, path, e["sha256"], e.get("replaced"), clip)
            done.append(f"going back to an earlier take of {path} was finished")
        else:
            assets.slot_event(slug, path, "abandoned", sha256=e["sha256"])
        d = storage.load(slug)
    for sc in d["script"]["scenes"]:          # a recording put in place just before the record was saved
        path = scene_voice(sc["id"])
        sha = current(slug, path)
        if not sc.get("audio") or not sha:
            continue
        v = next((e for e in reversed(assets.slot_events(slug, path)) if e["event"] == "voiceover" and e["sha256"] == sha), None)
        if not v:
            continue
        effects = storage.project_dir(slug) / path.replace(".wav", "-sfx.wav")
        stale = bool(v.get("new")) and int(v["at"]) > int(sc.get("audio_v") or 0)    # mixed after the record was saved
        stale = stale or any(sc.get(k) != v["fields"].get(k) for k in ("audio_duration", "spoken_text", "timeline")
                             if v["fields"].get(k) is not None)
        stale = stale or bool(v["fields"].get("sfx_sha") and (not effects.is_file() or assets._sha(effects) != v["fields"]["sfx_sha"]))
        if stale:
            _point(slug, d, slot(d, path), path, None)
            done.append(f"the record of scene {sc['id']}'s voice-over was brought up to date")
            d = storage.load(slug)
    return done


def _arrived(slug: str, path: str, prompt: str) -> bool:
    """The newest generation for this file is complete, is what stands there, and was asked for with this description."""
    newest = next((a for a in reversed(assets.records(slug)) if a["path"] == path), None)
    return bool(newest and newest.get("made") and prompt and prompt in (newest.get("prompt") or "")
                and current(slug, path) == newest["sha256"])


def _adopt(slug: str) -> List[str]:
    """A shot left unfinished although its generation had reached its file: tell the project, so it is not paid again.
    A picture is still checked by the inspector before it counts as done."""
    d = storage.load(slug)
    if not d.get("script"):
        return []
    done = []
    test = d.get("test") or {}
    for shot in storage.all_shots(d):
        picture, clip = shot_slots(shot)
        for kind, stem, ext, prompt in (("image", "images/image-test-", "png", shot.get("image_prompt_en")),
                                        ("video", "video/video-test-", "mp4", shot.get("motion_prompt_en"))):
            t = test.get(kind) or {}
            path = f"{stem}{t.get('n', 0):02}.{ext}"
            if t.get("shot_id") == shot["id"] and t.get("status") in ("running", "failed") and _arrived(slug, path, prompt):
                value = storage.rel(storage.project_dir(slug) / path, slug)
                storage.update(slug, lambda x, k=kind, v=value: x["test"][k].update(file=v, status="ready"))
                done.append(f"the test {kind} of shot {shot['id']} is ready")
        if (shot.get("image_status") in ("running", "failed") and not shot.get("batch_picture")
                and _arrived(slug, picture, shot.get("image_prompt_en"))):
            storage.update(slug, lambda x, i=shot["id"], p=picture: storage.find_shot(x, i).__setitem__(
                "batch_picture", {"file": p, "fp": None}))
            done.append(f"the picture of shot {shot['id']} will be checked, not drawn again")
        if shot.get("clip_status") in ("running", "failed") and _arrived(slug, clip, shot.get("motion_prompt_en")):
            value = storage.rel(storage.project_dir(slug) / clip, slug)
            seconds = round(media.duration(storage.project_dir(slug) / clip), 2)
            storage.update(slug, lambda x, i=shot["id"], v=value, n=seconds: storage.find_shot(x, i).update(
                clip=v, clip_status="done", clip_seconds=n, error=None))
            done.append(f"the clip of shot {shot['id']} is in place")
    return done


def delete_take(slug: str, path: str, sha: str) -> dict:
    """Move one take you no longer want to the Trash (restorable for 30 days). Never the one in use, never of a locked
    slot; an approved one only after you confirm."""
    from app.studio import trash
    d = storage.load(slug)
    s = slot(d, path)
    with _ops, assets.writing(slug, [path]):
        assets.require_unlocked(slug, [path], "Delete a take")
        if sha == current(slug, path):
            raise Refused("That take is in use. Put another one in use first.")
        found = _candidates(slug, s).get(sha)
        if not found:
            raise Refused("That take is no longer there - reload.")
        events = assets.slot_events(slug, path)
        got = _decisions(slug, path, sha, [a for a in assets.records(slug) if a["type"] == s["type"]], events)
        if _standing(got, _brought_back(events, sha)) == "approved" and not CONFIRMED.get():
            raise NeedsConfirm("This take is one you approved. Move it to the Trash anyway?")
        # every kept copy of this content: named after the slot, or listed by this slot's records (a test picture's
        # take is filed under the test's own name)
        root = storage.project_dir(slug)
        stem = Path(path).stem
        folders = [root / assets.TAKES / Path(path).parent, root / Path(path).parent / "kept"]
        listed = {name for a in assets.records(slug) if a["type"] == s["type"]
                  for name in (a.get("take"), *a.get("copies", [])) if name}
        listed.add(found["file"])
        files = [f for folder in folders if folder.is_dir() for f in sorted(folder.iterdir())
                 if f.is_file() and (f.name.startswith(f"{stem}-") or f.relative_to(root).as_posix() in listed)
                 and assets._sha(f) == sha]
        if not files:
            raise Refused("That take is the only copy of what the video uses elsewhere, so it stays.")
        for f in files:
            rel = f.relative_to(root).as_posix()
            trash.move_file(f, {"type": "project", "id": slug, "path": rel})
        assets.slot_event(slug, path, "deleted", sha256=sha, by="creator")
    storage.log(slug, f"A take of {s['label']} was moved to the Trash by you")
    return {"moved": len(files)}

