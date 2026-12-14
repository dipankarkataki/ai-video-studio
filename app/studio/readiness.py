"""The production report before final approval (DQ.4): every check and open problem on one page.

It gathers what is already known - the assembly checks, the files on disk, the script check, the structure count, the
continuity report, the framing rules and the speech check. Nothing is recorded, redrawn or asked of an AI, and it never
blocks your approval. "Not ready" means something is broken or out of date; the rest is worth a look.
"""
from typing import List

from app.studio import continuity, part_labels, speech_check, storage, structure

BLOCK, LOOK, OK = "blocker", "look", "ok"
ADVISORY = {"Runtime vs requested"}          # a length other than asked for is not a broken video


def _item(area: str, state: str, title: str, details: List[str] = None, tab: str = "") -> dict:
    rows = list(details or [])
    more = [f"and {len(rows) - 8} more"] if len(rows) > 8 else []
    return {"area": area, "state": state, "title": title, "details": rows[:8] + more, "tab": tab}


def _video(d: dict) -> List[dict]:
    final = d.get("final") or {}
    pdir = storage.project_dir(d["slug"])
    rel = str(final.get("video") or "").split("?")[0]
    if not rel or not (pdir / rel).is_file() or not (pdir / rel).stat().st_size:
        return [_item("Video", BLOCK, "There is no finished review copy")]
    out = []
    if final.get("stale"):
        out.append(_item("Video", BLOCK, "The video is older than your latest changes - re-make it"))
    bad = [c for c in final.get("checks") or [] if not c.get("ok")]
    failed = [f"{c['name']}: {c['detail']}" for c in bad if c["name"] not in ADVISORY]
    out += [_item("Video", LOOK, f"{c['name']}: {c['detail']}") for c in bad if c["name"] in ADVISORY]
    if not final.get("checks"):
        out.append(_item("Video", BLOCK, "The video has not been checked - re-make it"))
    elif failed:
        out.append(_item("Video", BLOCK, f"{len(failed)} quality or sound check(s) did not pass", failed))
    else:
        out.append(_item("Video", OK, f"All {len(final['checks'])} quality and sound checks passed"))
    return out


def _files(d: dict) -> List[dict]:
    """Every shot has its picture and every scene its voice, as files that are really there."""
    pdir = storage.project_dir(d["slug"])

    def there(value) -> bool:
        f = pdir / str(value or "").split("?")[0]
        return bool(value) and f.is_file() and f.stat().st_size > 0
    scenes = (d.get("script") or {}).get("scenes", [])
    pictures = [f"shot {sh['id']}" for sc in scenes for sh in sc.get("shots") or [] if not there(sh.get("image"))]
    voices = [f"scene {sc['id']}" for sc in scenes if not there(sc.get("audio"))]
    out = []
    if pictures:
        out.append(_item("Pictures", BLOCK, f"{len(pictures)} shot(s) have no picture", pictures, "scenes"))
    if voices:
        out.append(_item("Voice", BLOCK, f"{len(voices)} scene(s) have no voice recording", voices, "voice"))
    if not scenes:
        out.append(_item("Script", BLOCK, "There is no script"))
    return out


def _script(d: dict) -> List[dict]:
    out = []
    if part_labels.problem(d):
        out.append(_item("Script", BLOCK, part_labels.problem(d), tab="script"))
    review = d.get("review") or {}
    important = [f"Scene {i.get('scene_id') or '-'}: {i.get('problem', '')}" for i in review.get("issues") or []
                 if i.get("severity") == "important"]
    if not review:
        out.append(_item("Script", LOOK, "The script check has not run", tab="script"))
    elif review.get("version") != d.get("script_version"):
        out.append(_item("Script", LOOK, "The script check is from an earlier draft", tab="script"))
    elif important:
        out.append(_item("Script", LOOK, f"{len(important)} important point(s) from the script check", important, "script"))
    else:
        out.append(_item("Script", OK, "The script check found nothing important"))
    s = structure.view(d)
    if s.get("applies") and s.get("check"):
        missing = [f"Turn not found: {t['name']}" for t in (s.get("review") or {}).get("turns", []) if not t.get("found")]
        notes = s["check"]["notes"] + missing
        out.append(_item("Story structure", LOOK if notes else OK,
                         f"{len(notes)} thing(s) to look at" if notes else "Nothing counted against it", notes, "script"))
    return out


def _pictures(d: dict) -> List[dict]:
    r = continuity.report(d)
    found = [f"Shot {f['shot']}: {f['title']} - {f['detail']}" for f in r["findings"]]
    changed = [f"Scene {c['scene']}, {c['what']}: {c['detail']}" for c in r["changes"] if c["kind"] != "replaced"]
    framing = [f"Scene {s['scene']}: {n}" for s in r["framing"]["scenes"] for n in s["notes"]]
    out = []
    rows = found + changed
    out.append(_item("Continuity", LOOK if rows else OK, f"{len(rows)} mismatch(es)" if rows else "No mismatch found", rows,
                     "continuity"))
    if r["not_checked"]:
        out.append(_item("Continuity", LOOK, f"{r['not_checked']} of {r['shots']} pictures were not inspected", tab="continuity"))
    if framing:
        out.append(_item("Framing", LOOK, f"{len(framing)} repetitive framing point(s)", framing, "continuity"))
    return out


def _speech(d: dict) -> List[dict]:
    v = speech_check.view(d)
    got = v["result"]
    if got and v["current"]:
        rows = [f"Scene {f['scene']}, line {f['line'] + 1}: {f['written']}" for f in got["flagged"]]
        return [_item("Captions", LOOK if rows else OK, f"{len(rows)} line(s) to listen to" if rows
                      else "The voice sounded like the captions", rows, "voice")]
    why = "the recordings changed since it ran" if got else "it has not run" if v["available"] else "the speech model is not set up"
    return [_item("Captions", LOOK, f"Voice against captions is not checked: {why}", tab="voice")]


def report(d: dict) -> dict:
    items = _video(d) + _files(d) + _script(d)
    if (d.get("script") or {}).get("scenes"):
        items += _pictures(d) + _speech(d)
    blockers = sum(1 for i in items if i["state"] == BLOCK)
    looks = sum(1 for i in items if i["state"] == LOOK)
    order = {BLOCK: 0, LOOK: 1, OK: 2}
    return {"ready": not blockers, "blockers": blockers, "look": looks, "items": sorted(items, key=lambda i: order[i["state"]])}
