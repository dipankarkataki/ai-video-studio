"""Buying one talking clip (only ever on your click), and choosing whether the video uses it."""
from pathlib import Path

from app.core import language
from app.ai import gemini
from app.core import config
from app.media import ffmpeg as media
from app.media import frame, lipfit
from app.studio import microdrama, storage, talking
from app.pipeline.jobs import _log, _p, _progress, _update_shot


def prompt_for(d: dict, sc: dict, shot: dict, option: dict) -> str:
    if microdrama.is_on(d):
        return microdrama.shot_prompt(d, sc, shot, option)
    who = next((c for c in d["script"].get("characters", []) if c["id"] == option["speaker"]), {})
    beats = sc.get("beats") or []
    feeling = (beats[option["beat"]].get("emotion") or "") if option["beat"] < len(beats) else ""
    others = [c for c in shot.get("people_in_frame") or [] if c != option["speaker"]]
    return (f"Animate this exact image as a {option['seconds']}-second shot from a live-action film. "
            f"{option['name']} ({who.get('description_en', '')}) speaks in {language.name()} and says exactly these words, once: "
            f"\"{option['words']}\" Start speaking at once and take about {option['end'] - option['start']:.0f} seconds"
            + (f"; the delivery is {feeling}" if feeling else "") + ". Lips, jaw, cheeks and eyes act every word "
            "naturally, and the face stays clearly visible. "
            + ("Nobody else's mouth moves. " if others else "")
            + f"The scene: {shot.get('motion_prompt_en', '')}. The camera holds still with the framing of the image: "
            "no zoom, no push-in, no dolly, whatever the scene line says about the camera. Keep the faces, clothes, art style and lighting "
            "identical; one continuous take, no cuts. Sound: this voice only, no music. No text or subtitles.")


def _voice(slug: str, sc: dict, at: tuple):
    wav = talking.scene_audio(slug, sc)
    return lipfit.sound(wav, at[0], at[1] - at[0])


def _preview(slug: str, sc: dict, option: dict, clip: Path) -> tuple:
    """The clip fitted to the studio voice, with that voice on it, to watch before the video is built. Free."""
    fitted = _p(slug) / "work" / f"{clip.stem}-fit.mp4"
    score = lipfit.fit(clip, _voice(slug, sc, (option["a"], option["b"])), fitted,
                       (option["start"] - option["a"], option["end"] - option["a"]))
    out = clip.with_name(f"{clip.stem}-preview.mp4")
    media.run(["-i", str(fitted), "-ss", f"{option['a']:.3f}", "-t", f"{option['b'] - option['a']:.3f}",
               "-i", str(talking.scene_audio(slug, sc)), "-map", "0:v", "-map", "1:a", "-c:v", "copy", *media.A_ENC,
               "-shortest", str(out)])
    return out, score


def _stale(d: dict) -> None:
    if d.get("final"):
        d["final"]["stale"] = True


def make_talking_clip(slug: str, shot_id: str) -> None:
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    before = shot.get("talk") if (shot.get("talk") or {}).get("status") != "running" else shot["talk"].get("before")
    try:
        if why := microdrama.video_block(slug, d):
            raise RuntimeError(why)
        option = talking.options(slug, d).get(shot_id) or {}
        if "words" not in option:
            raise RuntimeError("This shot can't be a talking shot: " + option.get("why", "no character speaks in it"))
        if not config.VEO_MODEL.startswith("gemini-omni"):
            raise RuntimeError(f"Talking clips need a Gemini Omni video model; VEO_MODEL is {config.VEO_MODEL}")
        image = storage.image_file(slug, shot)
        if not image.exists():
            raise RuntimeError(f"Shot {shot_id} has no picture yet")
        sc = storage.find_scene_of_shot(d, shot_id)
        folder, n = _p(slug) / "video" / "talk", 1
        while (folder / f"{storage.shot_stem(shot)}-{n}.mp4").exists():    # earlier clips are never written over
            n += 1
        out = folder / f"{storage.shot_stem(shot)}-{n}.mp4"
        new = {"speaker": option["speaker"], "words": option["words"], "beat": option["beat"],
               "image": talking.image_mark(slug, shot)}
        _update_shot(slug, shot_id, talk={**new, "status": "running", "before": before})
        _progress(slug, 0, 1, f"Making the talking clip of shot {shot_id} - takes a few minutes…")
        gemini.video(prompt_for(d, sc, shot, option), image, option["seconds"], out, shot_id=shot_id,
                     aspect=frame.aspect(d), talking=True)
    except Exception as e:
        _update_shot(slug, shot_id, talk={**before, "error": str(e)[:400]} if before else
                     {"status": "failed", "error": str(e)[:400]})
        raise
    # paid for and on disk: recorded before anything else can go wrong
    new.update(status="done", file=storage.rel(out, slug), usd=option["usd"])
    _update_shot(slug, shot_id, talk=new)
    with frame.use(frame.of(d)):
        try:
            preview, score = _preview(slug, sc, option, out)
            new.update(preview=storage.rel(preview, slug), score=score)
        except Exception as e:  # noqa: BLE001 - the clip is kept; the video build fits it again
            new["error"] = f"The preview could not be made: {str(e)[:300]}"
    _update_shot(slug, shot_id, talk=new)
    storage.update(slug, _stale)
    _log(slug, f"Shot {shot_id}: talking clip made (lip match {new.get('score', '?')}): video/talk/{out.name}")


def use_talking_clip(slug: str, shot_id: str, use: bool) -> None:
    def fn(d):
        storage.find_shot(d, shot_id)["talk"]["off"] = not use
        _stale(d)
    storage.update(slug, fn)
    _log(slug, f"Shot {shot_id}: the video {'uses the talking clip' if use else 'shows the picture instead'}")
