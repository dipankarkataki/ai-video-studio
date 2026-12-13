"""Editing, adding and removing scenes after the script is approved."""
import json
from typing import List, Optional

from app.studio import dialogue
from app.studio import genres
from app.ai import llm
from app.media import sounds
from app.studio import assets, storage, takes
from app.core.config import STILLS_MODE
from app.pipeline.images import _saved, framing_fields, generate_images, write_scene_plan
from app.studio import world
from app.pipeline.jobs import _channel_brief, _log, _p, _set_job, delete_rejected, shots_for
from app.pipeline.script import script_markdown
from app.pipeline.voice import record_voice


EDITABLE_STAGES = ("voice", "images", "clips", "review")


def _scene_start(d: dict, scene_id: int) -> float:
    """Where a scene begins in the story (seconds)."""
    t = 0.0
    for x in d["script"]["scenes"]:
        if x["id"] == scene_id:
            break
        t += float(x.get("scene_duration") or 0)
    return t


def _keep_style_ref(slug: str, sc: dict) -> None:
    """The approved test image is the style reference for every image. If it belongs to a scene that is being
    removed or redrawn, keep a copy so new images still match the look."""
    d = storage.load(slug)
    ref = d.get("style_ref")
    if not ref or not any(sh.get("image") and sh["image"].split("?")[0] == ref for sh in sc.get("shots") or []):
        return
    src = _p(slug) / ref
    if src.exists():
        dst = _p(slug) / "images" / f"style-ref{src.suffix}"
        assets.put(src, dst)
        storage.update(slug, lambda x: x.__setitem__("style_ref", storage.rel(dst, slug, bust=False)))


def _delete_scene_media(slug: str, sc: dict, why: str, audio: bool = True) -> None:
    with assets.writing(slug, takes.scene_slots(sc)[0 if audio else 1:]):
        _remove_scene_media(slug, sc, why, audio)


def _remove_scene_media(slug: str, sc: dict, why: str, audio: bool) -> None:
    _keep_style_ref(slug, sc)
    if audio:
        delete_rejected(slug, sc.get("audio"), f"voice-over of scene {sc['id']} ({why})")
    for sh in sc.get("shots") or []:
        delete_rejected(slug, sh.get("image"), f"image of shot {sh['id']} ({why})")
        delete_rejected(slug, sh.get("clip"), f"clip of shot {sh['id']} ({why})")


def _after_scene_change(slug: str) -> None:
    """Keep the record, the approved script and the scene plan in step, and mark the review copy out of date."""
    def fn(x):
        if x.get("final"):
            x["final"]["stale"] = True
        x.pop("preview", None)
    storage.update(slug, fn)
    d = storage.load(slug)
    (_p(slug) / "script").mkdir(exist_ok=True)
    (_p(slug) / "script" / "script-approved.md").write_text(script_markdown(d["script"], d.get("research")),
                                                            encoding="utf-8")
    if any(sc.get("shots") for sc in d["script"]["scenes"]):
        write_scene_plan(slug, d)


def _replan_scene(slug: str, scene_id: int) -> None:
    """New shots for one scene (from its measured voice length), its background sound, then its images."""
    d = storage.load(slug)
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    assets.require_unlocked(slug, takes.scene_slots(sc)[1:], f"A new shot plan for scene {scene_id}")
    _delete_scene_media(slug, sc, "scene re-planned", audio=False)
    n, clip_len = shots_for(sc["scene_duration"], d["settings"], start=_scene_start(d, scene_id))
    spec = {"scene_id": sc["id"], "narration_hi": sc["narration_hi"], "visual_en": sc["visual_en"],
            "characters": sc.get("characters", []), "duration_seconds": round(sc["audio_duration"], 1), "n_shots": n}
    _set_job(slug, message=f"Planning the shots for scene {scene_id}…")
    planned = llm.plan_shots(d["script"], [spec], genre=d["settings"].get("genre", ""),
                             channel_brief=_channel_brief(d), **_saved(d))[sc["id"]]
    try:
        snd = llm.design_sound({**d["script"], "scenes": [sc]}, d["settings"].get("genre", ""),
                               sounds.catalog()).get(sc["id"])
    except Exception:  # noqa: BLE001 - background sound is a bonus
        snd = None

    def fn(x):
        s = next(y for y in x["script"]["scenes"] if y["id"] == scene_id)
        s["shots"] = [{
            "id": f"{scene_id}{chr(97 + j)}", "scene": scene_id, "part": j + 1,
            "image_prompt_en": sh["image_prompt_en"], "motion_prompt_en": sh["motion_prompt_en"],
            "narration_part": sh.get("narration_part", ""), "continuity": sh.get("continuity", ""),
            "ledger": world.resolve(x, sh.get("ledger")), **framing_fields(sh, x["script"]), "duration": clip_len, "image": None, "image_status": "pending", "clip": None, "clip_status": "pending",
            "error": None} for j, sh in enumerate(planned)]
        s["sound"] = snd or s.get("sound") or {"layers": [], "mood": ""}
    storage.update(slug, fn)
    ids = [f"{scene_id}{chr(97 + j)}" for j in range(len(planned))]
    generate_images(slug, ids)
    if not STILLS_MODE:
        _log(slug, f"Scene {scene_id}: new shots need video clips - use 'Make missing clips' (paid) or they "
                   "fall back to a zoom/pan on the image")


def _beat_key(beats: List[dict]) -> str:
    return json.dumps([{k: v for k, v in b.items() if k != "resolved"} for b in beats or []], ensure_ascii=False,
                      sort_keys=True)


def _merge_resolved(old: List[dict], new: List[dict]) -> List[dict]:
    """Keep the sound files already found for effects that didn't change."""
    found = {b["sound_en"]: b.get("resolved") for b in old or [] if b.get("kind") == "sfx" and b.get("resolved")}
    for b in new:
        if b["kind"] == "sfx" and b["sound_en"] in found:
            b["resolved"] = found[b["sound_en"]]
    return new


def _changes(d: dict, sc: dict, narration_hi, visual_en, beats, space) -> tuple:
    """(beats to use, is the space new, are the spoken words new, is the visual new)."""
    char_ids = [c["id"] for c in d["script"].get("characters", [])]
    if beats is not None:
        beats = dialogue.clean(beats, char_ids)
    elif narration_hi is not None and narration_hi.strip() and narration_hi.strip() != sc["narration_hi"]:
        beats = [{"kind": "line", "speaker": dialogue.NARRATOR, "text_hi": narration_hi.strip(), "emotion": ""}]
    new_space = space in dialogue.SPACES and space != (sc.get("space") or "none")
    if new_space and not beats:
        beats = dialogue.beats_of(sc)
    new_text = bool(beats) and (_beat_key(beats) != _beat_key(dialogue.beats_of(sc)) or new_space)
    new_visual = visual_en is not None and visual_en.strip() != sc.get("visual_en", "")
    return beats, new_space, new_text, new_visual


def remade_by_edit(d: dict, scene_id: int, narration_hi=None, visual_en=None, redraw_images: bool = False,
                   beats=None, space=None) -> List[str]:
    """The working files this edit would record or draw again (for locks and confirmation, before anything changes)."""
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    _beats, _space, new_text, new_visual = _changes(d, sc, narration_hi, visual_en, beats, space)
    out = [takes.scene_voice(scene_id)] if new_text or not sc.get("audio") else []
    # with AI video, a new length can mean a new number of shots, and so a new plan
    if d["stage"] != "voice" and (redraw_images or new_visual or (new_text and not STILLS_MODE)):
        out += takes.scene_slots(sc)[1:]
    return out


def edit_scene(slug: str, scene_id: int, narration_hi: Optional[str], visual_en: Optional[str],
               redraw_images: bool = False, beats: Optional[List[dict]] = None,
               space: Optional[str] = None) -> None:
    d = storage.load(slug)
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    assets.require_unlocked(slug, remade_by_edit(d, scene_id, narration_hi, visual_en, redraw_images, beats, space),
                            f"Scene {scene_id}")
    beats, new_space, new_text, new_visual = _changes(d, sc, narration_hi, visual_en, beats, space)
    wpm = genres.get(d["settings"].get("genre"))["wpm"]

    def fn(x):
        s = next(y for y in x["script"]["scenes"] if y["id"] == scene_id)
        if new_text:
            s["beats"] = _merge_resolved(s.get("beats"), beats)
            dialogue.sync(s, wpm)
        if new_space:
            s["space"] = space
        if new_visual:
            s["visual_en"] = visual_en.strip()
    storage.update(slug, fn)
    _log(slug, f"USER edited scene {scene_id}: " + ", ".join(
        k for k, v in (("narration", new_text), ("visual", new_visual), ("redraw images", redraw_images)) if v))
    if new_text or not sc.get("audio"):
        record_voice(slug, [scene_id])
    d = storage.load(slug)
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    if d["stage"] != "voice":
        # the AI-video path needs the right number of clips for the new length; stills just stretch to fit
        n_needed = shots_for(sc["scene_duration"], d["settings"], start=_scene_start(d, scene_id))[0]
        if redraw_images or new_visual or not sc.get("shots") or (not STILLS_MODE and n_needed != len(sc["shots"])):
            _replan_scene(slug, scene_id)
    _after_scene_change(slug)


def delete_scene(slug: str, scene_id: int) -> None:
    d = storage.load(slug)
    if len(d["script"]["scenes"]) <= 1:
        raise ValueError("A video needs at least one scene")
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    assets.require_unlocked(slug, takes.scene_slots(sc), f"Remove scene {scene_id}")
    _delete_scene_media(slug, sc, "scene removed")
    storage.update(slug, lambda x: x["script"].__setitem__(
        "scenes", [y for y in x["script"]["scenes"] if y["id"] != scene_id]))
    _log(slug, f"USER removed scene {scene_id}")
    _after_scene_change(slug)


def add_scene(slug: str, after_id: Optional[int], narration_hi: str, visual_en: str,
              beats: Optional[List[dict]] = None, space: Optional[str] = None) -> int:
    """Insert a new scene (after `after_id`, or at the start when None). Returns its id; the voice-over and,
    past the voice stage, its shots and images are made by `fill_new_scene`."""
    holder = {}

    def fn(x):
        scenes = x["script"]["scenes"]
        new_id = max((s["id"] for s in scenes), default=0) + 1
        pos = 0 if after_id is None else next(i for i, s in enumerate(scenes) if s["id"] == after_id) + 1
        b = dialogue.clean(beats, [c["id"] for c in x["script"].get("characters", [])]) if beats else [
            {"kind": "line", "speaker": dialogue.NARRATOR, "text_hi": narration_hi.strip(), "emotion": ""}]
        new = {"id": new_id, "narration_hi": narration_hi.strip(), "visual_en": visual_en.strip(),
               "characters": [], "fact_ids": [], "beats": b,
               "space": space if space in dialogue.SPACES else "none"}
        dialogue.sync(new, genres.get(x["settings"].get("genre"))["wpm"])
        scenes.insert(pos, new)
        holder["id"] = new_id
    storage.update(slug, fn)
    _log(slug, f"USER added scene {holder['id']}" + (f" after scene {after_id}" if after_id else " at the start"))
    return holder["id"]


def fill_new_scene(slug: str, scene_id: int) -> None:
    record_voice(slug, [scene_id])
    if storage.load(slug)["stage"] != "voice":
        _replan_scene(slug, scene_id)
    _after_scene_change(slug)
