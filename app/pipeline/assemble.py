"""Joining scenes into the video: sound design, music bed, title card, subtitles, quality checks."""
import contextvars
import functools
import itertools
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, List, Optional

import numpy as np

from app.core import language
from app.studio import cinema, microdrama
from app.media import dramacards
from app.studio import audio_check
from app.media import swell
from app.studio import music as music_cues
from app.studio import branding
from app.studio import genres
from app.ai import llm
from app.media import ffmpeg as media
from app.media import frame
from app.media import lipfit
from app.media import sounds
from app.studio import storage
from app.studio import narrator
from app.studio import talking
from app.pipeline import looks
from app.media import titlecard
from app.core.config import (FPS, MUSIC_DIR, RENDER_WORKERS, STILLS_MODE)
from app.pipeline.jobs import _log, _p, _progress, _set_job


def _beat(d: dict, g: dict) -> float:
    if d["settings"].get("beat_s"):
        return float(d["settings"]["beat_s"])
    from app.studio import prefs
    if not prefs.value("USE_ATTENTION_MODEL"):
        return 5.5 if g["kb"] <= 0.08 else 4.5
    try:
        from app.studio import attention
        return float(attention.cached(d["settings"].get("genre", ""), d["settings"].get("channel_id") or "",
                                      frame.of(d))["beat_s"])
    except Exception:  # noqa: BLE001
        return 5.5 if g["kb"] <= 0.08 else 4.5


PICTURE_LEAD = 0.2      # the new picture arrives a moment BEFORE its words (editors cut ahead of the voice)


def shot_spans(sc: dict, pins: Optional[dict] = None) -> List[float]:
    """How long each picture of a scene stays on screen, so it shows WHILE its own words are spoken.
    Each shot's share follows the length of its narration_part; the cut points then snap to the nearest real pause
    between recorded lines (when the scene has a line timeline), then move a fifth of a second earlier so the
    picture leads the voice. The scene's trailing pause goes to the last shot.
    `pins` {shot index: {"a", "b"}}: talking shots, widened where their words reach past their planned time; the
    shots around them give up that much."""
    shots = sc.get("shots") or []
    n = len(shots)
    total = float(sc.get("scene_duration") or 0)
    if n <= 1:
        return [total] * n
    speech = float(sc.get("audio_duration") or total)
    weights = [len((s.get("narration_part") or "").strip()) for s in shots]
    if min(weights) == 0:
        weights = [1] * n
    cuts, acc = [], 0.0
    ends = sorted(e["end"] for e in sc.get("timeline") or [] if e.get("kind") == "line")
    for w in weights[:-1]:
        acc += w
        t = speech * acc / sum(weights)
        near = min(ends, key=lambda e: abs(e - t)) if ends else None
        cuts.append((near if near is not None and abs(near - t) <= 1.5 else t) - PICTURE_LEAD)
    edges, out = [0.0], []
    for c in cuts:                                   # keep cuts in order and every shot at least 1.2 s
        edges.append(min(max(c, edges[-1] + 1.2), total - 1.2 * (n - len(edges))))
    edges.append(total)
    if pins:
        fixed = {0, n}
        for k, at in sorted(pins.items()):
            edges[k], edges[k + 1] = min(edges[k], at["a"]) if k else 0.0, max(edges[k + 1], at["b"]) if k < n - 1 else total
            fixed |= {k, k + 1}
        for i in range(n - 1, 0, -1):
            if i not in fixed:
                edges[i] = min(edges[i], edges[i + 1] - 1.2)
        for i in range(1, n):
            if i not in fixed:
                edges[i] = max(edges[i], edges[i - 1] + 1.2)
    for a, b in zip(edges, edges[1:], strict=False):
        out.append(round(max(0.5, b - a), 3))
    return out


KEPT_MESSAGE = ("Your finished video was kept as it is. To replace it, use Re-make and confirm - a copy of the old one "
                "is kept too.")


def finished_video(d: dict) -> Optional[Path]:
    """The video this project already has (approved or waiting for review), if the file is there."""
    pdir = _p(d["slug"])
    rel = ((d.get("final") or {}).get("video") or "").split("?")[0]
    name = (d.get("script") or {}).get("slug_en") or d["slug"]
    return next((p for p in ([pdir / rel] if rel else []) + [pdir / "publish" / f"{name}.mp4"] if p.is_file()), None)


def keep_previous(paths: List[Path]) -> None:
    """Copy the outputs that are about to be replaced to publish/previous/."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for p in paths:
        if p.is_file():
            folder = p.parent / "previous"
            folder.mkdir(exist_ok=True)
            n = 1
            while (folder / f"{p.stem}-{stamp}-{n}{p.suffix}").exists():
                n += 1
            shutil.copy2(p, folder / f"{p.stem}-{stamp}-{n}{p.suffix}")


def assemble(slug: str, preview: bool = False, replace: bool = False) -> None:
    with frame.use(frame.of(storage.load(slug))):
        _assemble(slug, preview, replace)


def bumpers(d: dict) -> tuple:
    """(intro, ending, what was left out). A clip made for the other shape would sit in a small box between black
    bars on a vertical video, so it is left out there and said."""
    intro, outro = branding.resolve(d, "intro"), branding.resolve(d, "outro")
    left = []
    if frame.of(d) == frame.VERTICAL:
        if intro and not media.is_portrait(intro):
            left.append("intro")
            intro = None
        if outro and not media.is_portrait(outro):
            left.append("ending")
            outro = None
    note = (f"your {' and '.join(left)} {'are' if len(left) > 1 else 'is'} horizontal - left out of this vertical video "
            "(upload a vertical one on the channel)") if left else ""
    return intro, outro, note


def whole_frames(spans: List[float]) -> List[float]:
    """The spans in whole video frames, rounded on the running total so the rounding never adds up along a scene."""
    edges = [round(t * FPS) for t in itertools.accumulate(spans, initial=0.0)]
    return [(b - a) / FPS for a, b in itertools.pairwise(edges)]


TALK_RUNS_ON = 2.5    # seconds a talking clip may carry on after its words before the picture takes over again


def _talk_parts(talk: dict, image: Path, voice_file: Path, at: float, frames: int, stem: Path, motion: str,
                amount: float) -> list:
    """A talking shot, on screen from `at` for `frames`: its picture until the words come, then the clip with its
    mouth on the studio voice, and the picture again (seen a little closer) if much of the shot is left over."""
    total = frames / FPS
    head = round(max(0.0, talk["start"] - talking.LEAD - at) * FPS)
    head = head if head >= FPS else 0                        # under a second: the clip simply waits on its first frame
    until = round(min(total, talk["end"] + TALK_RUNS_ON - at) * FPS)
    until = frames if frames - until < FPS else until
    began, seconds = at + head / FPS, (until - head) / FPS
    voice = lipfit.sound(voice_file, began, seconds)
    voice = np.pad(voice, (0, max(0, round(seconds * lipfit.RATE) - len(voice))))     # the scene's closing pause
    fitted = stem.with_name(f"{stem.name}-fit.mp4")
    lipfit.fit(talk["file"], voice, fitted, (talk["start"] - began, talk["end"] - began))
    parts = []
    if head:
        parts.append(stem.with_name(f"{stem.name}-before.mp4"))
        media.still_to_clip(image, (head + 0.5) / FPS, parts[-1], motion=motion, amount=amount)
    parts += media.normalize_clip(fitted, stem.with_name(f"{stem.name}-talk.mp4"), seconds)
    if frames - until:
        parts.append(stem.with_name(f"{stem.name}-after.mp4"))
        media.still_to_clip(image, (frames - until + 0.5) / FPS, parts[-1], motion="out", amount=max(0.15, amount))
    return parts


def _narrator_circle(slug: str, d: dict, joined: Path, work: Path) -> tuple:
    """The joined story with the narrator circle over it, and what to say about it. Any piece whose clip is missing
    or can't be fitted leaves the circle hidden there; if the circle can't be drawn at all, the video has none."""
    from app.media import circle
    from app.pipeline.narrator import start_image
    plan = narrator.pieces(slug, d)
    placed = narrator.usable(slug, d, plan)
    asked = [p for p in plan if not p["long"]]
    if not placed:
        return joined, {"ok": True, "detail": f"no narrator clips bought yet ({len(asked)} pieces, "
                                              f"~${sum(p['usd'] for p in asked):.2f}) - the video has no circle"}
    scenes = {sc["id"]: sc for sc in d["script"]["scenes"]}

    def fit(p: dict):
        voice = lipfit.sound(talking.scene_audio(slug, scenes[p["scene"]]), p["a"], p["b"] - p["a"])
        voice = np.pad(voice, (0, max(0, round((p["b"] - p["a"]) * lipfit.RATE) - len(voice))))
        out = work / f"nar_{p['key']}-fit.mp4"
        try:
            return {**p, "fitted": out, "score": lipfit.fit(p["file"], voice, out, (p["start"] - p["a"], p["end"] - p["a"]))}
        except Exception as e:  # noqa: BLE001 - that piece shows no circle; it is said
            _log(slug, f"Narrator piece {p['key']} could not be fitted ({str(e)[:160]})")
            return None
    fitted = [x for x in _in_parallel([functools.partial(fit, p) for p in placed]) if x]
    stop = narrator.hidden_from(d)
    shown = []
    for w in narrator.windows(fitted, narrator.character_times(d), stop):
        start, end = w[0]["at"] + w[0]["a"], min(stop, w[-1]["at"] + w[-1]["b"])
        shown.append({"start": start, "end": end, "clips": [(p["fitted"], p["at"] + p["a"] - start) for p in w]})
    out = work / "joined_narrator.mp4"
    try:
        circle.apply(joined, shown, start_image(slug, narrator.portrait(d)), out, work,
                     narrator.SIZE[frame.of(d)], narrator.MARGIN, frame.vertical(), narrator.FADE, narrator.CROSS)
    except Exception as e:  # noqa: BLE001 - the video is still made, without the circle
        _log(slug, f"The narrator circle could not be drawn ({str(e)[:200]}) - the video has no circle")
        return joined, {"ok": False, "detail": f"could not be drawn: {str(e)[:150]}"}
    scores = [p["score"] for p in fitted]
    missing = len(asked) - len(fitted)
    return out, {"ok": not missing, "pieces": len(asked), "lip_synced": len(fitted), "appearances": len(shown),
                 "score": round(sum(scores) / len(scores), 2),
                 "detail": f"{len(fitted)} of {len(asked)} narrator pieces lip-synced in {len(shown)} appearances, "
                           f"average lip match {sum(scores) / len(scores):.2f}"
                           + (f"; {missing} without a clip (circle hidden there)" if missing else "")}


def _in_parallel(jobs: List[Callable[[], object]], done: Optional[Callable[[int], None]] = None) -> list:
    """Run jobs side by side (RENDER_WORKERS at a time); their results in the jobs' order. Each runs in a copy of
    this job's context, so it knows its project, the video's shape and whether Stop was pressed. The first failure
    (in the jobs' order) is raised once the others started have ended; jobs not yet started are dropped."""
    if not jobs:
        return []
    results, finished = [None] * len(jobs), 0
    with ThreadPoolExecutor(max_workers=max(1, min(RENDER_WORKERS, len(jobs))), thread_name_prefix="render") as pool:
        futures = [pool.submit(contextvars.copy_context().run, job) for job in jobs]
        index = {f: i for i, f in enumerate(futures)}
        try:
            for f in as_completed(futures):
                if f.exception() is not None:
                    break
                results[index[f]] = f.result()
                finished += 1
                if done:
                    done(finished)
        finally:
            for f in futures:
                f.cancel()
    for f in futures:            # all have ended now (the pool waited): the earliest failure wins
        if not f.cancelled() and f.exception() is not None:
            raise f.exception()
    if any(f.cancelled() for f in futures):
        raise RuntimeError("a render was cancelled")      # only after a failure, which was raised above
    return results


def _assemble(slug: str, preview: bool, replace: bool) -> None:
    """preview=True builds a free animatic from the still images (no Veo needed).
    A finished video is only replaced with replace=True, which only the creator's confirmation sets. Clips that
    already exist are used in every video mode: the mode decides what is bought, not what is used."""
    d = storage.load(slug)
    pdir = _p(slug)
    if not preview and not replace and finished_video(d):
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
        _set_job(slug, warnings=KEPT_MESSAGE)
        _log(slug, KEPT_MESSAGE)
        return
    work = pdir / "work"
    work.mkdir(exist_ok=True)
    scenes = d["script"]["scenes"]
    srt_scenes, t = [], 0.0
    scene_spans = []                          # (start, end, intense) of every scene, in story time (music swells)
    total = len(scenes)
    fallbacks, reused = [], []
    order = {x["id"]: k for k, x in enumerate(storage.all_shots(d))}
    g = genres.get(d["settings"].get("genre"))
    # relative to the genre's reference level (the slider's default = 1.0); the bed itself is loudness-normalised
    bed_volume = float(d["settings"].get("ambience_volume", g["bed"])) / max(0.05, float(g["bed"]))
    suffix_tag = "p" if preview else "f"
    if bed_volume > 0 and any("sound" not in sc for sc in scenes):
        _progress(slug, 0, total, "Choosing background sounds for each scene…")
        design_sound(slug)
        d = storage.load(slug)
        scenes = d["script"]["scenes"]

    beat = _beat(d, g)                        # how often the editor cuts to a new framing (attention model)
    prev_move = None                          # the previous shot's move, so two neighbours never move the same way by accident
    from app.studio import prefs as _look_prefs
    joins = looks.transitions(scenes) if _look_prefs.for_video(d, "TRANSITIONS") else ["black"] * max(0, total - 1)
    genre_id = d["settings"].get("genre", "")
    layers = [looks.atmosphere(sc, genre_id) if _look_prefs.for_video(d, "ATMOSPHERE") else [] for sc in scenes]
    if cinema.graded(d):                      # one grade over every shot, so pictures and clips look like one film
        layers = [["film", *x, *([] if "grain" in x else ["grain"])] for x in layers]
    melt = min(1.0, max(0.5, g["fade"] * 1.5))
    # burned subtitles encode the whole picture once more: until then the faster work encoding loses nothing
    encode_again = bool(d["settings"].get("burn_subtitles", True)) and media.BURN_SUBTITLES

    # 1. Plan every shot, in order (each move depends on the one before). What is already made is kept as files; the
    #    renders are collected, to run side by side next.
    plans = []                                # per scene: [files already made | a render that returns its files]
    for i, sc in enumerate(scenes):
        _progress(slug, i, total, f"Planning scene {i + 1}/{total}")
        items = []
        talks = talking.pins(slug, sc)        # shots where a character says their own line on camera
        spans = shot_spans(sc, talks)         # every picture, AI clip or still, is on screen while its words are spoken
        screen = whole_frames(spans)
        for k, sh in enumerate(sc["shots"]):
            norm = work / f"norm_{storage.shot_stem(sh)}.mp4"
            clip = pdir / sh["clip"].split("?")[0] if sh.get("clip") else None
            usable = not preview and clip and clip.exists() and sh.get("clip_status") == "done"
            if usable and frame.vertical() and media.is_wide(clip):      # filling a tall frame would cut and blow it up
                usable = False
                _log(slug, f"Shot {sh['id']}: its clip is wide, so the still picture is used (the clip is kept)")
            if not preview and k in talks:
                try:
                    prev_move = media.kb_motion(sh.get("motion_prompt_en", ""), order[sh["id"]], camera=sh.get("camera"),
                                                context=sh.get("image_prompt_en", ""), previous=prev_move)
                    items.append(_talk_parts(talks[k], storage.image_file(slug, sh), talking.scene_audio(slug, sc),
                                             sum(screen[:k]), round(screen[k] * FPS),
                                             work / f"talk_{storage.shot_stem(sh)}", prev_move, g["kb"]))
                    reused.append(sh["id"])
                    continue
                except Exception as e:  # noqa: BLE001 - one bad clip must not stop the video; it is said
                    _log(slug, f"Shot {sh['id']}: the talking clip could not be fitted ({str(e)[:200]})")
            if usable:
                items.append(functools.partial(media.normalize_clip, clip, norm, screen[k]))
                reused.append(sh["id"])
                continue
            if not preview and not STILLS_MODE:
                fallbacks.append(sh["id"])
            motion = media.kb_motion(sh.get("motion_prompt_en", ""), order[sh["id"]], camera=sh.get("camera"),
                                     context=sh.get("image_prompt_en", ""), previous=prev_move)
            prev_move = motion
            image = storage.image_file(slug, sh)
            if STILLS_MODE:
                items += media.still_edit_jobs(image, spans[k] + 0.04, norm, motion=motion, amount=g["kb"],
                                               focus=sh.get("focus"), beat=beat)
                continue
            items.append(functools.partial(media.still_clip, image, screen[k] + 0.5 / FPS, norm, motion, g["kb"]))
        plans.append(items)
        if sc.get("timeline"):  # one subtitle cue group per spoken line, timed exactly
            srt_scenes += [{"narration_hi": e["text_hi"], "start": t + e["start"], "speech": e["end"] - e["start"]}
                           for e in sc["timeline"] if e["kind"] == "line"]
        else:
            srt_scenes.append({"narration_hi": sc["narration_hi"], "start": t, "speech": sc["audio_duration"]})
        scene_spans.append((t, t + sc["scene_duration"], swell.intense(sc)))
        t += sc["scene_duration"]

    # 2. Render every shot's clip, several at once (each is one FFmpeg process; most of its time is one CPU core)
    renders = [it for items in plans for it in items if callable(it)]
    made = iter(_in_parallel(renders, lambda n: _progress(slug, total * n // max(1, len(renders)), total,
                                                          f"Rendering shots {n}/{len(renders)}")))
    scene_parts = [[f for it in items for f in (next(made) if callable(it) else it)] for items in plans]

    # 3. Build the scenes. A scene that dissolves in needs the finished scene before it, so such scenes are built in
    #    order as one chain; separate chains are built side by side.
    scene_files = [work / f"scene_{sc['id']:03}.mp4" for sc in scenes]
    chains = []
    for i in range(total):
        if i and joins[i - 1] == "dissolve":
            chains[-1].append(i)
        else:
            chains.append([i])
    built = []

    def build(i: int) -> None:
        sc, scene_out = scenes[i], scene_files[i]
        bed = _scene_bed(sc, work, f"{suffix_tag}{sc['id']:03}", d["settings"].get("genre", "")) if bed_volume > 0 else None
        fx = pdir / sc["sfx_audio"] if sc.get("sfx_audio") and (pdir / sc["sfx_audio"]).exists() else None
        into = joins[i - 1] if i else None                      # how this scene is entered and left
        leave = joins[i] if i < len(joins) else "black"
        last_picture = None
        if into == "dissolve":
            last_picture = work / f"dissolve_{sc['id']:03}.png"
            media.last_frame(scene_files[i - 1], last_picture)
        media.build_scene(scene_parts[i], pdir / sc["audio"], sc["scene_duration"], scene_out, fade=g["fade"],
                          fade_out=0.0 if leave == "dissolve" else None,
                          in_color="white" if into == "white" else "black",
                          out_color="white" if leave == "white" else "black",
                          dissolve_from=last_picture, dissolve=melt, look=layers[i],
                          bed=bed, bed_volume=bed_volume, sfx=fx,
                          sfx_volume=float(d["settings"].get("sfx_volume", 1.0)),
                          fade_in=0.0 if i == 0 else None,    # the story starts at 0:00 - no fade from black
                          encode_again=encode_again)
        if i == 0 and d["settings"].get("title_card", True):  # cinematic title over the opening, then it fades
            sc_ = d["script"]
            title = d["settings"].get("title_card_text") or sc_["title_hi"]
            # an English title needs no English line under it (EN); a Hindi one keeps its English subtitle
            if not titlecard.apply(scene_out, title, "" if language.is_english() else sc_.get("title_en", ""),
                                   d["settings"].get("genre", ""), work, encode_again=encode_again):
                _log(slug, "Title card skipped: Hindi text can't be drawn on this computer (brew install fribidi)")
        built.append(i)
        _progress(slug, len(built), total, f"Assembled scene {len(built)}/{total}")

    _in_parallel([lambda chain=chain: [build(i) for i in chain] for chain in chains])

    _progress(slug, total, total, "Joining all scenes…")
    name = d["script"].get("slug_en") or slug
    suffix = "_preview" if preview else ""
    joined = work / f"joined{suffix}.mp4"
    media.concat_scenes(scene_files, joined)
    circle_note = None
    if not preview and narrator.wanted(d):
        _progress(slug, total, total, "Adding the narrator circle…")
        joined, circle_note = _narrator_circle(slug, d, joined, work)

    usual = _pick_music(pdir, d["settings"].get("genre", ""))
    cues = music_cues.plan(d, usual)          # scenes with their own music; None = one track for the whole video
    music = music_cues.bed(cues, work / f"music_bed{suffix}.wav") if cues else usual
    tracks = list(dict.fromkeys(t for _, t in cues if t)) if cues else [usual] if usual else []
    mastered = work / f"mastered{suffix}.mp4"     # the whole mix levelled to YouTube's loudness
    if music:                                      # music and levelling in one pass: one sound encode less
        _progress(slug, total, total, "Mixing background music…")
        rise = swell.gain_expr(swell.windows([(x["start"], x["start"] + x["speech"]) for x in srt_scenes], scene_spans, t),
                               swell.setting(d))
        if rise:
            _log(slug, f"Music rises in {rise.count('clip((t-')} pause(s) of intense scenes (+{swell.setting(d):g} dB)")
        media.mix_music(joined, music, mastered, d["settings"].get("music_volume", 0.18), mastered=True, swell=rise)
    else:
        media.master(joined, mastered)
    current = mastered
    end_card = None
    if microdrama.is_on(d):                        # names on first appearance, and the black-and-white freeze
        try:
            cards = microdrama.name_cards(d, [shot_spans(sc) for sc in scenes])
            if cards:
                named = work / f"named{suffix}.mp4"
                dramacards.add_names(current, cards, work, named)
                current = named
            ec = microdrama.end_card(d)
            end_card = dramacards.end_clip(current, ec["title"], ec["episode"], ec["seconds"], work,
                                           work / f"end-card{suffix}.mp4")
        except Exception as e:  # noqa: BLE001 - a card never costs the creator the video
            _log(slug, f"Micro-drama cards skipped: {str(e)[:150]}")

    out_dir = work if preview else pdir / "publish"
    intro, outro, left_out = (None, None, "") if preview else bumpers(d)
    disc = None
    if not preview and d["settings"].get("disclaimer"):
        _progress(slug, total, total, "Making the disclaimer clip…")
        from app.media import disclaimer
        from app.studio import prefs
        try:
            disc = disclaimer.make(d, work, voice_on=bool(prefs.value("DISCLAIMER_VOICE")) and not cinema.no_narrator(d))
        except Exception as e:  # noqa: BLE001
            _log(slug, f"Disclaimer clip skipped: {str(e)[:150]}")
    # the order: short disclaimer, the story, your intro, your ending. "Intro at the end" off = the intro before the story.
    from app.studio import prefs as _prefs
    at_end = bool(_prefs.for_video(d, "COLD_OPEN"))
    if at_end and branding.same_clip(intro, outro):     # intro and ending are one clip: once is enough
        outro = None
    front = [disc, None if at_end else intro]
    back = [end_card, intro if at_end else None, outro]
    intro_s = round(sum(media.duration(p) for p in front if p), 3)     # seconds before the story starts
    outro_s = round(sum(media.duration(p) for p in back if p), 3)      # seconds after it ends
    cold = 0.0

    cc = language.srt_suffix()               # ".hi.srt" / ".en.srt": the captions' language, as YouTube reads it
    main_srt = work / f"main{suffix}{cc}"  # timed for the generated part (burned into it)
    media.make_srt(srt_scenes, main_srt)
    srt = out_dir / f"{name}{cc}"           # timed for the full video (for YouTube captions)
    final = out_dir / f"{name}{suffix}.mp4"
    # built beside the existing files and swapped in at the end, so an interruption never damages a finished video
    building, building_srt = work / f"new{suffix}.mp4", work / f"new{suffix}{cc}"
    media.make_srt(srt_scenes, building_srt, offset=intro_s, offset_from=cold)
    main_out = work / f"main{suffix}.mp4" if (intro or outro or disc or end_card) else building
    burned = False
    if d["settings"].get("burn_subtitles", True):
        _progress(slug, total, total, f"Burning {language.name()} subtitles…")
        burned = media.burn_subtitles(current, main_srt, main_out)
    if not burned:
        shutil.copyfile(current, main_out)
    if intro or outro or disc or end_card:
        _progress(slug, total, total, "Adding intro, disclaimer and ending…")
        media.join_with_bumpers(front, main_out, back, building)
    if not preview:
        old = finished_video(d)
        keep_previous(list(dict.fromkeys([p for p in (old, final, srt) if p])))
    building.replace(final)
    building_srt.replace(srt)

    result = {"video": storage.rel(final, slug), "srt": storage.rel(srt, slug, bust=False),
              "duration": round(media.duration(final), 1), "subtitles_burned": burned,
              "music": ", ".join(t.name for t in tracks) or None, "fallback_shots": fallbacks,
              "intro": intro.name if intro else None, "intro_seconds": intro_s, "cold_open_seconds": cold,
              "outro": outro.name if outro else None, "outro_seconds": outro_s}

    if not preview:
        _progress(slug, total, total, "Running quality checks…")
        checks = media.quality_check(final, t + intro_s + outro_s, d["settings"]["duration_min"] * 60 + intro_s + outro_s,
                                     stills=STILLS_MODE)
        from app.studio import prefs as audio_prefs      # scene by scene: missing lines, silences, clipping, effects, music
        checks += audio_check.run(slug, d, usual, audio_prefs.load().get("music_file") or "", tracks)
        if STILLS_MODE:
            checks.insert(0, {"name": "All scenes present, in order", "ok": True,
                              "detail": f"{len(scenes)} scenes, {len(storage.all_shots(d)) - len(reused)} images with zoom/pan"
                                        + (f", {len(reused)} existing clips reused" if reused else "")
                                        + " (free stills mode - no new AI video)"})
        else:
            checks.insert(0, {"name": "All scenes present, in order, every shot animated", "ok": not fallbacks,
                              "detail": (f"{len(scenes)} scenes; still-image fallback used for: {', '.join(fallbacks)}"
                                         if fallbacks else f"{len(scenes)} scenes, {len(storage.all_shots(d))} clips")})
        checks.append({"name": "Subtitles match approved narration", "ok": True,
                       "detail": "generated directly from the approved script text"
                                 + (f"; .srt shifted {intro_s:.1f}s for what plays before the story" if intro_s else "")})
        checks.append({"name": "Intro / ending", "ok": True,
                       "detail": ("short disclaimer first · " if disc else "")
                                 + (f"intro {intro.name} {'after the story' if at_end else 'before the story'}" if intro else "no intro")
                                 + " · " + (f"ending {outro.name}" if outro else "no ending")
                                 + (f" · {left_out}" if left_out else "")})
        used = [f"{joins.count(k)} {n}" for k, n in looks.NAMES.items() if k in joins]
        used += [f"{looks.LAYERS[k]} on {n} scene(s)" for k in looks.LAYERS if (n := sum(k in x for x in layers))]
        checks.append({"name": "Transitions and atmosphere", "ok": True, "detail": " · ".join(used) or "one scene, no layers"})
        if circle_note:
            checks.append({"name": "Narrator circle", "ok": circle_note["ok"], "detail": circle_note["detail"]})
            result["narrator_circle"] = circle_note
        result["checks"] = checks
        _write_quality_report(slug, checks, result)

    def fn(data):
        data["preview" if preview else "final"] = result
        if not preview:
            data["stage"] = "review"
    storage.update(slug, fn)
    if not preview:
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        _log(slug, f"Review copy assembled: publish/{final.name} ({result['duration']}s). "
                   + (f"Checks needing attention: {', '.join(failed)}" if failed else "All quality checks passed."))


def redesign_sound(slug: str) -> None:
    """New background sounds for a video already assembled: it is then out of date."""
    design_sound(slug)
    storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)


def design_sound(slug: str) -> None:
    """AI sound designer: pick background layers for every scene (never fails the step)."""
    d = storage.load(slug)
    try:
        picks = llm.design_sound(d["script"], d["settings"].get("genre", ""), sounds.catalog())
    except Exception as e:  # noqa: BLE001 - background sound is a bonus
        _log(slug, f"Background sound design failed ({str(e)[:120]}) - video will have no background sounds")
        picks = {}

    def fn(x):
        for sc in x["script"]["scenes"]:
            sc["sound"] = picks.get(sc["id"], {"layers": [], "mood": ""})
    storage.update(slug, fn)
    used = sorted({l["id"] for p in picks.values() for l in p["layers"]})
    _log(slug, f"Background sounds chosen: {', '.join(used) or 'none'}")


def set_scene_sound(slug: str, scene_id: int, layers: List[dict], mood: str = "") -> None:
    ids = {c["id"] for c in sounds.catalog()}
    bad = [l["id"] for l in layers if l["id"] not in ids]
    if bad:
        raise ValueError(f"Unknown sound(s): {', '.join(bad)}")

    def fn(x):
        sc = next(s for s in x["script"]["scenes"] if s["id"] == scene_id)
        sc["sound"] = {"layers": [{"id": l["id"], "volume": max(0.1, min(1.0, float(l.get("volume", 0.6))))}
                                  for l in layers][:3], "mood": mood or (sc.get("sound") or {}).get("mood", "")}
        if x.get("final"):
            x["final"]["stale"] = True
    storage.update(slug, fn)


# a scene with no background sounds of its own gets its genre's (built-in, free) - no scene is ever just a voice
GENRE_BED = {
    "horror": [("builtin:dark_drone", 0.6), ("builtin:wind", 0.4)],
    "mystery": [("builtin:pad_tense", 0.5), ("builtin:night_crickets", 0.3)],
    "devotional": [("builtin:om_drone", 0.5), ("builtin:temple_bells", 0.25)],
    "history": [("builtin:pad_warm", 0.5), ("builtin:wind", 0.25)],
    "fantasy": [("builtin:pad_magic", 0.55), ("builtin:wind", 0.2)],
    "scifi": [("builtin:space_hum", 0.6)],
    "comedy": [("builtin:playful_pluck", 0.45)],
    "kids": [("builtin:playful_pluck", 0.45)],
    "drama": [("builtin:pad_warm", 0.55)],
    "motivational": [("builtin:pad_warm", 0.55)],
    "educational": [("builtin:pad_warm", 0.45)],
}


def _scene_bed(sc: dict, work: Path, tag: str, genre: str = "") -> Optional[Path]:
    layers = []
    tonal = ("pad_", "om_drone", "playful_pluck", "tension_pulse", "dark_drone")
    for l in (sc.get("sound") or {}).get("layers", []):
        f = sounds.resolve(l["id"])
        if f:  # tonal layers compete with voices (same frequencies) → quieter
            layers.append((f, l["volume"] * (0.4 if any(t in l["id"] for t in tonal) else 1.0)))
    if not layers:
        from app.studio import genres
        for sid, vol in GENRE_BED.get(genres.main(genre or ""), [("builtin:pad_warm", 0.45)]):
            f = sounds.resolve(sid)
            if f:
                layers.append((f, vol))
    if not layers:
        return None
    out = work / f"bed_{tag}.wav"
    media.make_bed(layers, sc["scene_duration"], out)
    return out


def _write_quality_report(slug: str, checks: List[dict], result: dict) -> None:
    lines = ["# Quality checks", "", f"Checked: {time.strftime('%Y-%m-%d %H:%M')}",
             f"Video: {result['video'].split('?')[0]} ({result['duration']}s)", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {c['name']} | {'PASS' if c['ok'] else 'CHECK'} | {c['detail']} |" for c in checks]
    (_p(slug) / "production" / "quality-checks.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _pick_music(pdir: Path, genre: str = ""):
    """The project's own music file first; then the one chosen in Library → Music & sounds (or none)."""
    from app.studio import prefs
    for ext in ("mp3", "m4a", "wav", "aac", "ogg"):
        found = sorted(pdir.glob(f"*.{ext}"))
        if found:
            return found[0]
    chosen = prefs.load().get("music_file")
    if chosen == "none":
        return None
    if chosen and (MUSIC_DIR / chosen).is_file():
        return MUSIC_DIR / chosen
    for folder in (MUSIC_DIR,):
        for ext in ("mp3", "m4a", "wav", "aac", "ogg"):
            found = sorted(folder.glob(f"*.{ext}"))
            if found:
                return found[0]
    if prefs.value("STUDIO_MUSIC"):             # no file of yours: the studio's own soft loop (free, made here)
        from app.media import score
        from app.studio import genres
        return score.track(genres.get(genre)["id"])
    return None
