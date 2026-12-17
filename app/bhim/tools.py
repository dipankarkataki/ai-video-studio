"""Tool registry: built-in tools (trusted code) + dynamic tools created by the Tools Manager (sandboxed).

Every tool has a clear contract: name, description, JSON-schema parameters, which agents may use it, and
returns a dict {"ok": bool, "result"/"error": ..., "files": [paths relative to the session files folder]}.

Dynamic tools have a lifecycle, recorded in their manifest: owner (the agent it was made for), uses, last_used,
used_by. A tool made for a temporary agent is retired with that agent unless another agent used it; the Studio
Doctor retires tools nobody used for a long time and failed ones. Retired = unregistered and archived (status
"retired"), never deleted - restore() brings it back.
"""
import json
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.bhim import research_limit
from app.core import config
from app.ai import gemini
from app.media import ffmpeg as media
from app.media import sounds
from app.bhim import docs, sandbox, store

TOOLS_DIR = store.WORKSPACE / "tools"
TOOLS_DIR.mkdir(parents=True, exist_ok=True)

MEDIA, CONTENT, CREATOR, TOOLS_MGR, BHIM = "media", "content_writer", "creator", "tools_manager", "bhim"
ALL = {MEDIA, CONTENT, CREATOR, TOOLS_MGR, BHIM}


class Cancelled(Exception):
    pass


@dataclass
class Ctx:
    sid: str
    task_id: str
    agent: str
    log: Callable[[str], None] = lambda s: None
    cancelled: Callable[[], bool] = lambda: False
    orchestrator: Any = None
    tools_used: List[str] = field(default_factory=list)

    @property
    def dir(self) -> Path:
        return store.fdir(self.sid)

    def path(self, rel: str) -> Path:
        raw = self.dir / rel
        if not raw.exists() and not raw.is_symlink():
            raise ValueError(f"File not found: {rel}")
        if not sandbox.inside(self.dir, raw):
            raise ValueError(f"'{rel}' is outside this chat's files or is a link - refused")
        return raw.resolve()

    def out(self, filename: str, ext: str) -> Path:
        name = store.safe_name(filename or f"{self.agent}-output", "output")
        if not name.lower().endswith(ext):
            name = Path(name).stem + ext
        return store.unique_path(self.sid, name)

    def done(self, path: Path, desc: str = "") -> str:
        store.register_file(self.sid, path, self.agent, desc)
        return path.relative_to(self.dir).as_posix()


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    agents: set
    fn: Optional[Callable] = None
    required: List[str] = field(default_factory=list)
    dynamic: bool = False


REGISTRY: Dict[str, Tool] = {}


def tool(name, description, params, agents, required=()):
    def deco(fn):
        REGISTRY[name] = Tool(name, description, params, set(agents), fn, list(required))
        return fn
    return deco


_manifest_lock = threading.Lock()


def _manifest(name: str) -> Optional[dict]:
    try:
        return json.loads(_manifest_path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_manifest(name: str, m: dict) -> None:
    mp = _manifest_path(name)
    tmp = mp.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(mp)


def _touch(name: str, agent: str) -> None:
    """Record a use of a dynamic tool (for its lifecycle)."""
    with _manifest_lock:
        m = _manifest(name)
        if not m:
            return
        m["uses"] = int(m.get("uses", 0)) + 1
        m["last_used"] = time.time()
        m["used_by"] = sorted(set(m.get("used_by", [])) | {agent})
        _write_manifest(name, m)


def set_owner(name: str, agent: str) -> None:
    with _manifest_lock:
        m = _manifest(name)
        if m and not m.get("owner"):
            m["owner"] = agent
            _write_manifest(name, m)


def owned_by(agent: str) -> List[str]:
    return [mp.parent.name for mp in TOOLS_DIR.glob("*/manifest.json")
            if (_manifest(mp.parent.name) or {}).get("owner") == agent]


def retire(name: str, why: str) -> bool:
    with _manifest_lock:
        m = _manifest(name)
        if not m or m.get("status") == "retired":
            return False
        m.update(status="retired", retired_at=time.time(), retired_why=why, was=m.get("status"))
        _write_manifest(name, m)
    REGISTRY.pop(name, None)
    return True


def restore(name: str) -> bool:
    with _manifest_lock:
        m = _manifest(name)
        if not m or m.get("status") != "retired":
            return False
        m.update(status=m.get("was") or "ready", restored_at=time.time())
        _write_manifest(name, m)
    if m["status"] == "ready":
        REGISTRY[name] = Tool(name, m["description"], m.get("params", {}), set(m.get("agents") or ALL), None,
                              m.get("required", []), dynamic=True)
    return True


def retire_if_unshared(name: str, owner: str) -> bool:
    """Retire a tool made for a temporary agent unless another (non-builder) agent used it."""
    m = _manifest(name) or {}
    others = set(m.get("used_by", [])) - {owner, TOOLS_MGR}
    return False if others else retire(name, f"made for temporary agent {owner}, used by no one else")


def lifecycle() -> List[dict]:
    out = []
    for mp in sorted(TOOLS_DIR.glob("*/manifest.json")):
        m = _manifest(mp.parent.name) or {}
        out.append({k: m.get(k) for k in ("name", "description", "status", "version", "owner", "uses", "last_used",
                                          "used_by", "created", "retired_at", "retired_why")})
    return out


S = {"type": "string"}
N = {"type": "number"}
SL = {"type": "array", "items": {"type": "string"}}
FILE_HINT = "path of a file in this chat's files (as listed by list_files)"


# ================================================================ files

@tool("list_files", "List every file in this chat (uploads and generated outputs) with type and size.", {}, ALL)
def list_files(ctx: Ctx):
    d = store.load(ctx.sid)
    return {"ok": True, "result": [{k: f[k] for k in ("path", "kind", "size", "by", "desc")} for f in d["files"]]}


@tool("inspect_file", "Check a file and get its details (dimensions, duration, pages, sheets, rows…). "
      "Use it to validate outputs.", {"file": {**S, "description": FILE_HINT}}, ALL, ["file"])
def inspect_file(ctx: Ctx, file: str):
    return {"ok": True, "result": inspect(ctx.path(file))}


def inspect(p: Path) -> dict:
    if sandbox.unsafe_link(p):
        return {"name": p.name, "kind": "other", "bytes": 0, "valid": False, "problem": "links are not allowed"}
    info = {"name": p.name, "kind": store.kind_of(p.name), "bytes": p.stat().st_size}
    ext = p.suffix.lower()
    try:
        if info["bytes"] == 0:
            raise ValueError("file is empty")
        if info["kind"] == "image":
            from PIL import Image
            with Image.open(p) as im:
                info.update(width=im.width, height=im.height, mode=im.mode, frames=getattr(im, "n_frames", 1))
        elif info["kind"] in ("audio", "video"):
            pr = media.probe(p)
            info["seconds"] = round(float(pr["format"].get("duration") or 0), 2)
            for st in pr["streams"]:
                if st["codec_type"] == "video":
                    info.update(width=st.get("width"), height=st.get("height"), video_codec=st.get("codec_name"))
                elif st["codec_type"] == "audio":
                    info["audio_codec"] = st.get("codec_name")
        elif ext == ".pdf":
            raw = p.read_bytes()
            if not raw.startswith(b"%PDF"):
                raise ValueError("not a valid PDF")
            info["pages"] = len(re.findall(rb"/Type\s*/Page[^s]", raw))
        elif ext == ".docx":
            import docx
            dd = docx.Document(str(p))
            info.update(paragraphs=len(dd.paragraphs), images=len(dd.inline_shapes),
                        preview=" ".join(x.text for x in dd.paragraphs[:6])[:300])
        elif ext == ".xlsx":
            import openpyxl
            wb = openpyxl.load_workbook(p)
            info["sheets"] = [{"name": ws.title, "rows": ws.max_row, "columns": ws.max_column} for ws in wb]
        elif ext == ".epub":
            import zipfile
            names = zipfile.ZipFile(p).namelist()
            info.update(valid="mimetype" in names, chapters=len([n for n in names if n.endswith(".xhtml")]) - 1)
        elif ext == ".svg":
            from defusedxml import ElementTree
            ElementTree.parse(p)  # safe against XML bombs / external entities
            info["valid_xml"] = True
        elif ext in (".csv", ".md", ".txt", ".html", ".json", ".xml"):
            text = p.read_text(encoding="utf-8-sig", errors="replace")
            info.update(characters=len(text), lines=text.count("\n") + 1, preview=text[:400])
        info["valid"] = True
    except Exception as e:  # noqa: BLE001
        info.update(valid=False, problem=str(e)[:200])
    return info


@tool("read_file", "Read a file's content: text/markdown/csv/json/docx/xlsx are read directly; PDF, images, "
      "audio and video are read by the AI (description or transcript).",
      {"file": {**S, "description": FILE_HINT}, "question": {**S, "description": "optional: what to look for"},
       "start": {**N, "description": "character offset for long text files (use next_start from the last read)"}},
      ALL, ["file"])
def read_file(ctx: Ctx, file: str, question: str = "", start: float = 0):
    p = ctx.path(file)
    ext = p.suffix.lower()
    if ext in (".txt", ".md", ".csv", ".json", ".html", ".xml", ".svg", ".docx"):
        if ext == ".docx":
            import docx
            text = "\n".join(x.text for x in docx.Document(str(p)).paragraphs)
        else:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        a, page = max(0, int(start or 0)), 60000
        out = {"ok": True, "result": text[a:a + page], "total_chars": len(text)}
        if a + page < len(text):  # long text is read in pages - never silently cut
            out.update(next_start=a + page, note=f"Partial: characters {a}-{a + page} of {len(text)}. "
                                                 f"Call read_file again with start={a + page} to read the rest.")
        return out
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(p, data_only=True)
        return {"ok": True, "result": {ws.title: [list(r) for r in ws.iter_rows(values_only=True, max_row=200)]
                                       for ws in wb}}
    mime = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".gif": "image/gif", ".mp3": "audio/mpeg", ".wav": "audio/wav",
            ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".mp4": "video/mp4", ".webm": "video/webm"}.get(ext)
    if not mime:
        return {"ok": False, "error": f"Can't read {ext} files"}
    if p.stat().st_size > 18 * 1024 * 1024:
        return {"ok": False, "error": "File too large to read with the AI (max 18 MB)"}
    from google.genai import types
    resp = gemini._retry(lambda: gemini.client().models.generate_content(
        model=config.GEMINI_TEXT_MODEL,
        contents=[types.Part.from_bytes(data=p.read_bytes(), mime_type=mime),
                  question or "Extract the full text if this is a document; otherwise describe it in detail "
                              "(transcribe any speech)."]))
    return {"ok": True, "result": (resp.text or "")[:30000]}


@tool("save_text", "Save text content as a file (.md, .txt, .json, .csv, .html, .srt…). Use for long scripts, "
      "chapters or data so they can be reused by other agents.",
      {"filename": S, "content": S}, ALL, ["filename", "content"])
def save_text(ctx: Ctx, filename: str, content: str):
    ext = Path(filename).suffix.lower() or ".md"
    out = ctx.out(filename, ext)
    out.write_text(content, encoding="utf-8")
    return {"ok": True, "files": [ctx.done(out, "text")]}


# ================================================================ media generation

ASPECTS = ["16:9", "1:1", "9:16", "4:3", "3:4"]


def _ratio(path: Path) -> float:
    from PIL import Image
    with Image.open(path) as im:
        return im.width / im.height


def _mostly_tall(paths) -> bool:
    return sum(_ratio(p) < 1 for p in paths) * 2 > len(paths)


def _nearest_aspect(path: Path) -> str:
    r = _ratio(path)
    return min(ASPECTS, key=lambda a: abs(int(a.split(":")[0]) / int(a.split(":")[1]) - r))


@tool("generate_image", "Generate an image from a detailed English prompt (Gemini). Optionally keep the look of "
      "reference images. Never ask for text in the image unless the user wants text. Leave `aspect` out for a "
      "video picture (it takes the video's shape); give it for documents and covers.",
      {"prompt": S, "filename": S, "aspect": {"type": "string", "enum": ASPECTS},
       "reference_files": {**SL, "description": "optional images whose style/characters to keep"},
       "allow_text": {"type": "boolean", "description": "true only if the image must contain written text"}},
      {MEDIA}, ["prompt"])
def generate_image(ctx: Ctx, prompt: str, filename: str = "image", aspect: str = "",
                   reference_files: Optional[List[str]] = None, allow_text: bool = False):
    out = ctx.out(filename, ".png")
    refs = [ctx.path(f) for f in reference_files or []]
    if not aspect:                              # not said: tall references, else the studio's video shape
        from app.studio import prefs
        tall = _mostly_tall(refs) if refs else prefs.value("VIDEO_ORIENTATION") == "vertical"
        aspect = "9:16" if tall else "16:9"
    if aspect == "9:16":
        from app.media import frame
        prompt = f"{prompt}\n{frame.PICTURE_NOTE}"
    if allow_text:
        # gemini.image() always forbids text; pass the prompt through an "edit-free" call instead
        from google.genai import types
        from PIL import Image
        import io
        resp = gemini._retry(lambda: gemini.client().models.generate_content(
            model=config.GEMINI_IMAGE_MODEL, contents=[prompt, *[Image.open(r) for r in refs]],
            config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"],
                                               image_config=types.ImageConfig(aspect_ratio=aspect))))
        part = gemini._first_inline_part(resp)
        if not part:
            return {"ok": False, "error": "No image returned (blocked or failed)"}
        Image.open(io.BytesIO(part.inline_data.data)).convert("RGB").save(out, "PNG")
    else:
        gemini.image(prompt, out, refs=refs, aspect=aspect)
    return {"ok": True, "files": [ctx.done(out, prompt[:120])]}


@tool("edit_image", "Change an existing image as instructed (add/remove objects, restyle, add text…).",
      {"file": {**S, "description": FILE_HINT}, "instruction": S, "filename": S}, {MEDIA}, ["file", "instruction"])
def edit_image(ctx: Ctx, file: str, instruction: str, filename: str = ""):
    src = ctx.path(file)
    out = ctx.out(filename or f"{src.stem}-edited", ".png")
    aspect = _nearest_aspect(src)               # an edit keeps the picture's own shape
    gemini.image(instruction, out, edit=src, aspect=aspect)
    if aspect == "9:16":
        from PIL import Image
        with Image.open(out) as im:
            fitted = gemini._fit_frame(im, aspect)
        fitted.save(out, "PNG")
    return {"ok": True, "files": [ctx.done(out, instruction[:120])]}


@tool("generate_speech", "Text-to-speech voice-over (Hindi, English and other languages). The text is spoken "
      "EXACTLY as written - never include instructions in it.",
      {"text": S, "voice": {**S, "description": "voice id: native Hindi voices like hi-in-storyteller-2 / "
                                               "hi-in-podcaster-6 (see list_voices), or classic names like Kore"}, "filename": S,
       "speed": {**N, "description": "0.85-1.15, 1 = normal"}}, {MEDIA}, ["text"])
def generate_speech(ctx: Ctx, text: str, voice: str = "", filename: str = "voice", speed: float = 1.0):
    from app.ai import voices
    if voice and not voices.is_valid(voice):
        return {"ok": False, "error": f"Unknown voice '{voice}' - call list_voices"}
    out = ctx.out(filename, ".wav")
    gemini.tts(text, voice or config.DEFAULT_VOICE, out)
    media.change_tempo(out, max(0.8, min(1.2, speed or 1.0)))
    return {"ok": True, "files": [ctx.done(out, f"voice {voice}: {text[:80]}")],
            "result": {"seconds": round(media.duration(out), 2)}}


@tool("list_voices", "List narrator voices (native Hindi + classic) with gender, age, dialect and the genres they "
      "fit best. Optional filters.", {"genre": S, "gender": {"type": "string", "enum": ["female", "male", "neutral"]}},
      {MEDIA, CREATOR})
def list_voices(ctx: Ctx, genre: str = "", gender: str = ""):
    from app.ai import voices
    vs = [v for v in voices.data()["voices"] if not gender or v["gender"] == gender]
    if genre:
        vs.sort(key=lambda v: -int(v.get("fit", {}).get(genre, 0)))
    return {"ok": True, "result": [{"id": v["id"], "label": voices.label(v), "hindi": v["hindi"]} for v in vs[:40]]}


@tool("list_sounds", "List the background/ambience sound ids available (built-in + user library).", {}, {MEDIA, CREATOR})
def list_sounds(ctx: Ctx):
    return {"ok": True, "result": sounds.catalog()}


@tool("generate_ambience", "Create a background ambience/soundscape audio file by layering sounds from "
      "list_sounds (wind, rain, drone, heartbeat, temple bells, pads…).",
      {"layers": {"type": "array", "items": {"type": "object", "properties": {"sound_id": S, "volume": N},
                                             "required": ["sound_id"]}},
       "seconds": N, "filename": S}, {MEDIA}, ["layers", "seconds"])
def generate_ambience(ctx: Ctx, layers: List[dict], seconds: float, filename: str = "ambience"):
    parts = [(sounds.resolve(l["sound_id"]), float(l.get("volume", 0.7))) for l in layers]
    parts = [(p, v) for p, v in parts if p]
    if not parts:
        return {"ok": False, "error": "No valid sound ids - call list_sounds"}
    wav = ctx.out(filename, ".wav")
    media.make_bed(parts, max(1.0, min(600.0, float(seconds))), wav)
    return {"ok": True, "files": [ctx.done(wav, "ambience")]}


@tool("images_to_video", "Make an MP4 from images with smooth zoom/pan (Ken Burns) and fades. With an audio "
      "file, the images are spread over the audio's length. Free (no AI video).",
      {"image_files": SL, "audio_file": S, "seconds_per_image": N, "filename": S,
       "background_file": {**S, "description": "optional ambience/music mixed under the audio"}},
      {MEDIA, CREATOR}, ["image_files"])
def images_to_video(ctx: Ctx, image_files: List[str], audio_file: str = "", seconds_per_image: float = 4.0,
                    filename: str = "video", background_file: str = ""):
    imgs = [ctx.path(f) for f in image_files]
    audio = ctx.path(audio_file) if audio_file else None
    work = ctx.dir / ".work" / ctx.task_id
    work.mkdir(parents=True, exist_ok=True)
    per = (media.duration(audio) + 0.5) / len(imgs) if audio else max(1.0, float(seconds_per_image or 4))
    parts = []
    from PIL import Image

    from app.media import frame
    tall = _mostly_tall(imgs)                   # tall pictures make a tall video; nothing is cut to a wide slice
    moves = media.KEN_BURNS_TALL if tall else media.KEN_BURNS
    with frame.use(frame.VERTICAL if tall else frame.HORIZONTAL):
        for i, im in enumerate(imgs):
            fitted = work / f"fit_{i}.png"
            gemini._fit_frame(Image.open(im), frame.aspect()).save(fitted)
            clip = work / f"clip_{i:03}.mp4"
            media.still_to_clip(fitted, per, clip, motion=moves[i % 4], amount=0.1)
            parts.append(clip)
    silent = work / "joined.mp4"
    media.concat_scenes(parts, silent)
    out = ctx.out(filename, ".mp4")
    total = per * len(imgs)
    if audio:
        cmd = ["-i", str(silent), "-i", str(audio)]
        fc = f"[1:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=duration={total:.3f}[a]"
        if background_file:
            cmd += ["-stream_loop", "-1", "-i", str(ctx.path(background_file))]
            fc = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=duration={total:.3f},asplit=2[v][sc];"
                  f"[2:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={total:.3f},volume=0.25[b];"
                  f"[b][sc]sidechaincompress=threshold=0.02:ratio=5[d];[v][d]amix=inputs=2:normalize=0[a]")
        media.run([*cmd, "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", *media.A_ENC,
                   "-t", f"{total:.3f}", "-movflags", "+faststart", str(out)])
    else:
        shutil.copyfile(silent, out)
    shutil.rmtree(work, ignore_errors=True)
    return {"ok": True, "files": [ctx.done(out, f"video from {len(imgs)} images")],
            "result": {"seconds": round(media.duration(out), 2)}}


@tool("animate_image_ai", "PAID AI video: animate one image into a short clip (Gemini Omni / Veo). Only "
      "available when the creator enabled paid AI video.", {"file": S, "motion_prompt": S, "seconds": N, "filename": S},
      {MEDIA}, ["file", "motion_prompt"])
def animate_image_ai(ctx: Ctx, file: str, motion_prompt: str, seconds: float = 6, filename: str = "clip"):
    if config.STILLS_MODE:
        return {"ok": False, "error": "Paid AI video is switched off (VIDEO_MODE=stills). Use images_to_video "
                                      "(free) or ask the creator to enable AI video."}
    out = ctx.out(filename, ".mp4")
    from PIL import Image
    start = ctx.path(file)
    with Image.open(start) as im:                 # a tall picture makes a tall clip; the default frame is wide
        aspect = "9:16" if im.height > im.width else "16:9"
    gemini.video(motion_prompt, start, int(seconds), out, aspect=aspect)
    return {"ok": True, "files": [ctx.done(out, motion_prompt[:100])], "result": {"frame": aspect}}


@tool("make_gif", "Make an animated GIF from images.", {"image_files": SL, "seconds_per_frame": N, "width": N,
      "filename": S}, {MEDIA, CREATOR}, ["image_files"])
def make_gif(ctx: Ctx, image_files: List[str], seconds_per_frame: float = 0.6, width: float = 640, filename: str = "animation"):
    out = ctx.out(filename, ".gif")
    docs.write_gif([ctx.path(f) for f in image_files], out, seconds_per_frame, int(width))
    return {"ok": True, "files": [ctx.done(out, "gif")]}


@tool("save_svg", "Save SVG vector graphics code as an .svg file (validated; no scripts).", {"svg": S, "filename": S},
      {MEDIA, CREATOR, BHIM}, ["svg"])
def save_svg(ctx: Ctx, svg: str, filename: str = "graphic"):
    out = ctx.out(filename, ".svg")
    docs.write_svg(svg, out)
    return {"ok": True, "files": [ctx.done(out, "svg")]}


# ================================================================ documents & data

DOC_FORMATS = ["pdf", "docx", "epub", "html", "md", "txt"]


@tool("create_document", "Create a document from Markdown (# headings, paragraphs, - lists, **bold**, *italic*, "
      "![caption](image-file), --- page break). Hindi works in every format.",
      {"format": {"type": "string", "enum": DOC_FORMATS}, "title": S, "markdown": S, "filename": S,
       "cover_image": S, "author": S}, {MEDIA, CREATOR, BHIM}, ["format", "title", "markdown"])
def create_document(ctx: Ctx, format: str, title: str, markdown: str, filename: str = "", cover_image: str = "",
                    author: str = ""):
    out = ctx.out(filename or title, "." + format)
    cover = ctx.path(cover_image) if cover_image else None
    if format == "pdf":
        docs.write_pdf(title, markdown, out, ctx.dir, cover, author)
    elif format == "docx":
        docs.write_docx(title, markdown, out, ctx.dir, cover, author)
    elif format == "epub":
        docs.write_epub(title, [{"title": title, "markdown": markdown}], out, ctx.dir, cover, author)
    elif format == "html":
        docs.write_html(title, markdown, out, ctx.dir)
    else:
        docs.write_text(f"# {title}\n\n{markdown}", out)
    return {"ok": True, "files": [ctx.done(out, title)], "result": inspect(out)}


@tool("create_ebook", "Assemble a complete e-book from chapters (+ optional cover and images) in one or more "
      "formats: pdf, epub, docx.",
      {"title": S, "author": S, "cover_image": S, "formats": {"type": "array", "items": {"type": "string", "enum": ["pdf", "epub", "docx"]}},
       "chapters": {"type": "array", "items": {"type": "object", "properties": {
           "title": S, "markdown": {**S, "description": "chapter text in Markdown, or leave empty and give file"},
           "file": {**S, "description": "optional .md file with the chapter text"}}, "required": ["title"]}},
       "filename": S}, {CREATOR, MEDIA}, ["title", "chapters"])
def create_ebook(ctx: Ctx, title: str, chapters: List[dict], formats: Optional[List[str]] = None, author: str = "",
                 cover_image: str = "", filename: str = ""):
    chs = []
    for c in chapters:
        md = c.get("markdown") or (ctx.path(c["file"]).read_text(encoding="utf-8") if c.get("file") else "")
        chs.append({"title": c["title"], "markdown": md})
    cover = ctx.path(cover_image) if cover_image else None
    full_md = "\n\n".join(f"# {c['title']}\n\n{c['markdown']}" for c in chs)
    files = []
    for fmt in formats or ["pdf", "epub"]:
        out = ctx.out(filename or title, "." + fmt)
        if fmt == "epub":
            docs.write_epub(title, chs, out, ctx.dir, cover, author)
        elif fmt == "docx":
            docs.write_docx(title, full_md, out, ctx.dir, cover, author)
        else:
            docs.write_pdf(title, full_md, out, ctx.dir, cover, author)
        files.append(ctx.done(out, f"e-book ({fmt})"))
    return {"ok": True, "files": files, "result": {"chapters": len(chs), "words": len(full_md.split())}}


@tool("create_spreadsheet", "Create an Excel (.xlsx, several sheets, formulas allowed: '=SUM(B2:B9)') or CSV file.",
      {"format": {"type": "string", "enum": ["xlsx", "csv"]}, "filename": S,
       "sheets": {"type": "array", "items": {"type": "object", "properties": {
           "name": S, "columns": SL, "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}}},
           "required": ["name", "rows"]}}}, {MEDIA, CREATOR, BHIM}, ["format", "sheets"])
def create_spreadsheet(ctx: Ctx, format: str, sheets: List[dict], filename: str = "data"):
    out = ctx.out(filename, "." + format)
    (docs.write_xlsx(sheets, out) if format == "xlsx" else docs.write_csv(sheets[0], out))
    return {"ok": True, "files": [ctx.done(out, "spreadsheet")], "result": inspect(out)}


@tool("convert_file", "Convert a file to another format: images (png/jpg/webp/gif/pdf), audio (mp3/wav/m4a/ogg), "
      "video (mp4/webm/gif/mp3 audio-only), markdown/text → pdf/docx/epub/html, csv ↔ xlsx.",
      {"file": S, "to": S}, {MEDIA, CREATOR, BHIM}, ["file", "to"])
def convert_file(ctx: Ctx, file: str, to: str):
    src = ctx.path(file)
    to = to.lower().lstrip(".")
    out = ctx.out(src.stem, "." + to)
    kind = store.kind_of(src.name)
    if kind == "image" and to in ("png", "jpg", "jpeg", "webp", "gif", "pdf", "bmp", "tiff"):
        from PIL import Image
        im = Image.open(src)
        (im.convert("RGB") if to in ("jpg", "jpeg", "pdf") else im).save(out)
    elif kind in ("audio", "video") or src.suffix.lower() == ".gif":
        media.run(["-i", str(src), *(["-vn"] if to in ("mp3", "wav", "m4a", "ogg", "aac") else []), str(out)])
    elif src.suffix.lower() in (".md", ".txt") and to in ("pdf", "docx", "epub", "html"):
        text = src.read_text(encoding="utf-8")
        return create_document(ctx, to, src.stem, text, src.stem)
    elif src.suffix.lower() == ".csv" and to == "xlsx":
        import csv as _csv
        rows = list(_csv.reader(src.open(encoding="utf-8-sig")))
        docs.write_xlsx([{"name": src.stem[:31], "columns": rows[0] if rows else [], "rows": rows[1:]}], out)
    elif src.suffix.lower() == ".xlsx" and to == "csv":
        import openpyxl
        ws = openpyxl.load_workbook(src, data_only=True).active
        rows = [[("" if v is None else v) for v in r] for r in ws.iter_rows(values_only=True)]
        docs.write_csv({"columns": rows[0] if rows else [], "rows": rows[1:]}, out)
    else:
        return {"ok": False, "error": f"Can't convert {src.suffix} to .{to} with built-in tools - request a tool "
                                      "from the Tools Manager"}
    return {"ok": True, "files": [ctx.done(out, f"converted from {src.name}")], "result": inspect(out)}


# ================================================================ research (Content Writing Agent)

@tool("search_library", "Search the studio's own library: pages, books, scriptures and research saved earlier. Free. Do "
      "this BEFORE web_research, and research the web only for what it does not answer. The library is filed in "
      "shelves (Scriptures & Sanskrit texts, Astrology & Jyotish, Himalayan places & travel, Folklore & legends, "
      "Ayurveda & Indian science, Film & AI video craft, YouTube & audience growth, News & local reports): the search "
      "picks the fitting shelves itself, or give `category` to look on one shelf only. A 'research note' is AI-written: "
      "check it against a saved page or book before stating it as fact.",
      {"query": S, "category": {**S, "description": "optional: one shelf name, to search only there"}},
      {CONTENT, BHIM}, ["query"])
def search_library(ctx: Ctx, query: str, category: str = ""):
    from app.studio import reservoir
    found = reservoir.find(query, 8, category=category.strip() or None)
    shelves = ", ".join(found["searched"]) or "the whole library"
    ctx.log(f"📚 Library ({shelves}): {len(found['hits'])} passage(s) found")
    return {"ok": True, "searched": found["searched"] or "everything", "result": found["hits"] or "Nothing saved on this yet."}


def _cited(brief: dict) -> list:
    """The sources a fact or conflict names, as id, title, address and date: what a writer needs to cite. The other
    notes and the sources nothing cites are in the saved research file, not resent with every step."""
    named = set(re.findall(r"\bS\d+\b", json.dumps([brief.get("facts"), brief.get("conflicts"), brief.get("summary_md")])))
    rows = [s for s in brief.get("sources", []) if not named or s.get("id") in named][:40]
    return [{k: s[k] for k in ("id", "title", "url", "date") if s.get(k)} for s in rows]


@tool("web_research", "Research a topic on the web (Google Search) and get a verified fact brief with sources, "
      "conflicts and claims that could not be verified. Research is limited per request: make the first search "
      "cover everything the creator asked.",
      {"topic": S, "focus": {**S, "description": "what to find out / questions to answer"}}, {CONTENT, BHIM}, ["topic"])
def web_research(ctx: Ctx, topic: str, focus: str = ""):
    from app.ai import llm
    enough = research_limit.stop(ctx.sid, ctx.task_id)
    if enough:
        ctx.log(f"📚 {enough['instruction'][:120]}")
        return enough
    research_limit.searched(ctx.sid, ctx.task_id)
    brief = llm.research(topic, 3, "", notes=focus)
    out = ctx.out(f"research-{topic[:30]}", ".json")
    out.write_text(json.dumps(brief, ensure_ascii=False, indent=1), encoding="utf-8")
    ctx.done(out, f"research: {topic[:80]}")
    research_limit.found(ctx.sid, ctx.task_id, brief, out.relative_to(ctx.dir).as_posix())
    seen = {k: brief[k] for k in ("summary_md", "facts", "conflicts", "unverified", "caveats", "sufficient")}
    return {"ok": True, "result": {**seen, "sources": _cited(brief)},
            "files": [out.relative_to(ctx.dir).as_posix()]}


@tool("fact_check", "Check specific claims against live web sources. Returns verdict per claim: verified, "
      "disputed, false, unverifiable, outdated, misleading - with evidence.",
      {"claims": SL}, {CONTENT, BHIM}, ["claims"])
def fact_check(ctx: Ctx, claims: List[str]):
    from google.genai import types
    enough = research_limit.stop(ctx.sid, ctx.task_id)
    if enough:
        return enough
    research_limit.searched(ctx.sid, ctx.task_id)
    prompt = ("Fact-check each claim using Google Search. For each, give: verdict (verified / disputed / false / "
              "unverifiable / outdated / misleading / exaggerated), a one-line explanation and the best source URL. "
              "Do not accept a claim just because it appears often online. Claims:\n"
              + "\n".join(f"{i + 1}. {c}" for i, c in enumerate(claims)))
    resp = gemini._retry(lambda: gemini.client().models.generate_content(
        model=config.GEMINI_TEXT_MODEL, contents=prompt,
        config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())])))
    return {"ok": True, "result": resp.text or ""}


# ================================================================ code & dynamic tools

@tool("run_python", "Run Python code in a secure sandbox (no internet, only this chat's files folder, 3 min). "
      "Files written to the current folder become outputs. Allowed libraries: openpyxl, docx (python-docx), "
      "fpdf (fpdf2), PIL, matplotlib, numpy, the standard library and any package added with install_package. "
      "Print results to stdout. Never hand-write standard formats/algorithms - install a library instead.",
      {"code": S, "purpose": S}, {BHIM, TOOLS_MGR}, ["code"])
def run_python(ctx: Ctx, code: str, purpose: str = ""):
    try:
        sandbox.check_code(code)
    except sandbox.UnsafeCode as e:
        return {"ok": False, "error": f"Code rejected by the safety check: {e}"}
    before = sandbox.snapshot(ctx.dir)
    r = sandbox.run(code, ctx.dir)
    files = [ctx.done(ctx.dir / f, purpose or "code output") for f in sandbox.new_files(before, ctx.dir)]
    return {"ok": r["ok"], "result": {"stdout": r["stdout"], "stderr": r["stderr"]}, "files": files,
            **({} if r["ok"] else {"error": r["stderr"][-1500:]})}


def _manifest_path(name: str) -> Path:
    return TOOLS_DIR / name / "manifest.json"


def load_dynamic() -> None:
    for mp in TOOLS_DIR.glob("*/manifest.json"):
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if m.get("status") != "ready":
            continue
        REGISTRY[m["name"]] = Tool(m["name"], m["description"], m.get("params", {}), set(m.get("agents") or ALL),
                                   None, m.get("required", []), dynamic=True)


RUNNER = '''
import json, sys, importlib.util
spec = importlib.util.spec_from_file_location("tool", {tool_path!r})
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
args = json.loads(sys.stdin.read() or "{{}}")
res = mod.run(args)
print("<<<RESULT>>>" + json.dumps(res if isinstance(res, dict) else {{"result": res}}, ensure_ascii=False, default=str))
'''


def run_dynamic(ctx: Ctx, name: str, args: dict, tool_dir: Optional[Path] = None) -> dict:
    tdir = tool_dir or TOOLS_DIR / name
    code = (tdir / "tool.py").read_text(encoding="utf-8")
    sandbox.check_code(code)
    before = sandbox.snapshot(ctx.dir)
    # the runner itself uses importlib (trusted); the tool code was checked above
    r = sandbox.run(RUNNER.format(tool_path=str(tdir / "tool.py")), ctx.dir, stdin=json.dumps(args),
                    readable=[tdir])
    out = {"ok": False, "error": (r["stderr"] or r["stdout"])[-1500:]}
    if r["ok"] and "<<<RESULT>>>" in r["stdout"]:
        res = json.loads(r["stdout"].split("<<<RESULT>>>", 1)[1])
        out = {"ok": bool(res.get("ok", True)), "result": res.get("result"), "error": res.get("error")}
    new = sandbox.new_files(before, ctx.dir)
    out["files"] = [ctx.done(ctx.dir / f, f"made by tool {name}") for f in new]
    return out


TOOL_CONTRACT = """A tool is a Python file defining `def run(args: dict) -> dict`.
- `args` matches the tool's JSON parameters. Input files are given as paths relative to the current folder.
- Write output files into the current folder (e.g. open("report.xlsx", "wb")) and return
  {"ok": True, "result": <short JSON summary>, "files": ["report.xlsx"]} - or {"ok": False, "error": "..."}.
- Allowed imports: """ + ", ".join(sorted(sandbox.ALLOWED_MODULES)) + """.
- No internet, no subprocess, no eval/exec. Runs in a sandbox limited to the current folder, 3 minutes."""


def create_tool(ctx: Ctx, name: str, description: str, params: dict, required: List[str], code: str,
                test_args: dict, agents: Optional[List[str]] = None) -> dict:
    """Validate → test in sandbox → register. Returns test results (so the Tools Manager can fix and retry)."""
    name = re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_")[:40]
    if not name or (name in REGISTRY and not REGISTRY[name].dynamic):
        return {"ok": False, "error": f"Invalid name or clashes with a built-in tool: {name}"}
    try:
        sandbox.check_code(code)
        if not re.search(r"^def run\(", code, re.M):
            raise sandbox.UnsafeCode("the code must define `def run(args)` at top level")
    except sandbox.UnsafeCode as e:
        return {"ok": False, "error": f"Safety check failed: {e}"}
    tdir = TOOLS_DIR / name
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "tool.py").write_text(code, encoding="utf-8")
    test_dir = tdir / "test"
    shutil.rmtree(test_dir, ignore_errors=True)
    test_dir.mkdir()
    # test inside a scratch session-like folder so outputs don't pollute the chat
    tctx = Ctx(ctx.sid, ctx.task_id, "tools_manager")
    test_files_dir = test_dir

    class _T(Ctx):
        @property
        def dir(self):
            return test_files_dir

        def done(self, path, desc=""):
            return path.relative_to(test_files_dir).as_posix()
    tc = _T(tctx.sid, tctx.task_id, tctx.agent)
    for f in (test_args or {}).values():  # copy referenced input files into the test folder
        if isinstance(f, str) and (ctx.dir / f).is_file():
            shutil.copy(ctx.dir / f, test_files_dir / Path(f).name)
    res = run_dynamic(tc, name, test_args or {}, tool_dir=tdir)
    checks = [inspect(test_files_dir / f) for f in res.get("files", [])]
    passed = res["ok"] and all(c.get("valid", True) for c in checks)
    manifest = {"name": name, "description": description, "params": params, "required": required or [],
                "agents": sorted(agents or ALL), "version": _next_version(name), "created": time.time(),
                "status": "ready" if passed else "failed",
                "test": {"args": test_args, "passed": passed, "result": res.get("result"), "error": res.get("error"),
                         "outputs": checks}}
    _manifest_path(name).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    if passed:
        REGISTRY[name] = Tool(name, description, params, set(manifest["agents"]), None, manifest["required"], True)
    return {"ok": passed, "tool": name, "version": manifest["version"], "test": manifest["test"],
            **({} if passed else {"error": "Test failed - fix the code and call create_tool again: "
                                           + str(res.get("error"))[:1200]})}


def _next_version(name: str) -> int:
    try:
        return json.loads(_manifest_path(name).read_text())["version"] + 1
    except Exception:  # noqa: BLE001
        return 1


def tool_list(agent: Optional[str] = None) -> List[dict]:
    out = []
    for t in REGISTRY.values():
        if agent and agent not in t.agents:
            continue
        item = {"name": t.name, "description": t.description, "dynamic": t.dynamic, "agents": sorted(t.agents)}
        if t.dynamic:
            try:
                m = json.loads(_manifest_path(t.name).read_text())
                item.update(version=m["version"], tested=m["test"]["passed"], created=m["created"])
            except Exception:  # noqa: BLE001
                pass
        out.append(item)
    return out


def execute(ctx: Ctx, name: str, args: dict) -> dict:
    t = REGISTRY.get(name)
    if not t:
        return {"ok": False, "error": f"Unknown tool {name}"}
    if ctx.agent not in t.agents:
        return {"ok": False, "error": f"{ctx.agent} is not allowed to use {name}"}
    if ctx.cancelled():
        raise Cancelled()
    ctx.tools_used.append(name)
    if t.dynamic:
        _touch(name, ctx.agent)
    try:
        return run_dynamic(ctx, name, args) if t.dynamic else t.fn(ctx, **args)
    except Cancelled:
        raise
    except Exception as e:  # noqa: BLE001 - report to the agent so it can recover
        from app.core.errors import QuotaExhausted
        if isinstance(e, QuotaExhausted):
            raise
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:800]}"}


from app.bhim import packages  # noqa: E402
from app.bhim import bridge  # noqa: E402,F401  - registers the Video Studio tools
packages.allow_installed()
load_dynamic()
