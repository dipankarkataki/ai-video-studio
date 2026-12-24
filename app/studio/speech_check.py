"""Does the voice say what the captions show? (PE5.3, decision D6). Flags lines only; never records or edits anything.

Each spoken line is cut from its scene's recording using the line timing and transcribed on this computer. Speech
recognition is not exact, so a flag means "listen to this line", not "this line is wrong".
"""
import difflib
import re
import shutil
import time
import unicodedata

from app.core import language
from app.media import ffmpeg as media
from app.media import transcribe
from app.studio import storage

ALIKE = 0.65        # below this likeness a line is flagged; measured on real Hindi recordings (completion plan, PE5.3)
# English (milestone EN), measured 24 Dec 2026 on a real English recording (the Third Eye Lore trailer, 9 lines, Gemini
# voice Charon): every line heard back at likeness 1.00; a line set against another line's audio at most 0.33.
# The same threshold therefore separates them; a small sample, so a flag still means "listen", never "wrong".
LONGEST = 15.0      # seconds heard at once: the recogniser skips words in longer audio


def _plain(text: str) -> str:
    """Letters only, with the spellings Hindi writers and recognisers swap made the same."""
    text = unicodedata.normalize("NFD", str(text or "").casefold())
    text = text.replace("\u093c", "").replace("\u0901", "\u0902")        # nukta; chandrabindu → anusvara
    return "".join(c for c in text if unicodedata.category(c)[0] in "LMN")


def likeness(written: str, heard: str) -> float:
    a, b = _plain(written), _plain(heard)
    if not a and not b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _pieces(wav, seconds: float) -> list:
    """(start, end) stretches no longer than LONGEST, cut in the middle of a pause where there is one."""
    if seconds <= LONGEST:
        return [(0.0, seconds)]
    log = media._analyse(wav, ["-af", "silencedetect=n=-35dB:d=0.25", "-vn"])
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    pauses = [(a + b) / 2 for a, b in zip(starts, ends, strict=False)]
    at = [0.0]
    while seconds - at[-1] > LONGEST:
        fits = [p for p in pauses if at[-1] + LONGEST / 3 < p <= at[-1] + LONGEST]
        at.append(max(fits) if fits else at[-1] + LONGEST)
    return list(zip(at, at[1:] + [seconds], strict=True))


def _cut(src, start: float, seconds: float, dst) -> None:
    media.run(["-ss", f"{start:.3f}", "-i", str(src), "-t", f"{max(0.1, seconds):.3f}",
               "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)])


def _lines(d: dict) -> list:
    out = []
    for sc in (d.get("script") or {}).get("scenes", []):
        if not sc.get("audio"):
            continue
        said = [e for e in sc.get("timeline") or [] if e["kind"] == "line"]
        if not said:                    # an older scene without line timing: the whole recording
            said = [{"i": 0, "start": 0, "end": sc.get("audio_duration") or 0, "text_hi": sc.get("narration_hi", "")}]
        out += [{"scene": sc["id"], "line": e["i"], "start": e["start"], "end": e["end"], "written": e.get("text_hi", ""),
                 "audio": sc["audio"].split("?")[0], "audio_v": sc.get("audio_v")} for e in said]
    return out


def _stamp(d: dict) -> str:
    """Changes when any recording changes."""
    return "|".join(f"{sc.get('id')}:{sc.get('audio_v')}" for sc in (d.get("script") or {}).get("scenes", []) if sc.get("audio"))


def run(slug: str, progress=None) -> dict:
    d = storage.load(slug)
    rows = _lines(d)
    pdir = storage.project_dir(slug)
    work = pdir / "work" / "speech-check"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    cuts, owner = [], []                # a long line is heard in pieces; owner says whose each piece is
    for n, r in enumerate(rows):
        cut = work / f"{n:04}.wav"
        _cut(pdir / r["audio"], r["start"], r["end"] - r["start"], cut)
        pieces = _pieces(cut, r["end"] - r["start"])
        for k, (start, end) in enumerate(pieces):
            piece = cut
            if len(pieces) > 1:
                piece = work / f"{n:04}-{k:02}.wav"
                _cut(cut, start, end - start, piece)
            cuts.append(piece)
            owner.append(n)
    if progress:
        progress(f"Listening to {len(rows)} line(s) on this computer…")
    heard = [""] * len(rows)
    for n, text in zip(owner, transcribe.transcribe(cuts, language=language.of_settings(d.get("settings"))), strict=True):
        heard[n] = f"{heard[n]} {text}".strip()
    flagged = []
    for r, text in zip(rows, heard, strict=True):
        score = likeness(r["written"], re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text))        # "[music]" and the like
        if score < ALIKE:
            flagged.append({"scene": r["scene"], "line": r["line"], "written": r["written"], "heard": text,
                            "likeness": round(score, 2)})
    shutil.rmtree(work, ignore_errors=True)
    result = {"at": time.time(), "model": transcribe.MODEL.name, "lines": len(rows), "flagged": flagged, "stamp": _stamp(d)}
    storage.update(slug, lambda x: x.__setitem__("speech_check", result))
    return result


def run_job(slug: str) -> None:
    """The check as a queued step, saying what it is doing."""
    from app import pipeline
    run(slug, lambda m: pipeline._set_job(slug, message=m))


def view(d: dict) -> dict:
    ok, note = transcribe.available()
    got = d.get("speech_check")
    return {"available": ok, "note": note, "result": got, "current": bool(got) and got.get("stamp") == _stamp(d),
            "voiced": bool(_stamp(d))}
