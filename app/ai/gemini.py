"""Gemini: Hindi TTS, scene images, Veo image-to-video clips."""
import base64
import io
import random
import re
import socket
import threading
import urllib.request
import time
import wave
from pathlib import Path
from typing import List, Optional

from google import genai
from google.genai import types
from PIL import Image

from app.core.errors import GenerationBlocked, QuotaExhausted  # noqa: F401 (GenerationBlocked re-exported)

from app.core import cancel, costs
from app.core.config import (GEMINI_API_KEY, GEMINI_IMAGE_MODEL, GEMINI_MAX_PARALLEL, GEMINI_TTS_MODEL, HEIGHT, VEO_MODEL,
                             VEO_PRICE_PER_SECOND, VEO_RESOLUTION, WIDTH)

NO_TEXT = "Absolutely no text, letters, words, captions, subtitles, signs, watermarks or logos anywhere in the image."
VIDEO_NEGATIVE = ("text, letters, captions, subtitles, watermark, logo, talking, lip sync, mouth moving, "
                  "distorted faces, extra limbs, flicker, morphing")


_client: Optional[genai.Client] = None


class KeyLeakBlocked(RuntimeError):
    pass


def _guard(request) -> None:
    """Runs before EVERY request the Gemini SDK sends. The key may only travel to Google over HTTPS."""
    from app.core.config import ALLOWED_KEY_HOSTS
    carries_key = bool(request.headers.get("x-goog-api-key")) or "key=" in str(request.url.query)
    host = (request.url.host or "").lower()
    if carries_key and (request.url.scheme != "https" or host not in ALLOWED_KEY_HOSTS):
        raise KeyLeakBlocked(f"Blocked: tried to send the API key to {request.url.scheme}://{host}")


def _http_client():
    import httpx2 as httpx  # the HTTP library google-genai uses here (drop-in fork of httpx)
    options = {}
    if not urllib.request.getproxies():          # a custom transport would bypass a configured proxy
        options["transport"] = httpx.HTTPTransport(socket_options=_keepalive())
    return httpx.Client(timeout=httpx.Timeout(900.0, connect=30.0), follow_redirects=False,
                        event_hooks={"request": [_guard]}, **options)


def _keepalive() -> list:
    """Probe a quiet connection, so one that died while the computer slept fails within about two minutes (and is
    retried) instead of waiting out the 15-minute read timeout."""
    out = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    for names, value in ((("TCP_KEEPIDLE", "TCP_KEEPALIVE"), 60), (("TCP_KEEPINTVL",), 15), (("TCP_KEEPCNT",), 4)):
        opt = next((getattr(socket, n) for n in names if hasattr(socket, n)), None)
        if opt is not None:
            out.append((socket.IPPROTO_TCP, opt, value))
    return out


def client() -> genai.Client:
    global _client
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing in .env")
    if _client is None:
        # v1beta: TTS (speech_config), Veo and the -latest aliases are only served on v1beta
        from app.core.config import GEMINI_ENDPOINT
        c = genai.Client(api_key=GEMINI_API_KEY, vertexai=False, http_options=types.HttpOptions(
            api_version="v1beta", base_url=GEMINI_ENDPOINT, httpx_client=_http_client()))
        costs.wrap_client(c)  # every call's tokens → the spend ledger
        _client = c
    return _client


_slots = threading.BoundedSemaphore(GEMINI_MAX_PARALLEL)  # across ALL projects and BHIM


RETRY_STATUS = {408, 429, 500, 502, 503, 504}


def _transient(e: BaseException, idempotent: bool = True) -> bool:
    """Worth trying again: the connection dropped or timed out (no answer came back, e.g. "Broken pipe" after a
    long idle), or Google answered "busy / try later". Decided by the error's type first; the message check only
    covers errors that carry no type or status. Bad requests, safety blocks and auth errors are never retried.
    idempotent=False (a call that creates something billed, like a picture batch): only retried when the request
    surely never arrived (couldn't connect) or Google answered - a drop mid-request might have created it already."""
    import httpx2 as httpx
    from google.genai import errors
    if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)):
        return True
    if isinstance(e, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError,
                      ConnectionError, TimeoutError)):
        return idempotent
    if isinstance(e, errors.APIError):
        return getattr(e, "code", None) in RETRY_STATUS
    msg = str(e)
    if not idempotent:
        return any(k in msg for k in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE"))
    return any(k in msg for k in ("429", "RESOURCE_EXHAUSTED", "500", "502", "503", "504",
                                  "UNAVAILABLE", "DEADLINE", "timed out", "Timeout"))


def _retry(fn, attempts: int = 4, base_delay: float = 8.0, stoppable: bool = True, idempotent: bool = True):
    """Retry transient errors (dropped connections, timeouts, rate limits, 5xx) with backoff and jitter. Safety blocks are not retried.
    At most GEMINI_MAX_PARALLEL calls run at once in the whole app, so several projects working together don't
    trip Google's rate limits (which would pause them all)."""
    for i in range(attempts):
        if stoppable:
            cancel.check()   # Stop pressed → no new paid call
        try:
            with _slots:
                if stoppable:
                    cancel.check()   # (may have waited for a free slot)
                return fn()
        except GenerationBlocked:
            raise
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if not _transient(e, idempotent):
                raise
            if i == attempts - 1:
                if any(k in msg for k in ("429", "RESOURCE_EXHAUSTED", "quota")):
                    raise QuotaExhausted("Gemini", msg)
                raise
            (cancel.sleep if stoppable else time.sleep)(base_delay * (2 ** i) * random.uniform(0.8, 1.2))


def _track(source: str, e: BaseException, model: str, prompt: str) -> None:
    """A failed picture or voice call is recorded (with its prompt) for the Tracking page. Never raises."""
    from app.studio import tracking
    tracking.failure(source, e, model=model, prompt=prompt)


# ---------------------------------------------------------------- TTS

def tts(text_hi: str, voice: str, out_path: Path) -> None:
    def call():
        return client().models.generate_content(
            model=GEMINI_TTS_MODEL,
            # ONLY the narration: this TTS model speaks whatever it is given (it has no separate
            # instruction channel), so any style text here could end up read aloud in the voice-over
            contents=text_hi,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                    )
                ),
            ),
        )

    try:
        resp = _retry(call)
    except QuotaExhausted:
        raise
    except Exception as e:
        _track("voice", e, GEMINI_TTS_MODEL, text_hi)
        raise
    part = _first_inline_part(resp)
    if part is None:
        e = GenerationBlocked(f"TTS returned no audio: {_finish_reason(resp)}")
        _track("voice", e, GEMINI_TTS_MODEL, text_hi)
        raise e
    data, mime = part.inline_data.data, part.inline_data.mime_type or ""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if "wav" in mime:
        out_path.write_bytes(data)
        return
    # Raw 16-bit little-endian PCM, e.g. "audio/L16;codec=pcm;rate=24000"
    m = re.search(r"rate=(\d+)", mime)
    rate = int(m.group(1)) if m else 24000
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(data)


# ---------------------------------------------------------------- images

REF_MAX_SIDE = 1024     # px: the model works from inputs at about this size; larger only adds bytes
REF_QUALITY = 88


def ref_jpeg(path) -> bytes:
    """A reference image as sent to the model: at most REF_MAX_SIDE px, JPEG - ~0.2-0.4 MB instead of a ~3 MB PNG.
    Same look to the model, and a picture with several characters stays far below the request size limit (a
    too-large request is refused as INVALID_ARGUMENT or cut off mid-upload as "Broken pipe"). Used by both
    Draw now and Economy, so both modes send identical references."""
    img = Image.open(path).convert("RGB")
    img.thumbnail((REF_MAX_SIDE, REF_MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=REF_QUALITY)
    return buf.getvalue()


def _ref(path) -> types.Part:
    return types.Part.from_bytes(data=ref_jpeg(path), mime_type="image/jpeg")


def _fit_16x9(img: Image.Image) -> Image.Image:
    img = img.convert("RGB")
    target = WIDTH / HEIGHT
    w, h = img.size
    if abs(w / h - target) > 0.01:
        if w / h > target:
            nw = int(h * target)
            img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
        else:
            nh = int(w / target)
            img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    return img.resize((WIDTH, HEIGHT), Image.LANCZOS)


def image(prompt: str, out_path: Path, refs: Optional[List[Path]] = None, aspect: str = "16:9",
          edit: Optional[Path] = None, fresh: bool = False, size: str = "") -> None:
    """Draw an image. With `edit`, the given image is changed as the prompt says (text allowed).
    The same request as before is reused from the picture memory for free; fresh=True asks for a new take."""
    from app.ai import picture_memory
    mem = None if edit else picture_memory.key(GEMINI_IMAGE_MODEL, prompt, aspect, refs, size)
    if mem and not fresh and picture_memory.recall(mem, out_path):
        picture_memory.count_saving(picture_memory.one_picture_price())
        return
    try:
        _draw_image(prompt, out_path, refs, aspect, edit, size)
    except QuotaExhausted:
        raise
    except Exception as e:
        _track("image", e, GEMINI_IMAGE_MODEL, prompt)
        raise
    if mem:
        picture_memory.remember(mem, out_path)


REF_INTRO = ("REFERENCE IMAGES are attached after this text. A CHARACTER SHEET shows ONE person from several angles "
             "side by side: keep that person's face, build, hair, wardrobe and colours exactly, and draw them only ONCE. "
             "An EXPRESSION SHEET shows the same person's face with different emotions: use it only to keep the face "
             "identical and to pick the expression the scene needs. The STYLE reference sets only the art style, "
             "rendering, colour grading and lighting quality: never copy its composition, people, objects, props or "
             "light sources. Draw exactly the scene described below.\n\n")


def ref_caption(lab: str) -> str:
    """The words placed before each reference picture (one wording for the live and the batch request)."""
    kind, _, name = lab.partition(":")
    if kind == "character":
        return f"CHARACTER SHEET - {name} (one person, several angles)"
    if kind == "expressions":
        return f"EXPRESSION SHEET - {name} (the same person's face, different emotions)"
    return "STYLE reference (art style and colour grading only)" if lab == "style" else "Reference"


def _draw_image(prompt: str, out_path: Path, refs: Optional[List[Path]], aspect: str, edit: Optional[Path],
                size: str = "") -> None:
    if edit:
        contents: list = [prompt, Image.open(edit)]   # the picture being changed: kept at full size
        ref_imgs = []
    else:
        contents = [f"{prompt}\n\n{NO_TEXT}"]
        # a ref is a path, or (label, path): "character:Reema" (a design sheet) or "style" (the approved look)
        labelled = [(r if isinstance(r, tuple) else ("reference", r)) for r in (refs or [])]
        ref_imgs = [(lab, _ref(p)) for lab, p in labelled if p and Path(p).exists()]
    if ref_imgs:
        contents[0] = REF_INTRO + contents[0]
        for lab, im in ref_imgs:
            contents += [ref_caption(lab), im]

    def call():
        try:
            cfg = types.GenerateContentConfig(
                response_modalities=["TEXT", "IMAGE"],
                image_config=types.ImageConfig(aspect_ratio=aspect, **({"image_size": size} if size else {})),
            )
            return client().models.generate_content(model=GEMINI_IMAGE_MODEL, contents=contents, config=cfg)
        except Exception as e:  # older image models reject image_config / a size → retry without it
            if not any(w in str(e).lower() for w in ("aspect", "image_config", "image_size")):
                raise
            cfg = types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"])
            return client().models.generate_content(model=GEMINI_IMAGE_MODEL, contents=contents, config=cfg)

    resp = _retry(call)
    part = _first_inline_part(resp)
    if part is None:
        raise GenerationBlocked(f"No image returned: {_finish_reason(resp)}")
    img = Image.open(io.BytesIO(part.inline_data.data))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if aspect == "16:9":
        img = _fit_16x9(img)
    img.convert("RGB").save(out_path, "PNG")


# ---------------------------------------------------------------- video

def _img(path: Path) -> types.Image:
    return types.Image(image_bytes=Path(path).read_bytes(), mime_type="image/png")


def video(prompt: str, start_image: Path, duration: int, out_path: Path,
          last_frame: Optional[Path] = None, timeout_s: int = 900) -> None:
    """Animate a still image. VEO_MODEL decides the engine: gemini-omni-* uses the Interactions API,
    anything else (veo-*) uses generate_videos."""
    if VEO_MODEL.startswith("gemini-omni"):
        out = _omni_video(prompt, start_image, duration, out_path, last_frame, timeout_s)
        costs.record(VEO_MODEL, seconds=duration, usd=duration * VEO_PRICE_PER_SECOND, note="AI video clip")
        return out
    cfg = dict(
        aspect_ratio="16:9",
        duration_seconds=duration,
        resolution=VEO_RESOLUTION,
        negative_prompt=VIDEO_NEGATIVE,
        number_of_videos=1,
    )
    if last_frame:
        cfg["last_frame"] = _img(last_frame)
    full_prompt = f"{prompt}. Smooth animation, consistent characters, no talking, {NO_TEXT}"

    def start():
        return client().models.generate_videos(
            model=VEO_MODEL,
            prompt=full_prompt,
            image=_img(start_image),
            config=types.GenerateVideosConfig(**cfg),
        )

    op = _retry(start)
    deadline = time.time() + timeout_s
    while not op.done:
        if time.time() > deadline:
            raise TimeoutError("Veo did not finish within 15 minutes")
        time.sleep(10)
        op = _retry(lambda: client().operations.get(op), stoppable=False)

    if getattr(op, "error", None):
        msg = str(op.error)
        if any(k in msg.lower() for k in ("safety", "blocked", "policy", "filtered", "responsible")):
            raise GenerationBlocked(msg)
        raise RuntimeError(f"Veo error: {msg}")
    res = op.response or op.result
    vids = getattr(res, "generated_videos", None) or []
    if not vids:
        reasons = getattr(res, "rai_media_filtered_reasons", None)
        raise GenerationBlocked(f"Veo returned no video (filtered: {reasons})")
    v = vids[0].video
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if v.video_bytes:
        out_path.write_bytes(v.video_bytes)
    else:
        data = _retry(lambda: client().files.download(file=v), stoppable=False)
        if data:
            out_path.write_bytes(data)
        else:
            v.save(str(out_path))
    costs.record(VEO_MODEL, seconds=duration, usd=duration * VEO_PRICE_PER_SECOND, note="AI video clip")


def _omni_video(prompt: str, start_image: Path, duration: int, out_path: Path,
                last_frame: Optional[Path], timeout_s: int) -> None:
    """Gemini Omni Flash image-to-video (Interactions API). Its own audio track is dropped at assembly."""
    def img(p: Path) -> dict:
        return {"type": "image", "data": base64.b64encode(Path(p).read_bytes()).decode(), "mime_type": "image/png"}
    # Omni has no negative_prompt parameter, so the things to avoid go into the prompt itself
    text = (f"Animate this exact image as a {duration}-second shot: {prompt}. Keep the first frame, characters, "
            f"art style and lighting identical; smooth natural motion, no cuts. Characters do not talk. "
            f"{NO_TEXT} Avoid: {VIDEO_NEGATIVE}.")
    inputs = [img(start_image)] + ([img(last_frame)] if last_frame and duration <= 10 else []) + [{"type": "text", "text": text}]

    def call():
        try:
            return client().interactions.create(
                model=VEO_MODEL, input=inputs, background=False, store=False, stream=False, timeout=timeout_s,
                response_format={"type": "video", "aspect_ratio": "16:9", "resolution": VEO_RESOLUTION,
                                 "duration": f"{int(duration)}s"})
        except Exception as e:  # noqa: BLE001
            if any(k in str(e).lower() for k in ("safety", "blocked", "policy", "prohibited", "responsible")):
                raise GenerationBlocked(str(e)[:500])
            raise

    inter = _retry(call)
    out = getattr(inter, "output_video", None)
    if out is None:
        raise GenerationBlocked(f"Omni returned no video (status: {getattr(inter, 'status', 'unknown')})")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if getattr(out, "data", None):
        data = out.data
        out_path.write_bytes(base64.b64decode(data) if isinstance(data, str) else data)
    elif getattr(out, "uri", None):
        client().files.download(file=out.uri, destination=str(out_path))
    else:
        raise RuntimeError("Omni returned a video with neither data nor a download link")


def read_text_in_image(path: Path) -> str:
    """Ask the text model what words appear in an image (used to check thumbnail spelling)."""
    from app.core.config import GEMINI_TEXT_MODEL
    resp = _retry(lambda: client().models.generate_content(
        model=GEMINI_TEXT_MODEL,
        contents=[Image.open(path), "Transcribe exactly the text written in this image, in its original script. "
                                    "Reply with only that text, nothing else. If there is no text, reply NONE."]))
    return (resp.text or "").strip()


# ---------------------------------------------------------------- helpers

def _first_inline_part(resp):
    for cand in getattr(resp, "candidates", None) or []:
        content = getattr(cand, "content", None)
        for part in (getattr(content, "parts", None) or []):
            if getattr(part, "inline_data", None) and part.inline_data.data:
                return part
    return None


def _finish_reason(resp) -> str:
    try:
        fb = getattr(resp, "prompt_feedback", None)
        if fb and fb.block_reason:
            return f"blocked: {fb.block_reason}"
        return str(resp.candidates[0].finish_reason)
    except Exception:  # noqa: BLE001
        return "unknown reason"


def list_models() -> List[str]:
    return sorted(m.name.replace("models/", "") for m in client().models.list())
