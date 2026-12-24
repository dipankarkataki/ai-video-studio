"""A micro-drama's cards: a character's name when they first appear, and the black-and-white freeze that ends an episode.
Drawn with Pillow and laid on with FFmpeg; no AI."""
from pathlib import Path
from typing import List

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.media import ffmpeg as media
from app.media import frame

NAME_S = 2.2                # how long a name stays up


def _font(px: int):
    try:
        return ImageFont.truetype(str(media.TITLE_FONT_FILE), px, layout_engine=media.text_layout())
    except OSError:
        return ImageFont.load_default()


def name_png(name: str, dst: Path) -> Path:
    """The name in white on a dark strip, sized for the frame; transparent around it."""
    w, _ = frame.size()
    font = _font(max(28, w // 18))
    box = ImageDraw.Draw(Image.new("RGBA", (8, 8))).textbbox((0, 0), name, font=font)
    pad = max(12, w // 60)
    img = Image.new("RGBA", (box[2] - box[0] + 2 * pad, box[3] - box[1] + 2 * pad), (0, 0, 0, 170))
    ImageDraw.Draw(img).text((pad - box[0], pad - box[1]), name, font=font, fill=(255, 255, 255, 255))
    img.save(dst)
    return dst


def add_names(video: Path, cards: List[dict], work: Path, dst: Path) -> None:
    """cards: [{"name", "at"}]. Each name sits left of centre, above the captions, for NAME_S seconds."""
    args, chain, last = ["-i", str(video)], [], "[0:v]"
    for i, c in enumerate(cards):
        args += ["-i", str(name_png(c["name"], work / f"name-{i}.png"))]
        out = f"[n{i}]"
        chain.append(f"{last}[{i + 1}:v]overlay=x=W*0.07:y=H*0.60:"
                     f"enable='between(t,{c['at']:.2f},{c['at'] + NAME_S:.2f})'{out}")
        last = out
    media.run([*args, "-filter_complex", ";".join(chain), "-map", last, "-map", "0:a?", *media.V_ENC_WORK,
               "-c:a", "copy", str(dst)])


def end_clip(video: Path, title: str, episode: str, seconds: float, work: Path, dst: Path) -> Path:
    """The last frame of `video`, frozen in black and white, with the show's name and the episode number on it."""
    shot = work / "end-frame.png"
    media.last_frame(video, shot)
    w, h = frame.size()
    img = ImageOps.grayscale(Image.open(shot).convert("RGB")).convert("RGB").resize((w, h))
    img = Image.blend(img, Image.new("RGB", (w, h), (0, 0, 0)), 0.35)
    draw = ImageDraw.Draw(img)
    y = int(h * 0.42)
    for text, px in ((title, max(36, w // 12)), (episode, max(24, w // 22))):
        font = _font(px)
        while px > 18 and draw.textlength(text, font=font) > w * 0.86:
            px -= 4
            font = _font(px)
        draw.text(((w - draw.textlength(text, font=font)) / 2, y), text, font=font, fill=(255, 255, 255))
        y += int(px * 1.5)
    card = work / "end-card.png"
    img.save(card)
    media.still_to_clip(card, seconds, dst, motion="static", amount=0.0)
    return dst
