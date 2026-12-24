"""Final approval: YouTube kit, thumbnails, social images.

Nothing is deleted on approval: the working files (images, clips, voice, music…) stay so the video can be
re-opened and edited later. A project's files are deleted only when the project itself is deleted (Trash)."""
import json
import time
from pathlib import Path
from typing import Optional

from app.core import language
from app.media import frame
from app.intelligence import packaging
from app.ai import gemini
from app.ai import llm
from app.media import ffmpeg as media
from app.studio import assets
from app.studio import series
from app.media import sfx
from app.studio import episodes, guidelines, part_labels, storage, uploader
from app.pipeline.images import image_or_reword
from app.core import logs
from app.pipeline.jobs import _channel_brief, _log, _p, _progress


def _finalize_part(slug: str, d: dict) -> None:
    """A part of a long video: check its video, keep everything (it can be re-opened), tell the series."""
    pdir = _p(slug)
    final = pdir / d["final"]["video"].split("?")[0]
    if not final.exists() or media.duration(final) < 1:
        raise RuntimeError("The part's video failed verification")
    storage.update(slug, lambda x: x.__setitem__("stage", "done"))
    _log(slug, "Part approved - kept for the complete video (working files kept for re-editing)")
    series.on_part_done(slug)


def finalize(slug: str) -> None:
    d = storage.load(slug)
    if (d.get("approvals") or {}).get("final", {}).get("status") != "approved":
        raise RuntimeError("The final video has not been approved")
    part_of = d.get("part_of")
    if part_of:
        m = storage.load(part_of["id"]) if storage.project_dir(part_of["id"]).exists() else {}
        if not series.is_episodes(m.get("series")):
            return _finalize_part(slug, d)   # joined later into one video; an episode gets its own full kit below
    pdir = _p(slug)
    pub = pdir / "publish"
    final = pdir / d["final"]["video"].split("?")[0]

    # --- YouTube kit
    _progress(slug, 0, 3, "Writing YouTube title, description, chapters & tags…")
    from app.studio import growth
    starts = [f"{int(x['start'] // 60)}:{int(x['start'] % 60):02}" for x in growth.scene_timeline(d)]
    research = None if (d.get("research") or {}).get("skipped") else d.get("research")
    kit = guidelines.resolve("youtube.kit")
    version = guidelines.version(kit)
    meta = llm.youtube_metadata(d["script"], starts, research, _channel_brief(d))
    kit_exposure = {kit: version} if version and version == guidelines.version(kit) else {}
    meta["sources"] = [{"title": s["title"], "url": s["url"]} for s in (research or {}).get("sources", [])
                       if s.get("seen_in_search")]
    meta["credits"] = sfx.credits(d["script"]["scenes"])
    if meta["credits"]:
        (pdir / "production" / "credits.md").write_text(
            "# Credits\n\nSound effects (Creative Commons Attribution):\n\n"
            + "\n".join(f"- {c}" for c in meta["credits"]) + "\n", encoding="utf-8")
    meta = fit_youtube(meta)
    meta["title"] = part_labels.named(d, d["script"].get("title_hi", "")) or part_labels.title(d, meta.get("title") or "")
    meta["title_options"] = [part_labels.title(d, t) for t in meta.get("title_options") or []]
    if d["settings"].get("disclaimer"):
        from app.studio import policy
        t = policy.disclaimer(d)
        if language.of_settings(d.get("settings")) == language.ENGLISH:     # EN: an English video's text is English only
            t = {k: v for k, v in t.items() if k not in ("hi", "short_hi")}
            note = f"\n\n⚠️ Disclaimer: {t['en']}"
        else:
            note = f"\n\n⚠️ Disclaimer: {t['en']}\n{t['hi']}"
        meta["full_description"] = (meta["full_description"][:5000 - len(note)] + note)
        meta["disclaimer"] = t
    write_youtube_files(slug, meta)

    _progress(slug, 1, 3, "Drawing the thumbnails…")
    thumbs = make_thumbnails(slug, d, meta)
    _progress(slug, 1, 3, "Launch check: would people click? (thumbnail on a phone + every title)…")
    thumbs["launch"] = launch_check(slug, d, meta)
    _log(slug, "Publishing materials saved: publish/youtube-metadata.md, "
               f"publish/thumbnail-title.jpg (title text check: {'passed' if thumbs['title_ok'] else 'NEEDS A LOOK'}). "
               "Instagram/Status versions: on request (Publish tab)")

    # --- verify before deleting anything
    _progress(slug, 2, 3, "Verifying final files, then cleaning up…")
    info = media.probe(final)
    if float(info["format"]["duration"]) < 1:
        raise RuntimeError("Final video failed verification")
    for f in (pub / "thumbnail-title.jpg", pub / "youtube-metadata.md"):
        if not f.exists() or f.stat().st_size == 0:
            raise RuntimeError(f"{f.name} is missing")

    episodes.save_kit(slug)   # the look and characters, for a next episode

    def fn(x):
        x["final"]["youtube"] = meta
        if kit_exposure or x.get("learning_exposure"):
            x.setdefault("learning_exposure", {})["kit"] = kit_exposure
            x["learning_exposure"]["kit_title"] = meta["title"]
        x["final"].update(thumbs)
        x["stage"] = "done"
        x.setdefault("log", []).append({"at": time.time(), "event": "Video complete. Working files kept - "
                                        "re-open it to edit; they are deleted only when the project is deleted."})
    storage.update(slug, fn)
    try:
        from app.intelligence import production
        production.keep(slug)            # how it was made, kept for later comparison
    except Exception as e:  # noqa: BLE001 - counting never matters more than the finished video
        logs.record("production", e)
    if part_of:
        series.on_part_done(slug)        # an episode of a long story: the series moves on


YT_TITLE_MAX = 100


YT_DESC_MAX = 5000


def _yt_clean(t: str) -> str:
    """YouTube rejects < and > in titles/descriptions."""
    return t.replace("<", "‹").replace(">", "›").strip()


def _cut(t: str, limit: int) -> str:
    """Shorten to `limit` characters at a word boundary, ending with …"""
    t = " ".join(_yt_clean(t).split()) if "\n" not in t else _yt_clean(t)
    if len(t) <= limit:
        return t
    cut = t[:limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit * 0.6 else cut).rstrip(" ,।|-") + "…"


def fit_youtube(meta: dict) -> dict:
    """Titles ≤ 100 characters, full description ≤ 5000 (YouTube's limits).
    The description keeps its main text, chapters and hashtags first; sources are dropped from the end
    of the list only if needed (all sources stay in research/sources.md)."""
    meta["title_options"] = [_cut(t, YT_TITLE_MAX) for t in meta.get("title_options", [])]
    meta["title"] = _cut(meta.get("title", ""), YT_TITLE_MAX)
    meta["tags"] = uploader.fit_tags(meta.get("tags"))
    body = _yt_clean(meta.get("description", ""))
    chapters = ("⏱️ Chapters\n" + "\n".join(f"{c['time']} {_yt_clean(c['title'])}" for c in meta["chapters"])
                if meta.get("chapters") else "")
    tags_line = " ".join(meta.get("hashtags", []))
    sources = [f"- {_yt_clean(x['title'])}: {x['url']}" for x in meta.get("sources", [])]

    credits = ("🔊 Sound effects\n" + "\n".join(f"- {c}" for c in meta["credits"])) if meta.get("credits") else ""

    def build(src_lines, desc):
        parts = [desc, chapters]
        if src_lines:
            more = len(sources) - len(src_lines)
            parts.append(language.pick("📚 स्रोत / Sources", "📚 Sources") + "\n" + "\n".join(src_lines)
                         + (f"\n(+{more} more in the video's research notes)" if more else ""))
        parts += [credits, tags_line]  # attribution is required by the licence - never dropped
        return "\n\n".join(p for p in parts if p)

    shown = list(sources)
    full = build(shown, body)
    while len(full) > YT_DESC_MAX and shown:
        shown.pop()
        full = build(shown, body)
    if len(full) > YT_DESC_MAX:  # still too long without sources → shorten the main text
        room = YT_DESC_MAX - (len(full) - len(body))
        body = _cut(body, max(200, room))
        full = build(shown, body)
    meta["full_description"] = full[:YT_DESC_MAX]
    meta["sources_shown"] = len(shown)
    meta["limits"] = {"title_max": YT_TITLE_MAX, "description_max": YT_DESC_MAX,
                      "description_chars": len(meta["full_description"])}
    return meta


def write_youtube_files(slug: str, meta: dict) -> None:
    pub = _p(slug) / "publish"
    full_desc = meta["full_description"]
    (pub / "youtube-metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (pub / "youtube-metadata.md").write_text("\n".join([
        "# YouTube publishing materials", "",
        f"Limits: title ≤ {YT_TITLE_MAX} characters, description ≤ {YT_DESC_MAX} characters "
        f"(this one: {len(full_desc)}).", "",
        "## Title options", *[f"- {x} ({len(x)} chars)" for x in meta["title_options"]],
        "", f"**Recommended:** {meta['title']}", "", "## Description", "", full_desc, "",
        "## Tags", "", ", ".join(meta["tags"]), "", f"## Category\n\n{meta['category']}", "",
        f"## Pinned comment\n\n{meta['pinned_comment']}", "",
        "## Notes", "", f"- Upload the {language.srt_suffix()} file as {language.name()} captions if subtitles are not burned in.",
        "- Set YouTube's \"Altered or synthetic content\" option to Yes.", ""]), encoding="utf-8")


# how exactly lettering is copied; the Hindi wordings are the ones used before EN, byte for byte
COPY_HI_EDIT = ("Copy every letter and matra exactly as given (it is Hindi in Devanagari script - do not translate, "
                "transliterate or change it).")
COPY_HI = ("Copy every letter and matra exactly as given (Hindi in Devanagari script - do not translate, transliterate "
           "or change it).")
COPY_EN = ("Copy every letter exactly as given, with the same spelling and capitals (English - do not translate or "
           "change it).")


def _norm_text(t: str) -> str:
    return "".join(ch for ch in t if ch.isalnum())


def thumbnail_size(slug: str) -> tuple:
    """1280x720, or 720x1280 for a vertical video (both well under YouTube's 2 MB)."""
    return (720, 1280) if frame.of(storage.load(slug)) == frame.VERTICAL else (1280, 720)


def _save_jpg(src: Path, dst: Path, size=(1280, 720)) -> None:
    from PIL import Image, ImageOps
    img = Image.open(src).convert("RGB")
    img = img.resize(size) if size[0] > size[1] else ImageOps.fit(img, size, Image.LANCZOS)     # never squeezed
    assets.write(dst, lambda part: img.save(part, "JPEG", quality=90))


def _fit_jpg(src: Path, dst: Path, size) -> None:
    """Centre-crop to the target shape, then resize (no stretching, no borders)."""
    from PIL import Image
    img = Image.open(src).convert("RGB")
    W, H = size
    w, h = img.size
    if w / h > W / H:
        nw = int(h * W / H)
        img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w * H / W)
        img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    img = img.resize(size, Image.LANCZOS)
    assets.write(dst, lambda part: img.save(part, "JPEG", quality=92, optimize=True))


def add_title(slug: str, text: str, tries: int = 3, base: Optional[Path] = None, out: Optional[Path] = None,
              size=None, where: str = "YouTube thumbnail") -> bool:
    """Draw `text` onto a no-title thumbnail (default: the YouTube one → publish/thumbnail-title.jpg).
    Re-reads the result and retries until the spelling matches. Returns True if the text was verified."""
    pub = _p(slug) / "publish"
    base = base or _picture(slug)
    lettered = base.name == "thumbnail-title.jpg"
    out = out or pub / "thumbnail-title.jpg"
    out_png = out.parent / f".{out.stem}.png"
    size = size or thumbnail_size(slug)
    portrait = size[1] > size[0]
    place = ("centred, in the lower-middle of the picture - keep it out of the top 15% and bottom 20%, where "
             "Instagram/WhatsApp show their buttons" if portrait else "placed on the emptier side")
    ok = False
    for attempt in range(1, tries + 1):
        try:
            with assets.about(purpose=f"title on {where}"):
                gemini.image(
                (f"Replace the title text on this {where} with exactly this: \"" if lettered
                 else f"Add this exact title text to this {where}: \"") + text + "\". "
                + language.pick(COPY_HI_EDIT, COPY_EN) + " Make it large, bold and readable on a phone: bright yellow or white letters with a "
                f"thick dark outline, {place}. {FIT}Keep the rest of the picture and its shape unchanged. No other text.",
                out_png, edit=base, aspect=f"{size[0] // _gcd(*size)}:{size[1] // _gcd(*size)}")
        except Exception as e:  # noqa: BLE001  - fall back to drawing the text locally
            _log(slug, f"{where} title: AI drawing failed ({str(e)[:80]})")
            out_png.unlink(missing_ok=True)
            break
        seen = gemini.read_text_in_image(out_png)
        ok = _norm_text(seen) == _norm_text(text)
        if ok:
            break
        _log(slug, f"{where} title attempt {attempt}: text read back as '{seen[:60]}' - retrying" if attempt < tries
             else f"{where} title: text still reads '{seen[:60]}' after {tries} tries - please check it")
    # local lettering goes only on a picture without text, or it would be written over the old title
    if not ok and not lettered and media.thumbnail_with_text(base, text, out_png.with_suffix(".jpg"), size):
        assets.keep(out)
        out_png.with_suffix(".jpg").replace(out)  # exact local text rendering
        out_png.unlink(missing_ok=True)
        return True
    if not out_png.exists():
        raise RuntimeError(f"couldn't draw the title (AI failed and no local {language.name()} text rendering available)")
    _fit_jpg(out_png, out, size)
    assets.became(out_png, out)
    out_png.unlink(missing_ok=True)
    return ok


def _picture(slug: str) -> Path:
    """The picture other versions are made from: an older video's clean thumbnail, else the titled one."""
    pub = _p(slug) / "publish"
    return pub / "thumbnail.jpg" if (pub / "thumbnail.jpg").exists() else pub / "thumbnail-title.jpg"


FIT = ("The whole text must fit inside the picture, clear of every edge, on at most three lines - "
       "make the letters smaller rather than cut anything off. ")


def draw_titled(slug: str, prompt: str, title: str, out: Path, label: str = "Thumbnail", tries: int = 3) -> bool:
    """One picture with the title already in it. The lettering is read back; if it stays wrong, a picture without
    text is drawn and the title is written on it here. Returns True if the text is verified."""
    raw = out.parent / f".{out.stem}.png"
    size = thumbnail_size(slug)
    shape = {"aspect": "9:16"} if size[1] > size[0] else {}
    if shape:
        prompt = f"{prompt}\n{frame.PICTURE_NOTE}"
    ask = (f"{prompt}\nWrite this exact title text large in the picture: \"{title}\". "
           + language.pick(COPY_HI, COPY_EN) + " Bright "
           "yellow or white letters with a thick dark outline, readable on a phone. " + FIT + "No other text.")
    ok = False
    for attempt in range(1, tries + 1):
        with assets.about(purpose=label.lower()):
            image_or_reword(slug, label, ask, raw, **shape)
        seen = gemini.read_text_in_image(raw)
        ok = _norm_text(seen) == _norm_text(title)
        if ok:
            break
        _log(slug, f"{label}: text read back as '{seen[:60]}'" + (" - drawing again" if attempt < tries else ""))
    if not ok:
        plain = out.parent / f".{out.stem}-plain.png"
        local = raw.with_suffix(".jpg")
        with assets.about(purpose=label.lower()):
            image_or_reword(slug, label, f"{prompt}\nNo text, letters or logos in the picture.", plain, **shape)
        if media.thumbnail_with_text(plain, title, local, size):
            assets.keep(out)
            local.replace(out)                    # exact local text rendering
            raw.unlink(missing_ok=True)
            plain.unlink(missing_ok=True)
            return True
        plain.unlink(missing_ok=True)
        _log(slug, f"{label}: the title could not be verified - please check the spelling")
    _save_jpg(raw, out, size)
    assets.became(raw, out)
    raw.unlink(missing_ok=True)
    return ok


def _gcd(a: int, b: int) -> int:
    import math
    return math.gcd(a, b)


# Sizes per the platforms' own guidance: Instagram feed portrait 1080x1350 (4:5); Instagram Story/Reel cover and
# WhatsApp Status 1080x1920 (9:16), with the top ~14% and bottom ~20% covered by the apps' buttons.
SOCIAL = {
    "instagram_post": {"label": "Instagram post", "file": "instagram-post", "size": (1080, 1350), "aspect": "4:5",
                       "use": "Instagram feed post (portrait 4:5)"},
    "story_status": {"label": "WhatsApp Status / Instagram Story", "file": "story-status", "size": (1080, 1920),
                     "aspect": "9:16", "use": "WhatsApp Status, Instagram Story and Reel cover (vertical 9:16)"},
}


def _social_plain(src: Path, dst: Path, spec: dict, slug: str) -> None:
    """Recompose the YouTube thumbnail for a portrait format with the AI (extends the scene instead of cropping);
    if the AI fails, fall back to the picture over a blurred copy of itself."""
    tmp = dst.parent / f".{dst.stem}.png"
    try:
        with assets.about(purpose=f"{spec['label']} picture"):
            gemini.image(
            f"Recompose this YouTube thumbnail as a {spec['use']} image. Keep the same subject, characters, art "
            "style, colours and lighting. Extend the scene naturally above and below - do not stretch, squash, "
            "add borders or blur. Keep the main subject large and centred, with nothing important in the top 15% "
            "or bottom 20% (the apps put buttons there). Remove all text, letters, logos and watermarks.",
            tmp, edit=src, aspect=spec["aspect"])
        from PIL import Image
        w, h = Image.open(tmp).size
        if w >= h:  # the model ignored the shape - a centre crop would lose most of the picture
            raise ValueError("image came back landscape")
        _fit_jpg(tmp, dst, spec["size"])
        assets.became(tmp, dst)
    except Exception as e:  # noqa: BLE001
        _log(slug, f"{spec['label']}: AI recompose failed ({str(e)[:80]}) - used the thumbnail over a blurred background")
        from PIL import Image, ImageFilter
        W, H = spec["size"]
        img = Image.open(src).convert("RGB")
        from PIL import ImageOps
        bg = ImageOps.fit(img, (W, H)).filter(ImageFilter.GaussianBlur(40))
        fg = ImageOps.contain(img, (W, H), Image.LANCZOS)
        bg.paste(fg, ((W - fg.width) // 2, max(0, int(H * 0.42) - fg.height // 2)))
        assets.write(dst, lambda part: bg.save(part, "JPEG", quality=92, optimize=True))
    finally:
        tmp.unlink(missing_ok=True)


def make_social(slug: str, title: str, redo_plain: bool = True) -> dict:
    """Instagram post + WhatsApp Status/Instagram Story versions, each with and without the title.
    publish/social/<name>.jpg and <name>-title.jpg. A failure here never blocks the YouTube kit."""
    pub = _p(slug) / "publish"
    src = _picture(slug)
    sdir = pub / "social"
    sdir.mkdir(parents=True, exist_ok=True)
    v = int(time.time())
    out = {}
    for key, spec in SOCIAL.items():
        plain, titled = sdir / f"{spec['file']}.jpg", sdir / f"{spec['file']}-title.jpg"
        try:
            if redo_plain or not plain.exists():
                _social_plain(src, plain, spec, slug)
            ok = add_title(slug, title, base=plain, out=titled, size=spec["size"], where=spec["use"] + " image")
            out[key] = {"label": spec["label"], "size": f"{spec['size'][0]}×{spec['size'][1]}",
                        "plain": f"publish/social/{plain.name}?v={v}", "title": f"publish/social/{titled.name}?v={v}",
                        "title_ok": ok}
        except Exception as e:  # noqa: BLE001
            _log(slug, f"{spec['label']} thumbnail failed: {str(e)[:150]}")
    return out


def launch_check(slug: str, d: dict, meta: dict) -> dict:
    """Score the thumbnail as a phone viewer sees it and pair it with every title option; a weak thumbnail
    (below 5/10) is redrawn once with the fixes, then the best title is suggested."""
    from app.ai import inspect
    pub = _p(slug) / "publish"
    titles = [t for t in dict.fromkeys([meta.get("title"), *(meta.get("title_options") or [])]) if t]
    promise = (d.get("brief") or {}).get("promise", "")
    r = inspect.thumbnail_check(pub / "thumbnail-title.jpg", titles, promise)
    if r.get("score") is not None and r["score"] < 5 and r.get("fix_prompt"):
        _log(slug, f"Launch check: thumbnail {r['score']}/10 ({'; '.join(r.get('issues', []))[:160]}) - redrawing once")
        title = _thumbnail_text(d)
        draw_titled(slug, f"{d['script']['style_bible']}\n\nYouTube thumbnail, bold, high contrast, one clear subject, "
                    f"strong emotion readable on a phone. {meta['thumbnail_prompt_en']}\nImprove: {r['fix_prompt']}",
                    title, pub / "thumbnail-title.jpg", "Thumbnail, redrawn after the launch check")
        r2 = inspect.thumbnail_check(pub / "thumbnail-title.jpg", titles, promise)
        r = {**r2, "redrawn_from": r.get("score")} if r2.get("score") is not None else r
    if r.get("best_title"):
        _log(slug, f"Launch check: thumbnail {r.get('score')}/10 · best title: {r['best_title'][:90]}")
    return r


def _thumbnail_text(d: dict) -> str:
    """What you typed for the thumbnail; else, for an episode, its number, name and part (the series name is already
    in the video's title); else the script's title."""
    own, script = d["settings"].get("thumbnail_title"), d["script"]["title_hi"]
    if own:
        return part_labels.title(d, own)
    name = part_labels.named(d, script)
    return name.split(" | ", 1)[-1] if name else part_labels.title(d, script)


def make_thumbnails(slug: str, d: dict, meta: dict) -> dict:
    """One picture: publish/thumbnail-title.jpg, drawn with the video title in it."""
    pub = _p(slug) / "publish"
    title = _thumbnail_text(d)
    ok = draw_titled(slug, f"{d['script']['style_bible']}\n\nYouTube thumbnail, bold, high contrast, dramatic lighting. "
                     f"{meta['thumbnail_prompt_en']}", title, pub / "thumbnail-title.jpg")
    social = {}   # Instagram / Status versions are made only when asked for (Publish tab) - 2-8 more paid images
    v = int(time.time())
    return {"thumbnail": f"publish/thumbnail-title.jpg?v={v}", "thumbnail_title": f"publish/thumbnail-title.jpg?v={v}",
            "thumbnail_title_text": title, "title_ok": ok, "social": social}


def draw_concept(slug: str, n: int) -> None:
    """One of the kit's thumbnail concepts, drawn because you asked (a paid picture)."""
    d = storage.load(slug)
    concept = packaging.concepts(d)[n - 1]
    _progress(slug, 0, 1, f"Drawing thumbnail concept {n}…")
    pub = _p(slug) / "publish"
    out = pub / f"thumbnail-concept-{n}.jpg"
    draw_titled(slug, f"{d['script']['style_bible']}\n\nYouTube thumbnail, bold, high contrast, one clear subject, "
                f"readable on a phone. {concept['prompt_en']}", concept["text_hi"], out, f"Thumbnail concept {n}")
    rel = f"publish/{out.name}"
    storage.update(slug, lambda x: x["final"].setdefault("packaging", {}).setdefault("images", {}).__setitem__(str(n), rel))


def use_concept(slug: str, n: int) -> None:
    """Make a drawn concept the thumbnail. The one it replaces is kept; nothing is changed on YouTube."""
    d = storage.load(slug)
    rel = ((d.get("final") or {}).get("packaging") or {}).get("images", {}).get(str(n))
    src = _p(slug) / str(rel or "")
    if not rel or not src.is_file():
        raise FileNotFoundError("Draw that concept first")
    packaging.note(slug, "before changing the thumbnail")
    assets.put(src, _p(slug) / "publish" / "thumbnail-title.jpg")
    _in_use(slug)
    packaging.note(slug, f"concept {n} put in use")


def _in_use(slug: str) -> None:
    rel = f"publish/thumbnail-title.jpg?v={int(time.time())}"
    storage.update(slug, lambda x: x["final"].update(thumbnail=rel, thumbnail_title=rel, title_ok=True))


def thumbnail_choices(slug: str) -> list:
    """Every thumbnail this project has: earlier versions, drawn concepts, and pictures you or BHIM added. Newest
    first, each picture once, without the one in use."""
    root = _p(slug)
    found = [f for f in (root / "uploads").glob("*") if f.suffix.lower() in (".jpg", ".jpeg", ".png")]
    found += (root / "publish").glob("thumbnail*.jpg")
    found += (root / "takes" / "publish").glob("thumbnail*.jpg")
    current = root / "publish" / "thumbnail-title.jpg"
    seen = {current.read_bytes()} if current.is_file() else set()
    out = []
    for f in sorted((f for f in found if f.is_file() and not f.is_symlink()), key=lambda f: -f.stat().st_mtime):
        data = f.read_bytes()
        if data not in seen:
            seen.add(data)
            out.append(f.relative_to(root).as_posix())
    return out


def choose_thumbnail(slug: str, path: str) -> None:
    """Make a picture you picked the thumbnail (in the video's shape). The one it replaces is kept; YouTube is not changed."""
    if path not in thumbnail_choices(slug):
        raise FileNotFoundError("That picture is not in this project")
    packaging.note(slug, "before changing the thumbnail")
    _fit_jpg(_p(slug) / path, _p(slug) / "publish" / "thumbnail-title.jpg", thumbnail_size(slug))
    _in_use(slug)
    packaging.note(slug, "a picture you picked put in use")
    _log(slug, f"Thumbnail changed to {path}")


def redo_title_thumbnail(slug: str, text: str) -> None:
    text = part_labels.title(storage.load(slug), text)
    _progress(slug, 0, 2, "Redrawing the thumbnail title…")
    ok = add_title(slug, text)
    social = {}
    if (storage.load(slug).get("final") or {}).get("social"):    # only versions you asked for before (paid pictures)
        _progress(slug, 1, 2, "Redrawing the Instagram & WhatsApp Status titles…")
        social = make_social(slug, text, redo_plain=False)
    v = int(time.time())

    def fn(x):
        x["settings"]["thumbnail_title"] = text
        x["final"].update(thumbnail_title=f"publish/thumbnail-title.jpg?v={v}", thumbnail_title_text=text, title_ok=ok)
        x["final"]["social"] = {**(x["final"].get("social") or {}), **social}
    storage.update(slug, fn)
    _log(slug, f"Titled thumbnail redrawn with '{text}' (check: {'passed' if ok else 'NEEDS A LOOK'})")


def redo_social(slug: str) -> None:
    d = storage.load(slug)
    title = d["settings"].get("thumbnail_title") or (d.get("final") or {}).get("thumbnail_title_text") \
        or d["script"]["title_hi"]
    _progress(slug, 0, 1, "Making Instagram & WhatsApp Status thumbnails…")
    social = make_social(slug, title)
    storage.update(slug, lambda x: x["final"].update(social=social))
    _log(slug, f"Social thumbnails made: {', '.join(s['label'] for s in social.values()) or 'none'}")
