"""Steps 4-5 - style reference, character sheets, the test image and all shot images."""
import math
import shutil
from pathlib import Path
from typing import List, Optional

from app.ai import gemini
from app.ai import llm
from app.studio import series
from app.studio import storage
from app.core.config import (IMAGE_CONCURRENCY, VEO_DURATIONS,
                     VEO_MAX_SECONDS)
from app.core.errors import GenerationBlocked
from app.pipeline.assemble import design_sound
from app.pipeline.jobs import _channel_brief, _log, _p, _parallel, _progress, _update_shot, approve, delete_rejected


def plan_and_test_image(slug: str) -> None:
    d = storage.load(slug)
    pdir = _p(slug)

    # --- 4a. shot count from the measured narration, then Gemini writes the shots
    specs = []
    for sc in d["script"]["scenes"]:
        n = max(1, math.ceil(sc["scene_duration"] / VEO_MAX_SECONDS))
        per = sc["scene_duration"] / n
        clip_len = next((x for x in VEO_DURATIONS if x >= per), VEO_MAX_SECONDS)
        specs.append({"scene_id": sc["id"], "narration_hi": sc["narration_hi"], "visual_en": sc["visual_en"],
                      "characters": sc.get("characters", []), "duration_seconds": round(sc["audio_duration"], 1),
                      "n_shots": n, "_clip_len": clip_len})
    _progress(slug, 0, 3, "Gemini is planning the scenes and shots…")
    planned = llm.plan_shots(d["script"], [{k: v for k, v in s.items() if not k.startswith("_")} for s in specs],
                             genre=d["settings"].get("genre", ""), channel_brief=_channel_brief(d))

    def fn_shots(data):
        for spec in specs:
            sc = next(x for x in data["script"]["scenes"] if x["id"] == spec["scene_id"])
            sc["shots"] = [{
                "id": f"{sc['id']}{chr(97 + j)}", "scene": sc["id"], "part": j + 1,
                "image_prompt_en": sh["image_prompt_en"], "motion_prompt_en": sh["motion_prompt_en"],
                "narration_part": sh.get("narration_part", ""), "continuity": sh.get("continuity", ""),
                "duration": spec["_clip_len"],
                "image": None, "image_status": "pending", "clip": None, "clip_status": "pending", "error": None,
            } for j, sh in enumerate(planned[spec["scene_id"]])]
        data["stage"] = "test_image"
    storage.update(slug, fn_shots)
    design_sound(slug)
    d = storage.load(slug)
    write_scene_plan(slug, d)
    _log(slug, f"Scene plan written: {len(storage.all_shots(d))} shots → production/scene-plan.md")

    # --- 4b. character reference sheets (keep characters consistent)
    chars = d["script"].get("characters", [])
    style = series.asset(d, "style")
    if style and not d.get("style_ref"):  # a later part: the look approved in part 1
        dst = pdir / "images" / f"style-ref{style.suffix}"
        shutil.copyfile(style, dst)
        storage.update(slug, lambda x: x.__setitem__("style_ref", storage.rel(dst, slug, bust=False)))
    for i, ch in enumerate(chars):
        _progress(slug, 1, 3, f"Designing character {i + 1}/{len(chars)}: {ch['name']}")
        out = pdir / "images" / f"char-{ch['id']}.png"
        sheet = series.asset(d, f"char-{ch['id']}")
        if sheet:  # drawn in an earlier part - reuse it so the character looks the same
            shutil.copyfile(sheet, out)
        else:
            gemini.image(
                f"{d['script']['style_bible']}\n\nCharacter design reference sheet of {ch['description_en']}. "
                f"Full body, front view and three-quarter view side by side, neutral pose, plain light background.",
                out)
            series.save_asset(d, f"char-{ch['id']}", out)

        def fn_c(data, cid=ch["id"], out=out):
            c = next(x for x in data["script"]["characters"] if x["id"] == cid)
            c["ref_image"] = storage.rel(out, slug, bust=False)
        storage.update(slug, fn_c)

    # --- 4c. one representative test image (first shot that shows a character, else the first shot)
    shots = storage.all_shots(storage.load(slug))
    test = next((s for s in shots if storage.find_scene_of_shot(d, s["id"]).get("characters")), shots[0])
    storage.update(slug, lambda x: x.__setitem__("test", {"image": {"shot_id": test["id"], "n": 0}}))
    make_test_image(slug)


def write_scene_plan(slug: str, d: dict) -> None:
    from app.core.config import FPS, HEIGHT, WIDTH
    sc_ = d["script"]
    out = ["# Scene plan", "", f"Video: {sc_['title_hi']} ({sc_['title_en']})",
           f"Aspect ratio / resolution: 16:9, {WIDTH}x{HEIGHT} @ {FPS}fps", f"Visual style: {sc_['style_bible']}", ""]
    chars = {c["id"]: c for c in sc_.get("characters", [])}
    for sc in sc_["scenes"]:
        snd = sc.get("sound") or {}
        out += [f"## Scene {sc['id']:03} - {sc.get('audio_duration', 0):.1f}s narration "
                f"(+{sc.get('scene_duration', 0) - sc.get('audio_duration', 0):.1f}s pause)", "",
                f"Background sound: {snd.get('mood', '-')} - "
                + (", ".join(f"{l['id']} ({l['volume']:.1f})" for l in snd.get("layers", [])) or "none"), "",
                f"Narration: {sc['narration_hi']}", "", f"Visual: {sc['visual_en']}",
                f"Characters: {', '.join(chars[c]['name'] for c in sc.get('characters', []) if c in chars) or 'none'}", ""]
        for sh in sc.get("shots", []):
            out += [f"### {storage.shot_stem(sh)} (shot {sh['id']}, {sh['duration']}s clip) - still image + generated video",
                    f"- Narration covered: {sh.get('narration_part', '')}",
                    f"- First frame: {sh['image_prompt_en']}", f"- Motion / camera: {sh['motion_prompt_en']}",
                    f"- Continuity: {sh.get('continuity', '')}", ""]
    (_p(slug) / "production" / "scene-plan.md").write_text("\n".join(out), encoding="utf-8")


def _scene_context(d: dict, shot: dict) -> str:
    scene = storage.find_scene_of_shot(d, shot["id"])
    return (f"Style: {d['script']['style_bible']}\nScene visual: {scene['visual_en']}\n"
            f"Narration for this shot: {shot.get('narration_part') or scene['narration_hi']}")


def _image_refs(d: dict, slug: str, shot: dict, out: Path) -> List[Path]:
    pdir = _p(slug)
    scene = storage.find_scene_of_shot(d, shot["id"])
    refs = [pdir / c["ref_image"] for c in d["script"].get("characters", [])
            if c["id"] in scene.get("characters", []) and c.get("ref_image")]
    style = d.get("style_ref")
    if style and (pdir / style) != out and (pdir / style).exists():
        refs.append(pdir / style)  # the approved test image sets the look for every other image
    return refs


def _draw(slug: str, shot_id: str, out: Path) -> None:
    """Draw one shot's first frame to `out` (safety-rewrites the prompt once if blocked)."""
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    refs = _image_refs(d, slug, shot, out)
    try:
        gemini.image(f"{d['script']['style_bible']}\n\n{shot['image_prompt_en']}", out, refs=refs)
    except GenerationBlocked as e:
        safer = llm.rewrite_prompt_safe(shot["image_prompt_en"], str(e))
        gemini.image(f"{d['script']['style_bible']}\n\n{safer}", out, refs=refs)
        _update_shot(slug, shot_id, image_prompt_en=safer)
        _log(slug, f"Shot {shot_id}: image prompt rewritten after a safety block")


def _maybe_revise(slug: str, shot_id: str, kind: str, feedback: str, prompt: Optional[str]) -> None:
    """Apply the creator's edited prompt and/or let Gemini revise it from their feedback."""
    key = "image_prompt_en" if kind == "image" else "motion_prompt_en"
    if prompt:
        _update_shot(slug, shot_id, **{key: prompt.strip()})
    if feedback:
        d = storage.load(slug)
        shot = storage.find_shot(d, shot_id)
        new = llm.revise_prompt(kind, shot[key], feedback, _scene_context(d, shot))
        _update_shot(slug, shot_id, **{key: new})
        _log(slug, f"Shot {shot_id}: Gemini revised the {kind} prompt from feedback: {feedback[:150]}")


def make_test_image(slug: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    d = storage.load(slug)
    t = d["test"]["image"]
    if t.get("file"):  # previous attempt was rejected
        delete_rejected(slug, t["file"], f"test image #{t['n']}")
    _maybe_revise(slug, t["shot_id"], "image", feedback, prompt)
    n = t["n"] + 1
    out = _p(slug) / "images" / f"image-test-{n:02}.png"
    storage.update(slug, lambda x: x["test"]["image"].update(n=n, file=None, status="running"))
    _progress(slug, 2, 3, f"Drawing test image #{n} (shot {t['shot_id']})…")
    try:
        _draw(slug, t["shot_id"], out)
    except Exception:
        storage.update(slug, lambda x: x["test"]["image"].update(status="failed"))
        raise
    storage.update(slug, lambda x: x["test"]["image"].update(file=storage.rel(out, slug), status="ready"))
    _log(slug, f"Test image #{n} generated for shot {t['shot_id']}: images/{out.name}")


def approve_test_image(slug: str) -> List[str]:
    """Test image becomes that shot's image and the style reference. Returns the remaining shot ids."""
    d = storage.load(slug)
    t = d["test"]["image"]
    shot = storage.find_shot(d, t["shot_id"])
    dst = storage.image_file(slug, shot)
    (_p(slug) / t["file"].split("?")[0]).replace(dst)
    _update_shot(slug, shot["id"], image=storage.rel(dst, slug), image_status="done", error=None)

    def fn(x):
        if not (x.get("style_ref") and "style-ref" in x["style_ref"]):  # later parts keep part 1's look
            x["style_ref"] = storage.rel(dst, slug, bust=False)
        x["test"]["image"].update(status="approved", file=None)
        x["stage"] = "images"
    storage.update(slug, fn)
    if not series.asset(d, "style"):
        series.save_asset(d, "style", dst)
    approve(slug, "test_image", f"(shot {shot['id']}, attempt #{t['n']})")
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s["id"] != shot["id"]]


def _render_image(slug: str, shot_id: str) -> None:
    shot = storage.find_shot(storage.load(slug), shot_id)
    out = storage.image_file(slug, shot)
    _draw(slug, shot_id, out)
    _update_shot(slug, shot_id, image=storage.rel(out, slug), image_status="done", error=None)


def generate_images(slug: str, shot_ids: List[str]) -> None:
    for sid in shot_ids:
        _update_shot(slug, sid, image_status="running")
    _parallel(slug, shot_ids, _render_image, IMAGE_CONCURRENCY, "Drawing images", "image_status")
    _log(slug, f"Images generated for {len(shot_ids)} shot(s)")


def reject_image_now(slug: str, shot_id: str) -> None:
    """Delete the rejected image (and the clip made from it) immediately."""
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    delete_rejected(slug, shot.get("image"), f"image of shot {shot_id}")
    if shot.get("clip"):
        delete_rejected(slug, shot["clip"], f"clip of shot {shot_id} (its image was rejected)")
    _update_shot(slug, shot_id, image=None, image_status="running", clip=None, clip_status="pending", error=None)


def regenerate_image(slug: str, shot_id: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    try:
        _maybe_revise(slug, shot_id, "image", feedback, prompt)
        _render_image(slug, shot_id)
    except Exception as e:
        _update_shot(slug, shot_id, image_status="failed", error=str(e)[:400])
        raise
    _log(slug, f"Shot {shot_id}: image regenerated")


def pending_images(slug: str) -> List[str]:
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s.get("image_status") != "done"]


def _resume_test_image(slug: str) -> None:
    d = storage.load(slug)
    t = (d.get("test") or {}).get("image")
    if not t:
        shots = storage.all_shots(d)
        storage.update(slug, lambda x: x.__setitem__("test", {"image": {"shot_id": shots[0]["id"], "n": 0}}))
    chars = [c for c in d["script"].get("characters", []) if not c.get("ref_image")]
    if chars:  # interrupted while drawing character sheets
        plan_chars_only(slug, chars)
    make_test_image(slug)


def plan_chars_only(slug: str, chars: List[dict]) -> None:
    d = storage.load(slug)
    for ch in chars:
        out = _p(slug) / "images" / f"char-{ch['id']}.png"
        gemini.image(f"{d['script']['style_bible']}\n\nCharacter design reference sheet of {ch['description_en']}. "
                     f"Full body, front view and three-quarter view side by side, neutral pose, plain light background.",
                     out)

        def fn_c(data, cid=ch["id"], out=out):
            next(x for x in data["script"]["characters"] if x["id"] == cid)["ref_image"] = storage.rel(out, slug, bust=False)
        storage.update(slug, fn_c)
