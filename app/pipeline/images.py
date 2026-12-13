"""Steps 4-5 - style reference, character sheets, the test image and all shot images."""
import shutil
from pathlib import Path
from typing import List, Optional

from app.ai import gemini, inspect
from app.ai import llm
from app.studio import lessons
from app.studio import series
from app.studio import storage
from app.core.config import IMAGE_CONCURRENCY
from app.core.errors import GenerationBlocked
from app.pipeline.assemble import design_sound
from app.pipeline.jobs import (_channel_brief, _log, _p, _parallel, _progress, _update_shot, approve, delete_rejected,
                               shots_for)


def plan_and_test_image(slug: str) -> None:
    d = storage.load(slug)
    pdir = _p(slug)

    # --- 4a. shot count from the measured narration, then Gemini writes the shots
    specs, at = [], 0.0
    for sc in d["script"]["scenes"]:
        n, clip_len = shots_for(sc["scene_duration"], d["settings"], start=at)
        at += sc["scene_duration"]
        specs.append({"scene_id": sc["id"], "narration_hi": sc["narration_hi"], "visual_en": sc["visual_en"],
                      "characters": sc.get("characters", []), "duration_seconds": round(sc["audio_duration"], 1),
                      "n_shots": n, "_clip_len": clip_len})
    _progress(slug, 0, 3, "Gemini is planning the scenes and shots…")
    planned = llm.plan_shots(d["script"], [{k: v for k, v in s.items() if not k.startswith("_")} for s in specs],
                             genre=d["settings"].get("genre", ""),
                             channel_brief="\n\n".join(x for x in (_channel_brief(d), lessons.for_prompt("pictures")) if x))

    def fn_shots(data):
        for spec in specs:
            sc = next(x for x in data["script"]["scenes"] if x["id"] == spec["scene_id"])
            sc["shots"] = [{
                "id": f"{sc['id']}{chr(97 + j)}", "scene": sc["id"], "part": j + 1,
                "image_prompt_en": sh["image_prompt_en"], "motion_prompt_en": sh["motion_prompt_en"],
                "narration_part": sh.get("narration_part", ""), "continuity": sh.get("continuity", ""),
                "ledger": sh.get("ledger"), **framing_fields(sh, data["script"]),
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
        _draw_character(slug, d, ch)

    # --- 4c. one representative test image (first shot that shows a character, else the first shot)
    shots = storage.all_shots(storage.load(slug))
    test = next((s for s in shots if storage.find_scene_of_shot(d, s["id"]).get("characters")), shots[0])
    storage.update(slug, lambda x: x.__setitem__("test", {"image": {"shot_id": test["id"], "n": 0}}))
    make_test_image(slug)


def framing_fields(sh: dict, script: dict) -> dict:
    """Who is in the picture (known character ids, each once), unnamed extras and the real setting."""
    known = {c["id"] for c in script.get("characters", [])}
    people = list(dict.fromkeys(c for c in (sh.get("people_in_frame") or []) if c in known))
    from app.studio.assembly_guide import CAMERAS
    return {"people_in_frame": people, "extra_people": max(0, int(sh.get("extra_people") or 0)),
            "setting": str(sh.get("setting") or "")[:300],
            "camera": sh.get("camera") if sh.get("camera") in CAMERAS else None}      # the planner's camera move (None = the editor decides)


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


def _visible(d: dict, shot: dict) -> List[str]:
    """The characters really in this picture: the shot's own list (planned per shot) - not everyone in the scene,
    which made the model draw extra people or the same person twice."""
    if "people_in_frame" in shot:
        return list(shot["people_in_frame"])
    return list(storage.find_scene_of_shot(d, shot["id"]).get("characters", []))


def _image_refs(d: dict, slug: str, shot: dict, out: Path) -> List[tuple]:
    pdir = _p(slug)
    chars = {c["id"]: c for c in d["script"].get("characters", [])}
    vis = [c for c in _visible(d, shot) if c in chars and chars[c].get("ref_image")]
    refs = [(f"character:{chars[c]['name']}", pdir / chars[c]["ref_image"]) for c in vis]
    if len(vis) <= 2:   # the expression sheets keep faces steady; with a crowd of references they'd only dilute it
        refs += [(f"expressions:{chars[c]['name']}", pdir / chars[c]["face_image"]) for c in vis
                 if chars[c].get("face_image") and (pdir / chars[c]["face_image"]).exists()]
    chars_only = [r for r in refs if r[0].startswith(("character:", "expressions:"))]
    if len(chars_only) > MAX_CHARACTER_REFS:        # keep each character's turnaround sheet first, then faces
        keep = chars_only[:MAX_CHARACTER_REFS]
        refs = [r for r in refs if r not in chars_only or r in keep]
    style = d.get("style_ref")
    if style and (pdir / style) != out and (pdir / style).exists():
        refs.append(("style", pdir / style))  # the approved test image sets the look for every other image
    return refs


def ledger_line(ledger: Optional[dict], names: dict) -> str:
    """The scene's continuity ledger as one line for the picture prompt (only the people who are in this picture)."""
    if not ledger:
        return ""
    bits = []
    if ledger.get("location"):
        bits.append(f"place: {ledger['location']}")
    if ledger.get("time_of_day"):
        bits.append(f"time and light: {ledger['time_of_day']}")
    if ledger.get("props"):
        bits.append("props that must stay: " + ", ".join(ledger["props"][:8]))
    wear = [f"{names[w['character']]} wears {w['outfit']}" for w in ledger.get("wardrobe") or [] if w.get("character") in names]
    if wear:
        bits.append("; ".join(wear))
    return ("Continuity with the other pictures of this scene - keep exactly: " + "; ".join(bits) + ".") if bits else ""


def _shot_prompt(d: dict, shot: dict, body: str, avoid: str = "") -> str:
    """Style + the shot: the main characters exact (each once, as on their sheet), background people only as
    ambience (any number - never worth a redraw), and the real setting spelled out."""
    chars = {c["id"]: c for c in d["script"].get("characters", [])}
    people = [chars[c] for c in _visible(d, shot) if c in chars]
    extra = int(shot.get("extra_people") or 0)
    lines = [d["script"]["style_bible"], "", body]
    if "people_in_frame" in shot:
        if not people and not extra:
            lines.append("\nNo people in this picture.")
        if people:
            who = "; ".join(f"{c['name']}: {c['description_en']}" for c in people)
            n = len(people)
            lines.append(f"\nMain {'character' if n == 1 else 'characters'} in the picture: {who}. Each appears exactly once "
                         "and looks exactly like their character sheet (face, hair, build, wardrobe, colours).")
        if extra:
            lines.append(("Background people only for atmosphere (any number, " if people else
                          "Only unnamed people for atmosphere (any number, ")
                         + "secondary, nobody resembling a main character).")
    if shot.get("setting"):
        lines.append(f"Setting and its only light sources: {shot['setting']}. Nothing that doesn't belong there.")
    led = ledger_line(shot.get("ledger"), {c["id"]: c["name"] for c in people})
    if led:
        lines.append(led)
    if avoid:
        lines.append(f"A previous attempt had these problems - avoid them: {avoid}")
    return "\n".join(lines)


def detail_for(d: dict, shot: dict) -> str:
    """The picture size to ask for ("2K" or "" for the model's default), from the Picture detail setting."""
    from app.studio import prefs
    mode = prefs.for_video(d, "IMAGE_DETAIL")
    scenes = (d.get("script") or {}).get("scenes") or []
    first = scenes[0]["id"] if scenes else None
    return "2K" if mode == "all" or (mode == "opening" and shot.get("scene") == first) else ""


MAX_CHARACTER_REFS = 4      # the image models take up to 4 character pictures; more are ignored or rejected


def _draw(slug: str, shot_id: str, out: Path, avoid: str = "", fresh: bool = False) -> None:
    """Draw one shot's first frame to `out` (safety-rewrites the prompt once if blocked). The same request as before
    comes from the picture memory for free; fresh=True (the creator asked for a new take) always draws."""
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    refs = _image_refs(d, slug, shot, out)
    try:
        gemini.image(_shot_prompt(d, shot, shot["image_prompt_en"], avoid), out, refs=refs, fresh=fresh, size=detail_for(d, shot))
    except GenerationBlocked as e:
        safer = llm.rewrite_prompt_safe(shot["image_prompt_en"], str(e))
        gemini.image(_shot_prompt(d, shot, safer, avoid), out, refs=refs, fresh=fresh, size=detail_for(d, shot))
        _update_shot(slug, shot_id, image_prompt_en=safer)
        _log(slug, f"Shot {shot_id}: image prompt rewritten after a safety block")


def image_or_reword(slug: str, what: str, prompt: str, out: Path, **kw) -> None:
    """A picture that was blocked or not returned is asked for once more with a reworded prompt."""
    try:
        gemini.image(prompt, out, **kw)
    except GenerationBlocked as e:
        gemini.image(llm.rewrite_prompt_safe(prompt, str(e)), out, **kw)
        _log(slug, f"{what}: drawn after rewording the prompt")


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
    retake = bool(t.get("file"))
    if retake:  # previous attempt was rejected
        delete_rejected(slug, t["file"], f"test image #{t['n']}")
    _maybe_revise(slug, t["shot_id"], "image", feedback, prompt)
    n = t["n"] + 1
    out = _p(slug) / "images" / f"image-test-{n:02}.png"
    storage.update(slug, lambda x: x["test"]["image"].update(n=n, file=None, status="running"))
    _progress(slug, 2, 3, f"Drawing test image #{n} (shot {t['shot_id']})…")
    try:
        _draw(slug, t["shot_id"], out, fresh=retake)
        qa = inspect_and_fix(slug, t["shot_id"], out)
    except Exception:
        storage.update(slug, lambda x: x["test"]["image"].update(status="failed"))
        raise
    storage.update(slug, lambda x: x["test"]["image"].update(file=storage.rel(out, slug), status="ready"))
    _update_shot(slug, t["shot_id"], focus=qa.get("focus", []))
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


def inspect_and_fix(slug: str, shot_id: str, out: Path) -> dict:
    """The picture inspector looks at a fresh picture; a serious problem (same person twice, wrong head count,
    a prop that doesn't belong, text…) is redrawn ONCE automatically. Returns the inspection (with focal points)."""
    d = storage.load(slug)
    from app.studio import prefs
    if not prefs.for_video(d, "INSPECT_PICTURES"):
        return {"ok": True, "focus": []}
    shot = storage.find_shot(d, shot_id)
    chars = {c["id"]: c["name"] for c in d["script"].get("characters", [])}
    args = (shot["image_prompt_en"], shot.get("setting", ""), [chars.get(c, c) for c in _visible(d, shot)],
            int(shot.get("extra_people") or 0))
    sheets = [(n, p) for n, p in ((lab.split(":", 1)[1], p) for lab, p in _image_refs(d, slug, shot, out)
                                  if lab.startswith("character:"))]
    same = _same_as_other_shots(slug, d, shot_id, out)       # free local check, before the paid inspector
    dup_fix = ""
    if same:
        dup_fix = (f"too similar to the picture of shot {same[0]} - show a clearly different shot size, camera angle "
                   "and focal subject")
        _log(slug, f"Shot {shot_id}: almost the same picture as shot {same[0]} - redrawing once with a different framing")
        _draw(slug, shot_id, out, avoid=dup_fix)
        if _same_as_other_shots(slug, d, shot_id, out):
            _log(slug, f"Shot {shot_id}: still similar to shot {same[0]} - kept; you can ask for a new take")
    qa = _inspect(out, args, sheets)
    if not qa["ok"]:
        _log(slug, f"Shot {shot_id}: inspector found {qa['fix'][:200]} - redrawing once")
        from app.studio import growth
        growth.learn_from_inspector(qa["problems"])   # recurring problems become studio-wide picture rules
        first = qa["fix"]
        _draw(slug, shot_id, out, avoid=first)
        qa = _inspect(out, args, sheets)
        qa["auto_fixed"] = first
    if dup_fix:
        qa["auto_fixed"] = "; ".join(x for x in (dup_fix, qa.get("auto_fixed")) if x)
    return qa


def _same_as_other_shots(slug: str, d: dict, shot_id: str, out: Path) -> List[str]:
    """Ids of this video's other finished pictures that look almost identical to this one (local, free)."""
    from app.ai import local_checks
    others = [(s["id"], storage.image_file(slug, s)) for s in storage.all_shots(d)
              if s["id"] != shot_id and s.get("image_status") == "done"]
    return local_checks.near_duplicates(out, others)


def _inspect(out: Path, args: tuple, sheets: List[tuple]) -> dict:
    """The inspector's verdict - remembered per picture, so a reused picture isn't inspected (paid) twice."""
    from app.ai import picture_memory
    k = picture_memory.inspection_key(out, args, [(n, picture_memory._file_sha(p)) for n, p in sheets])
    old = picture_memory.recall_inspection(k)
    if old is not None:
        return old
    qa = inspect.check(out, *args, sheets=sheets) if sheets else inspect.check(out, *args)
    picture_memory.remember_inspection(k, qa)
    return qa


def _render_image(slug: str, shot_id: str, fresh: bool = False) -> None:
    shot = storage.find_shot(storage.load(slug), shot_id)
    out = storage.image_file(slug, shot)
    _draw(slug, shot_id, out, fresh=fresh)
    qa = inspect_and_fix(slug, shot_id, out)
    _update_shot(slug, shot_id, image=storage.rel(out, slug), image_status="done", error=None,
                 focus=qa.get("focus", []), qa={k: qa[k] for k in ("ok", "fix", "auto_fixed") if qa.get(k) is not None})


def generate_images(slug: str, shot_ids: List[str]) -> None:
    d = storage.load(slug)
    from app.studio import library_reuse, prefs
    if prefs.for_video(d, "REUSE_LIBRARY"):          # a picture that already exists and fits is used, not drawn again
        try:
            got = library_reuse.reuse(slug, shot_ids)
        except Exception as e:  # noqa: BLE001 - reuse is a saving, never a reason to stop drawing
            _log(slug, f"Library reuse skipped: {str(e)[:120]}")
            got = []
        if got:
            _log(slug, f"Library: {len(got)} picture(s) reused from your finished videos instead of drawn")
            shot_ids = [s for s in shot_ids if s not in got]
            if not shot_ids:
                return
    d = storage.load(slug)
    if d["settings"].get("image_mode") == "economy" and len(shot_ids) >= 3:
        return _generate_batch(slug, shot_ids)
    for sid in shot_ids:
        _update_shot(slug, sid, image_status="running")
    _parallel(slug, shot_ids, _render_image, IMAGE_CONCURRENCY, "Drawing images", "image_status")
    _log(slug, f"Images generated for {len(shot_ids)} shot(s)")


def request_draw_now(slug: str) -> bool:
    """Ask a waiting economy batch to switch to drawing now (the job picks it up within ~5 s)."""
    d = storage.load(slug)
    if not d.get("image_batch"):
        return False

    def fn(x):
        x["image_batch"]["switch_now"] = True
        x["settings"]["image_mode"] = "now"
    storage.update(slug, fn)
    return True


def _switch_to_now(slug: str, shot_ids: List[str], name: str) -> None:
    """The creator chose not to wait: cancel the batch and draw the same pictures now, at the normal price."""
    from app.ai import batch_images
    batch_images.cancel(name)
    storage.update(slug, _drop_batch)
    _log(slug, f"Economy batch cancelled by you - drawing the {len(shot_ids)} pictures now (normal price)")
    _parallel(slug, shot_ids, _render_image, IMAGE_CONCURRENCY, "Drawing images", "image_status")
    _log(slug, f"Images generated for {len(shot_ids)} shot(s)")


def _drop_batch(x: dict) -> None:
    x.pop("image_batch", None)      # (returns None: storage.update would take a returned value as the new record)


def _generate_batch(slug: str, shot_ids: List[str]) -> None:
    """Economy: every picture through Gemini's Batch mode at half price (same model, prompts and references).
    The batch name is kept on the project, so Resume after a restart waits for the same batch instead of paying
    twice; Stop cancels it. Pictures the batch couldn't make are drawn the normal way; all go through the inspector."""
    import time as _t

    from app.ai import batch_images, picture_memory
    from app.core import cancel
    from app.core.config import GEMINI_IMAGE_MODEL
    d = storage.load(slug)
    for sid in shot_ids:
        _update_shot(slug, sid, image_status="running")
    cur = d.get("image_batch") or {}
    memo = {}                                    # shot id → picture-memory fingerprint
    for sid in shot_ids:
        shot = storage.find_shot(d, sid)
        out = storage.image_file(slug, shot)
        memo[sid] = picture_memory.key(GEMINI_IMAGE_MODEL, _shot_prompt(d, shot, shot["image_prompt_en"]),
                                       "16:9", _image_refs(d, slug, shot, out), detail_for(d, shot))
    if not (cur.get("name") and set(shot_ids) <= set(cur.get("ids", []))):
        reused = [sid for sid in shot_ids if picture_memory.recall(memo[sid], storage.image_file(slug, storage.find_shot(d, sid)))]
        for sid in reused:                       # asked for before - free, no batch needed
            picture_memory.count_saving(picture_memory.one_picture_price() * batch_images.BATCH_DISCOUNT)
            _finish_shot(slug, sid)
        if reused:
            _log(slug, f"Picture memory: {len(reused)} picture(s) reused for free (same request as before)")
        shot_ids = [sid for sid in shot_ids if sid not in reused]
        if not shot_ids:
            return
        if len(shot_ids) < 3:                    # too few left for a batch to be worth the wait
            _parallel(slug, shot_ids, _render_image, IMAGE_CONCURRENCY, "Drawing images", "image_status")
            return
    if cur.get("name") and set(shot_ids) <= set(cur.get("ids", [])):
        name = cur["name"]
        _log(slug, f"Economy batch: continuing to wait for {name}")
    else:
        items = []
        for sid in shot_ids:
            shot = storage.find_shot(d, sid)
            out = storage.image_file(slug, shot)
            items.append({"key": sid, "prompt": _shot_prompt(d, shot, shot["image_prompt_en"]),
                          "refs": _image_refs(d, slug, shot, out), "aspect": "16:9", "size": detail_for(d, shot)})
        _progress(slug, 0, len(shot_ids), f"Sending {len(items)} pictures to Google's batch (half price)…")
        name = batch_images.submit(items, f"{slug}-{int(_t.time())}")
        storage.update(slug, lambda x: x.__setitem__("image_batch", {"name": name, "ids": shot_ids, "at": _t.time()}))
        _log(slug, f"Economy batch started for {len(items)} pictures (half price): {name}")
    started = (storage.load(slug).get("image_batch") or {}).get("at") or _t.time()
    switch = lambda: bool((storage.load(slug).get("image_batch") or {}).get("switch_now"))   # noqa: E731
    try:
        while True:
            if switch():
                return _switch_to_now(slug, shot_ids, name)
            st = batch_images.status(name)
            if st["done"]:
                break
            waited = int((_t.time() - started) / 60)
            _progress(slug, st["succeeded"], len(shot_ids), f"Economy batch at Google ({len(shot_ids)} pictures, half price): "
                      f"waiting {waited} min - usually minutes to a few hours; you can leave the studio running")
            for _ in range(6):                 # check the batch every 30 s, a switch to 'draw now' every 5 s
                cancel.sleep(5)
                if switch():
                    break
    except cancel.Stopped:
        batch_images.cancel(name)
        storage.update(slug, _drop_batch)
        raise
    if not st["ok"]:
        from app.core import costs
        costs.close_batch(name)            # failed or expired: what it cost isn't known
    got = batch_images.results(name) if st["ok"] else {}
    for sid, data in got.items():          # keep every paid picture before anything else can stop the step
        if isinstance(data, (bytes, bytearray)) and sid in shot_ids:
            out = storage.image_file(slug, storage.find_shot(storage.load(slug), sid))
            batch_images.save_png(data, out)
            picture_memory.remember(memo[sid], out)
    storage.update(slug, _drop_batch)
    fallback = []
    for i, sid in enumerate(shot_ids):
        _progress(slug, i, len(shot_ids), f"Checking picture {i + 1}/{len(shot_ids)}…")
        data = got.get(sid)
        if not isinstance(data, (bytes, bytearray)):
            fallback.append(sid)
            continue
        _finish_shot(slug, sid)
    if fallback:
        _log(slug, f"Economy batch: {len(fallback)} picture(s) not returned ({st['state']}) - drawing them the normal way")
        _parallel(slug, fallback, _render_image, IMAGE_CONCURRENCY, "Drawing the remaining images", "image_status")
    _log(slug, f"Images generated for {len(shot_ids)} shot(s) - economy batch ({len(shot_ids) - len(fallback)} at half price)")


def _finish_shot(slug: str, sid: str) -> None:
    """Inspect a picture that is already on disk and mark the shot done."""
    out = storage.image_file(slug, storage.find_shot(storage.load(slug), sid))
    qa = inspect_and_fix(slug, sid, out)
    _update_shot(slug, sid, image=storage.rel(out, slug), image_status="done", error=None,
                 focus=qa.get("focus", []), qa={k: qa[k] for k in ("ok", "fix", "auto_fixed") if qa.get(k) is not None})


def reject_image_now(slug: str, shot_id: str) -> None:
    """Delete the rejected image (and the clip made from it) immediately."""
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    delete_rejected(slug, shot.get("image"), f"image of shot {shot_id}")
    kept = delete_rejected(slug, shot.get("clip"), f"clip of shot {shot_id} (its image was rejected)")
    if kept:
        _update_shot(slug, shot_id, kept_clips=[*shot.get("kept_clips", []), kept])
    _update_shot(slug, shot_id, image=None, image_status="running", clip=None, clip_status="pending", error=None)


def regenerate_image(slug: str, shot_id: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    try:
        _maybe_revise(slug, shot_id, "image", feedback, prompt)
        _render_image(slug, shot_id, fresh=True)       # the creator asked for a new take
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
        _draw_character(slug, d, ch)


SHEET_PROMPT = ("{style}\n\nCharacter design turnaround sheet of {who}. Four full-body views side by side in one row: "
                "front, three-quarter, side profile and back - the SAME person with identical face, hair, build, "
                "wardrobe, colours and accessories in every view, in the same proportions (head-to-body ratio) and with a "
                "clear, readable silhouette. Show the distinctive features (a mark, an accessory, a signature item of "
                "clothing) clearly. Neutral pose, even soft light, plain light background.")
FACE_PROMPT = ("{style}\n\nExpression sheet of this exact character ({who}): six head-and-shoulders portraits in a "
               "grid of 3 by 2 - neutral, happy, sad, afraid, angry, surprised. The SAME person as the reference "
               "sheet in every portrait (face, hair, wardrobe, colours); only the expression changes. Plain light background.")


def _draw_character(slug: str, d: dict, ch: dict) -> None:
    """A character's turnaround sheet (front, three-quarter, profile, back) and - drawn FROM that sheet, so it is the
    same person - an expression sheet. Both are kept for the whole series: later parts reuse them, nothing is drawn twice."""
    from app.studio import prefs
    pdir = _p(slug)
    style = d["script"]["style_bible"]
    out = pdir / "images" / f"char-{ch['id']}.png"
    sheet = series.asset(d, f"char-{ch['id']}")
    if sheet:  # drawn in an earlier part - reuse it so the character looks the same
        shutil.copyfile(sheet, out)
    else:
        image_or_reword(slug, f"Character {ch['name']}", SHEET_PROMPT.format(style=style, who=ch["description_en"]), out)
        series.save_asset(d, f"char-{ch['id']}", out)
    face = None
    if prefs.for_video(d, "EXPRESSION_SHEETS"):
        face = pdir / "images" / f"face-{ch['id']}.png"
        kept = series.asset(d, f"face-{ch['id']}")
        if kept:
            shutil.copyfile(kept, face)
        else:
            try:
                gemini.image(FACE_PROMPT.format(style=style, who=ch["description_en"]), face,
                             refs=[(f"character:{ch['name']}", out)])
                series.save_asset(d, f"face-{ch['id']}", face)
            except Exception as e:  # noqa: BLE001 - the expression sheet is a bonus; the character is already usable
                face = None
                _log(slug, f"Expression sheet for {ch['name']} skipped: {str(e)[:100]}")

    def fn_c(data, cid=ch["id"]):
        c = next(x for x in data["script"]["characters"] if x["id"] == cid)
        c["ref_image"] = storage.rel(out, slug, bust=False)
        if face is not None and face.exists():
            c["face_image"] = storage.rel(face, slug, bust=False)
    storage.update(slug, fn_c)
