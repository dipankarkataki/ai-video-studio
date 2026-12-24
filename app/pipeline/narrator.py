"""Buying the narrator's clips (only ever on your click), and choosing whether the video shows the circle."""
import contextvars
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List

from PIL import Image, ImageFilter

from app.core import language
from app.ai import gemini
from app.core import cancel, config, logs
from app.media import lipfit
from app.studio import narrator, storage, talking
from app.pipeline.jobs import _log, _p, _progress

START_SIZE = (1280, 720)        # the clips are always made wide; the circle uses the middle square


def start_image(slug: str, face: Path) -> Path:
    """The narrator's portrait in the middle of a wide frame (the sides are a soft blur of it), made once per face."""
    out = _p(slug) / "video" / "narrator" / f"start-{narrator.mark(face)}.png"
    if out.exists():
        return out
    w, h = START_SIZE
    src = Image.open(face).convert("RGB")
    side = min(src.size)
    square = src.crop(((src.width - side) // 2, (src.height - side) // 2,
                       (src.width + side) // 2, (src.height + side) // 2)).resize((h, h), Image.LANCZOS)
    canvas = square.resize((w, w), Image.LANCZOS).crop((0, (w - h) // 2, w, (w + h) // 2))
    canvas = canvas.filter(ImageFilter.GaussianBlur(40))
    canvas.paste(square, ((w - h) // 2, 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return out


def prompt_for(piece: dict) -> str:
    return (f"Animate this exact image as a {piece['seconds']}-second close-up of the narrator, a warm and friendly "
            f"storyteller, talking straight to the camera. He speaks in {language.name()} and says exactly these words, once: "
            f"\"{piece['words']}\" Start speaking at once and take about {piece['end'] - piece['start']:.0f} seconds. "
            "Calm, kind delivery with a gentle smile between phrases; lips, jaw and cheeks follow every word "
            "naturally, natural blinks, small easy head movements, eyes on the lens. The camera holds still with the "
            "framing of the image: no zoom, no push-in, no cuts. Keep the face, hair, beard, clothes, background, "
            "art style and lighting identical to the image; one continuous take. Sound: this voice only, no music. "
            "No text or subtitles.")


def _set(slug: str, k: str, value) -> None:
    def fn(d):
        nar = d.setdefault("narrator", {})
        if k == "running":
            nar["running"] = value
        else:
            nar.setdefault("clips", {})[k] = value
    storage.update(slug, fn)


def _stale(slug: str) -> None:
    storage.update(slug, lambda d: d["final"].__setitem__("stale", True) if d.get("final") else None)


def _one(slug: str, piece: dict, image: Path, face_mark: str) -> None:
    cancel.check()
    d = storage.load(slug)
    before = ((d.get("narrator") or {}).get("clips") or {}).get(piece["key"])
    folder, n = _p(slug) / "video" / "narrator", 1
    while (folder / f"n{piece['scene']:03}-{piece['key']}-{n}.mp4").exists():   # earlier clips are never written over
        n += 1
    out = folder / f"n{piece['scene']:03}-{piece['key']}-{n}.mp4"
    new = {k: piece[k] for k in ("words", "scene", "beat", "seconds", "usd")} | {"image": face_mark}
    try:
        gemini.video(prompt_for(piece), image, piece["seconds"], out, shot_id=f"narrator-{piece['key']}",
                     aspect="16:9", talking=True)
    except Exception as e:
        _set(slug, piece["key"], {**before, "error": str(e)[:400]} if before else {**new, "status": "failed",
                                                                                    "error": str(e)[:400]})
        raise
    new.update(status="done", file=storage.rel(out, slug))     # paid for and on disk: recorded first
    _set(slug, piece["key"], new)
    try:                                                       # how well the lips follow our voice (free)
        sc = next(s for s in d["script"]["scenes"] if s["id"] == piece["scene"])
        voice = lipfit.sound(talking.scene_audio(slug, sc), piece["a"], piece["b"] - piece["a"])
        new["score"] = lipfit.fit(out, voice, _p(slug) / "work" / f"{out.stem}-fit.mp4",
                                  (piece["start"] - piece["a"], piece["end"] - piece["a"]))
    except Exception as e:  # noqa: BLE001 - the clip is kept; the video build fits it again
        new["error"] = f"The lip match could not be measured: {str(e)[:300]}"
    _set(slug, piece["key"], new)


def make_narrator_clips(slug: str, keys: List[str]) -> None:
    """Make the narrator clips of these pieces (those not made yet), a few at a time."""
    try:
        _make(slug, keys)
    finally:                                   # whatever happened, the page offers the buttons again
        _set(slug, "running", False)


def _make(slug: str, keys: List[str]) -> None:
    d = storage.load(slug)
    face = narrator.portrait(d)
    if not face:
        raise RuntimeError("The video's channel has no narrator face - add one in Channels → Brand assets")
    if not config.VEO_MODEL.startswith("gemini-omni"):
        raise RuntimeError(f"Narrator clips need a Gemini Omni video model; VEO_MODEL is {config.VEO_MODEL}")
    have = {p["key"] for p in narrator.usable(slug, d)}
    todo = [p for p in narrator.pieces(slug, d) if p["key"] in set(keys) and p["key"] not in have and not p["long"]]
    if not todo:
        _log(slug, "Narrator clips: nothing left to make")
        return
    image, face_mark = start_image(slug, face), narrator.mark(face)
    _set(slug, "running", True)
    done, failed, stopped = 0, [], None
    _progress(slug, 0, len(todo), f"Making narrator clips: 0/{len(todo)} - each takes a few minutes…")
    try:
        # one at a time: every clip starts from the same narrator picture, and the paid-video ledger refuses a
        # second request from a picture while an earlier one is still open (the double-billing guard)
        with ThreadPoolExecutor(max_workers=1) as pool:
            futures = [(p, pool.submit(contextvars.copy_context().run, _one, slug, p, image, face_mark)) for p in todo]
            for p, f in futures:
                try:
                    f.result()
                except cancel.Stopped as e:
                    stopped = e
                    continue
                except Exception as e:  # noqa: BLE001 - one failed clip must not stop the rest; it is said
                    logs.record("narrator", e)
                    failed.append(p["key"])
                done += 1
                if not stopped:
                    _progress(slug, done, len(todo), f"Making narrator clips: {done}/{len(todo)}")
    finally:
        _stale(slug)
    _log(slug, f"Narrator clips made: {done - len(failed)} of {len(todo)}"
               + (f"; {len(failed)} failed (the circle hides there; try again)" if failed else ""))
    if stopped:
        raise stopped
    if failed and len(failed) == len(todo):
        raise RuntimeError(f"No narrator clip could be made ({len(failed)} failed) - see the log")


def use_narrator_circle(slug: str, use: bool) -> None:
    def fn(d):
        d["settings"]["narrator_circle"] = bool(use)
        if d.get("final"):
            d["final"]["stale"] = True
    storage.update(slug, fn)
    _log(slug, f"The video {'shows the narrator circle' if use else 'has no narrator circle'}")
