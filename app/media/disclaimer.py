"""The disclaimer clip that opens the video: ONE short line for the story type, in Hindi on screen with a small English
line, read by the video's narrator. It is kept short because viewers leave while they wait for the story; the full
text goes in the YouTube description.

The narration is made once per wording + voice and reused by every video (workspace/disclaimers/), so the studio
doesn't pay for the same disclaimer twice. If the voice can't be made, the clip is shown silently.
"""
import hashlib
import os
import uuid
from pathlib import Path
from typing import Optional

from app.core import language
from app.core.config import FPS, ROOT, text_layout
from app.media import frame
from app.media import ffmpeg as media

CACHE = ROOT / "workspace" / "disclaimers"


def _wrap(draw, text: str, font, max_w: int):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) > max_w and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


def render(hi: str, en: str, genre: str, dst: Path, background: Optional[Path] = None) -> Path:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

    from app.media import titlecard
    WIDTH, HEIGHT = frame.size()
    st = titlecard.style(genre)
    font_path = st["font"] if st["font"].exists() else media.TITLE_FONT_FILE
    if background and background.exists():
        from PIL import ImageOps
        bg = ImageOps.fit(Image.open(background).convert("RGB"), (WIDTH, HEIGHT))
        bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(28))).enhance(0.28)
    else:
        bg = Image.new("RGB", (WIDTH, HEIGHT), (14, 14, 18))
    d = ImageDraw.Draw(bg)
    size = 58
    while size > 34:
        font = ImageFont.truetype(str(font_path), size, layout_engine=text_layout())
        lines = _wrap(d, hi, font, int(WIDTH * 0.74))
        if len(lines) <= 6:
            break
        size -= 4
    step = int(size * 1.45)
    small = ImageFont.truetype(str(font_path), 28, layout_engine=text_layout())
    head = ImageFont.truetype(str(font_path), 30, layout_engine=text_layout())
    total = 60 + step * len(lines) + 70
    y = (HEIGHT - total) // 2
    label = "DISCLAIMER"
    d.text(((WIDTH - d.textlength(label, font=head)) / 2, y), label, font=head, fill=(235, 190, 110))
    y += 70
    for ln in lines:
        d.text(((WIDTH - d.textlength(ln, font=font)) / 2, y), ln, font=font, fill=(245, 245, 245))
        y += step
    en_lines = _wrap(d, en, small, int(WIDTH * 0.8)) if en else []
    y += 24
    for ln in en_lines:
        d.text(((WIDTH - d.textlength(ln, font=small)) / 2, y), ln, font=small, fill=(170, 170, 180))
        y += 40
    dst.parent.mkdir(parents=True, exist_ok=True)
    bg.save(dst, "PNG")
    return dst


def narration(text: str, voice: str) -> Optional[Path]:
    """The narrator reading the disclaimer - made once per wording and voice, then reused."""
    from app.ai import gemini
    key = hashlib.sha256(f"{voice}|{text}".encode()).hexdigest()[:16]
    out = CACHE / f"{key}.wav"
    if out.exists():
        return out
    CACHE.mkdir(parents=True, exist_ok=True)
    part = CACHE / f".{uuid.uuid4().hex}.tmp.wav"       # another video may be reading: it appears whole or not at all
    try:
        gemini.tts(text, voice, part)
        os.replace(part, out)
    except Exception:  # noqa: BLE001 - a silent card is still a disclaimer
        part.unlink(missing_ok=True)
        return None
    return out


def make(d: dict, work: Path, voice_on: bool = True) -> Path:
    """The clip for this video (its own shape, 30 fps, with sound), in its work folder."""
    from app.studio import policy, storage
    text = policy.disclaimer(d)
    shots = storage.all_shots(d) if d.get("script") else []
    first = next((storage.project_dir(d["slug"]) / s["image"].split("?")[0] for s in shots if s.get("image")), None)
    english = language.of_settings(d.get("settings")) == language.ENGLISH
    if english:   # EN: one English line on screen, never spoken (decision EN-D3: a spoken disclaimer loses viewers)
        png = render(text["short_en"], "", (d.get("settings") or {}).get("genre", ""), work / "disclaimer.png", first)
        voice_on = False
    else:
        png = render(text["short_hi"], text["short_en"], (d.get("settings") or {}).get("genre", ""), work / "disclaimer.png", first)
    audio = narration(text["short_hi"], (d.get("settings") or {}).get("voice") or "Kore") if voice_on else None
    secs = max(2.5, (media.duration(audio) + 0.6) if audio else 3.0)
    dst = work / "disclaimer.mp4"
    fade_out = max(0.0, secs - 0.3)
    vf = f"fps={FPS},format=yuv420p,fade=t=in:st=0:d=0.2,fade=t=out:st={fade_out:.2f}:d=0.3"
    if audio:
        media.run(["-loop", "1", "-i", str(png), "-i", str(audio), "-vf", vf,
                   "-af", f"adelay=200:all=1,apad,atrim=duration={secs:.2f}", "-t", f"{secs:.2f}",
                   *media.V_ENC, *media.A_ENC, "-shortest", str(dst)])
    else:
        media.run(["-loop", "1", "-i", str(png), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-vf", vf,
                   "-t", f"{secs:.2f}", *media.V_ENC, *media.A_ENC, str(dst)])
    return dst

