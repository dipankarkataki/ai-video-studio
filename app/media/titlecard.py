"""Cinematic title card: the video's Hindi title (and English title) appears over the first scene right after the
intro, in a font and style that fit the genre, animates in, holds, and fades away while the story continues.

Fonts: free Google Fonts with Devanagari (SIL Open Font License) in assets/fonts/genre/.
The title is drawn with Pillow (correct Hindi shaping via raqm) and animated with ffmpeg.
"""
import re
from pathlib import Path
from typing import Optional

from app.studio import genres
from app.media import ffmpeg as media
from app.core.config import ROOT, can_draw_text, text_layout
from app.media import frame

FONT_DIR = ROOT / "assets" / "fonts" / "genre"
START = 0.8        # seconds into the story before the title appears
HOLD = 5.0         # seconds on screen (fades included)

#   font, main colour, glow colour (None = no glow), outline colour, English-subtitle colour, motion
STYLES = {
    "devotional":   ("YatraOne", (255, 214, 120), (255, 140, 0), (90, 30, 0), (255, 236, 200), "rise"),
    "educational":  ("Baloo2", (255, 255, 255), (60, 140, 255), (10, 30, 70), (200, 225, 255), "zoom"),
    "history":      ("RozhaOne", (236, 200, 120), (140, 90, 20), (30, 20, 5), (235, 220, 190), "zoom"),
    "horror":       ("Jaini", (230, 25, 25), (150, 0, 0), (0, 0, 0), (210, 200, 200), "flicker"),
    "mystery":      ("Eczar", (232, 236, 242), (40, 160, 170), (0, 0, 0), (180, 210, 215), "zoom"),
    "fantasy":      ("Amita", (255, 220, 130), (170, 90, 255), (40, 10, 60), (235, 220, 255), "zoom"),
    "scifi":        ("Sarpanch", (185, 250, 255), (0, 200, 255), (0, 20, 40), (160, 230, 255), "zoom"),
    "comedy":       ("Kalam", (255, 230, 40), None, (200, 30, 90), (255, 255, 255), "pop"),
    "kids":         ("Modak", (255, 215, 0), None, (230, 40, 140), (255, 255, 255), "pop"),
    "motivational": ("Khand", (255, 255, 255), (255, 120, 0), (40, 15, 0), (255, 215, 170), "zoom"),
}


def style(genre: str) -> dict:
    g = genres.main(genre)   # a mixed genre uses its main genre's font
    font, fill, glow, outline, sub, motion = STYLES.get(g, STYLES["educational"])
    return {"genre": g, "font": FONT_DIR / f"{font}.ttf", "font_name": font, "fill": fill, "glow": glow,
            "outline": outline, "sub": sub, "motion": motion}


def available(text: str = "") -> bool:
    """The title can be lettered here. With no text given: can Hindi be lettered (the question asked before EN)."""
    return can_draw_text(text) if text else media.pillow_can_shape_devanagari()


def _fit(draw, text: str, font_path: Path, max_w: int, start: int):
    from PIL import ImageFont
    size = start
    while size > 40:
        font = ImageFont.truetype(str(font_path), size, layout_engine=text_layout())
        words, lines, cur = text.split(), [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if draw.textlength(trial, font=font) > max_w and cur:
                lines.append(cur)
                cur = w
            else:
                cur = trial
        lines.append(cur)
        if len(lines) == 2:  # balance the two lines (a long line over a short one looks unbalanced)
            splits = [(" ".join(words[:k]), " ".join(words[k:])) for k in range(1, len(words))]
            lines = list(min(splits, key=lambda p: max(draw.textlength(p[0], font=font),
                                                       draw.textlength(p[1], font=font))))
        if len(lines) <= 2 and all(draw.textlength(x, font=font) <= max_w for x in lines):
            return font, lines
        size = int(size * 0.9)
    return font, lines


def render(title_hi: str, title_en: str, genre: str, dst: Path, size=None) -> Path:
    """Transparent PNG of the title in the genre's style (soft dark halo behind it for readability)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    size = size or frame.size()
    W, H = size
    st = style(genre)
    font_path = st["font"] if st["font"].exists() else media.TITLE_FONT_FILE
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    probe = ImageDraw.Draw(img)
    font, lines = _fit(probe, title_hi.strip(), font_path, int(W * 0.78), int(H * 0.15))
    fs = font.size
    step = int(fs * 1.22)
    sub = re.sub(r"\s+", " ", (title_en or "").strip()).upper()[:70]
    sub_font = ImageFont.truetype(str(font_path), max(22, int(fs * 0.26)), layout_engine=text_layout())
    # the English line is letter-spaced, so it is far wider than it reads: it wraps rather than leaving the picture
    subs, room = [], W * 0.86
    for word in sub.split():
        joined = f"{subs[-1]} {word}" if subs else word
        if subs and probe.textlength(" ".join(joined), font=sub_font) <= room:
            subs[-1] = joined
        else:
            subs.append(word)
    subs, sub_step = subs[:3], int(sub_font.size * 1.6)
    block_h = step * len(lines) + (int(fs * 0.55) + sub_step * (len(subs) - 1) if subs else 0)
    y0 = (H - block_h) // 2

    # soft dark halo so the title reads on any picture
    halo = Image.new("RGBA", size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    widest = max(probe.textlength(x, font=font) for x in lines)
    pad_x, pad_y = int(widest * 0.18) + 80, int(block_h * 0.45) + 40
    hd.ellipse((W / 2 - widest / 2 - pad_x, y0 - pad_y, W / 2 + widest / 2 + pad_x, y0 + block_h + pad_y),
               fill=(0, 0, 0, 150))
    img = Image.alpha_composite(img, halo.filter(ImageFilter.GaussianBlur(int(H * 0.06))))

    def draw_text(layer, fill, stroke, stroke_fill):
        d = ImageDraw.Draw(layer)
        y = y0
        for line in lines:
            x = (W - d.textlength(line, font=font)) / 2
            d.text((x, y), line, font=font, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
            y += step
        for n, part in enumerate(subs):
            spaced = " ".join(part)  # letter-spaced English line
            x = (W - d.textlength(spaced, font=sub_font)) / 2
            d.text((x, y + int(fs * 0.08) + n * sub_step), spaced, font=sub_font, fill=st["sub"] + (235,),
                   stroke_width=max(1, stroke // 3), stroke_fill=stroke_fill)

    if st["glow"]:
        glow = Image.new("RGBA", size, (0, 0, 0, 0))
        draw_text(glow, st["glow"] + (255,), max(4, fs // 14), st["glow"] + (255,))
        glow = glow.filter(ImageFilter.GaussianBlur(max(8, fs // 7)))
        img = Image.alpha_composite(img, glow)
        img = Image.alpha_composite(img, glow)
    text = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_text(text, st["fill"] + (255,), max(3, fs // 20), st["outline"] + (255,))
    img = Image.alpha_composite(img, text)
    dst.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst)
    return dst


def _filter(motion: str, start: float, dur: float) -> tuple:
    """(title-stream filter, overlay enable/position) for the genre's motion."""
    fi, fo = (0.35, 1.0) if motion == "pop" else (1.2, 1.3)
    if motion == "pop":     # springs in, settles, then fades
        z = "if(lt(t,0.45),0.6+0.4*sin(t/0.45*PI/2)*1.08,1.03-0.03*min(1,(t-0.45)/0.4))"
    elif motion == "rise":  # gentle zoom + drifts upward (devotional)
        z = f"1+0.03*t/{dur:.2f}"
    else:                   # slow cinematic push-in
        z = f"1+0.07*t/{dur:.2f}"
    # fade while the picture still has one fixed size, then zoom it (FFmpeg 9 refuses to fade frames that change size)
    title = (f"[1:v]format=rgba,fade=t=in:st=0:d={fi}:alpha=1,fade=t=out:st={dur - fo:.2f}:d={fo}:alpha=1,"
             f"scale=w='trunc(iw*({z})/2)*2':h=-2:eval=frame,"
             f"setpts=PTS+{start:.2f}/TB[ttl]")
    enable = f"between(t,{start:.2f},{start + dur:.2f})"
    if motion == "flicker":  # horror: two quick flickers as it appears and one before it goes
        enable += (f"*not(between(t,{start + 0.55:.2f},{start + 0.62:.2f}))*not(between(t,{start + 0.9:.2f},"
                   f"{start + 0.95:.2f}))*not(between(t,{start + dur - 1.6:.2f},{start + dur - 1.52:.2f}))")
    y = "(H-h)/2" if motion != "rise" else f"(H-h)/2+40*(1-min(1,(t-{start:.2f})/{dur:.2f}))"
    return title, enable, y


def overlay(video: Path, png: Path, genre: str, dst: Path, start: float = START, dur: float = HOLD,
            encode_again: bool = False) -> None:
    """Animate the title PNG over the start of `video` (audio copied untouched). encode_again: see media.build_scene."""
    st = style(genre)
    total = media.duration(video)
    dur = max(2.0, min(dur, total - start - 0.2))
    title, enable, y = _filter(st["motion"], start, dur)
    fc = f"{title};[0:v][ttl]overlay=x=(W-w)/2:y='{y}':enable='{enable}':eof_action=pass:format=auto[v]"
    media.run(["-i", str(video), "-loop", "1", "-t", f"{dur:.2f}", "-i", str(png), "-filter_complex", fc,
               "-map", "[v]", "-map", "0:a?", *(media.V_ENC_WORK if encode_again else media.V_ENC), "-c:a", "copy", str(dst)])


def apply(video: Path, title_hi: str, title_en: str, genre: str, work: Path, encode_again: bool = False) -> bool:
    """Put the title card on a scene file in place. False if Hindi text can't be drawn on this computer."""
    if not available(title_hi) or not title_hi.strip():
        return False
    png = render(title_hi, title_en, genre, work / "title-card.png")
    out = video.with_name(video.stem + "-titled.mp4")
    overlay(video, png, genre, out, encode_again=encode_again)
    out.replace(video)
    return True


def preview(title_hi: str, title_en: str, genre: str, background: Optional[Path], work: Path) -> Path:
    """A 7-second sample clip over the first image (or a dark gradient)."""
    work.mkdir(parents=True, exist_ok=True)
    bg = work / "title-bg.mp4"
    w, h = frame.size()
    if background and background.exists():
        media.run(["-loop", "1", "-i", str(background), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                   "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},format=yuv420p",
                   "-t", "7", *media.V_ENC, *media.A_ENC, "-shortest", str(bg)])
    else:
        media.run(["-f", "lavfi", "-i", f"gradients=s={w}x{h}:c0=0x101020:c1=0x302040:d=7:speed=0.02",
                   "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "7", *media.V_ENC, *media.A_ENC,
                   "-shortest", str(bg)])
    out = work / "title-preview.mp4"
    overlay(bg, render(title_hi, title_en, genre, work / "title-card.png"), genre, out)
    bg.unlink(missing_ok=True)
    return out
