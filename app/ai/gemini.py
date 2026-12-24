"""Gemini: Hindi TTS, scene images, Veo image-to-video clips."""
import base64
import functools
import hashlib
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

from app.core.errors import GenerationBlocked, QuotaExhausted, VideoOutcomeUnknown  # noqa: F401 (re-exported)

from app.core import cancel, config, costs, provider_health
from app.core.config import (GEMINI_API_KEY, GEMINI_IMAGE_MODEL, GEMINI_MAX_PARALLEL, GEMINI_TTS_MODEL, VEO_MODEL,
                             VEO_PRICE_PER_SECOND, VEO_RESOLUTION)
from app.media import frame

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


_wire = threading.local()        # sent = this thread's request reached the network layer


def _mark_sent(request) -> None:
    _wire.sent = True


def _counting_http():
    """The HTTP client, noting when a request really goes out."""
    http = _http_client()
    hooks = http.event_hooks
    hooks["request"] = [*hooks.get("request", []), _mark_sent]     # after the key guard: blocked = not sent
    http.event_hooks = hooks
    return http


_client_lock = threading.Lock()     # one client (and one connection pool) even when many threads ask at once


def client() -> genai.Client:
    global _client
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing in .env")
    if _client is not None:
        return _client
    with _client_lock:
        if _client is not None:
            return _client
        # v1beta: TTS (speech_config), Veo and the -latest aliases are only served on v1beta
        from app.core.config import GEMINI_ENDPOINT
        c = genai.Client(api_key=GEMINI_API_KEY, vertexai=False, http_options=types.HttpOptions(
            api_version="v1beta", base_url=GEMINI_ENDPOINT, httpx_client=_counting_http(),
            retry_options=types.HttpRetryOptions(attempts=1)))     # one hold, one request: only _retry repeats
        costs.wrap_client(c, refused=not_charged,       # every call is held in the spend ledger before it is sent
                          starting=lambda: setattr(_wire, "sent", False))
        _client = c
    return _client


_video_client: Optional[genai.Client] = None
def video_client() -> genai.Client:
    """A client that sends each request exactly once, used only to CREATE paid videos. The library otherwise repeats
    an interactions call up to four more times on dropped connections, timeouts, 429 and 5xx - each possibly billed."""
    global _video_client
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing in .env")
    if _video_client is not None:
        return _video_client
    with _client_lock:
        if _video_client is None:
            from app.core.config import GEMINI_ENDPOINT
            http = _counting_http()
            _video_client = genai.Client(api_key=GEMINI_API_KEY, vertexai=False, http_options=types.HttpOptions(
                api_version="v1beta", base_url=GEMINI_ENDPOINT, httpx_client=http,
                retry_options=types.HttpRetryOptions(attempts=1)))
    return _video_client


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
    if isinstance(e, VideoOutcomeUnknown):     # never repeated, and never resumed by itself
        return False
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
                provider_health.failure("Gemini")
                if any(k in msg for k in ("429", "RESOURCE_EXHAUSTED", "quota")):
                    raise QuotaExhausted("Gemini", msg)
                raise
            (cancel.sleep if stoppable else time.sleep)(_backoff(e, i, base_delay))


BUSY_STATUS = {429, 503}         # "slow down / overloaded": the full wait. A dropped connection or a 500/502/504: a short one
QUICK_DELAY = 2.0                # seconds before the first retry of a brief failure
MAX_SERVER_WAIT = 120.0          # longest wait Google may ask for that is honoured as asked


def _server_wait(e: BaseException) -> Optional[float]:
    """How long Google asked us to wait: the Retry-After header, or the RetryInfo detail ("30s") of the error."""
    resp = getattr(e, "response", None)
    try:
        raw = (getattr(resp, "headers", None) or {}).get("retry-after")
        if raw:
            return float(raw)
    except (TypeError, ValueError, AttributeError):
        pass
    details = getattr(e, "details", None)
    for d in (((details or {}).get("error") or {}).get("details") or []) if isinstance(details, dict) else []:
        m = re.fullmatch(r"\s*([0-9.]+)s\s*", str(d.get("retryDelay", ""))) if isinstance(d, dict) else None
        if m:
            return float(m.group(1))
    return None


def _backoff(e: BaseException, attempt: int, base_delay: float) -> float:
    """Seconds before retry number attempt+1. What Google asked for wins (capped); "busy" waits base_delay, doubling;
    a brief failure (a dropped connection, a 500/502/504) is tried again sooner."""
    asked = _server_wait(e)
    if asked is not None:
        return min(MAX_SERVER_WAIT, max(1.0, asked)) * random.uniform(1.0, 1.1)
    code = getattr(e, "code", None)
    busy = code in BUSY_STATUS if code is not None else any(
        k in str(e) for k in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "quota"))
    first = base_delay if busy else min(base_delay, QUICK_DELAY)
    return first * (2 ** attempt) * random.uniform(0.8, 1.2)


def _track(source: str, e: BaseException, model: str, prompt: str) -> None:
    """A failed picture or voice call is recorded (with its prompt) for the Tracking page. Never raises."""
    from app.studio import tracking
    tracking.failure(source, e, model=model, prompt=prompt)


# ---------------------------------------------------------------- TTS

def tts(text_hi: str, voice: str, out_path: Path) -> None:
    from app.studio import assets
    with assets.making("voice", out_path, text_hi, GEMINI_TTS_MODEL, {"voice": voice}) as take:
        _speak(text_hi, voice, take)


def _speak(text_hi: str, voice: str, out_path: Path) -> None:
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
    Draw now and Economy, so both modes send identical references. The same style picture and character sheets go
    with every shot of a video, so each is converted once and kept until the file changes."""
    st = Path(path).stat()
    return _ref_jpeg(str(path), st.st_mtime_ns, st.st_size, st.st_ino)


@functools.lru_cache(maxsize=64)
def _ref_jpeg(path: str, _mtime_ns: int, _size: int, _inode: int) -> bytes:
    with Image.open(path) as src:
        img = src.convert("RGB")
    img.thumbnail((REF_MAX_SIDE, REF_MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=REF_QUALITY)
    return buf.getvalue()


def _ref(path) -> types.Part:
    return types.Part.from_bytes(data=ref_jpeg(path), mime_type="image/jpeg")


def _fit_frame(img: Image.Image, aspect: str = "16:9") -> Image.Image:
    img = img.convert("RGB")
    width, height = frame.size(aspect)
    target = width / height
    w, h = img.size
    if abs(w / h - target) > 0.01:
        if w / h > target:
            nw = int(h * target)
            img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
        else:
            nh = int(w / target)
            img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    return img.resize((width, height), Image.LANCZOS)


def image(prompt: str, out_path: Path, refs: Optional[List[Path]] = None, aspect: str = "16:9",
          edit: Optional[Path] = None, fresh: bool = False, size: str = "") -> None:
    """Draw an image. With `edit`, the given image is changed as the prompt says (text allowed).
    The same request as before is reused from the picture memory for free; fresh=True asks for a new take."""
    from app.ai import picture_memory
    from app.studio import assets
    mem = None if edit else picture_memory.key(GEMINI_IMAGE_MODEL, prompt, aspect, refs, size)
    if mem and not fresh and picture_memory.recall(mem, out_path):
        picture_memory.count_saving(picture_memory.one_picture_price())
        assets.reused("picture", out_path, "picture memory", prompt, GEMINI_IMAGE_MODEL)
        return
    try:
        with assets.making("picture", out_path, prompt, GEMINI_IMAGE_MODEL,
                           {"aspect": aspect, "size": size, "new_take": fresh, "edit": bool(edit)},
                           inputs=list(refs or []) + ([("edited picture", edit)] if edit else [])) as take:
            _draw_image(prompt, take, refs, aspect, edit, size)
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
    if aspect == "16:9" or (aspect == "9:16" and not edit):   # an edited portrait is checked by its caller
        img = _fit_frame(img, aspect)
    img.convert("RGB").save(out_path, "PNG")


# ---------------------------------------------------------------- video

def _img(path: Path) -> types.Image:
    return types.Image(image_bytes=Path(path).read_bytes(), mime_type="image/png")


# ---------------------------------------------------------------- paid video: one request, one possible charge
# The rule: never send a second video request while the outcome of the first is unknown. Only two answers prove the
# first was not accepted: it never left this computer, or the provider refused it (a 4xx other than 408/409).
# Google documents no billing rule for 503, 500 or a lost answer, so all of those are "unknown".

REFUSED_STATUS = {400, 401, 402, 403, 404, 413, 422}
VIDEO_429_ATTEMPTS = 3
SAFETY_WORDS = ("safety", "blocked", "policy", "prohibited", "responsible", "filtered")


def _status(e: BaseException) -> Optional[int]:
    code = getattr(e, "status_code", None) or getattr(e, "code", None)
    return code if isinstance(code, int) else None


def _never_connected(e: BaseException) -> bool:
    import httpx2 as httpx
    cause, seen = e, 0                                          # the library wraps transport errors in its own types
    while cause is not None and not isinstance(cause, httpx.TransportError) and seen < 5:
        cause, seen = cause.__cause__ or cause.__context__, seen + 1
    return isinstance(cause, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))


def not_charged(e: BaseException) -> bool:
    """True only when a failed call surely cost nothing: it never left this computer, or Google refused it. A rate
    limit (429) is NOT here - no billing rule for it is documented - and neither is anything else."""
    if _never_connected(e) or isinstance(e, KeyLeakBlocked) or _status(e) in REFUSED_STATUS:
        return True
    # raised while the request was still being built
    return isinstance(e, (ValueError, TypeError)) and not getattr(_wire, "sent", True)


def _rejection(e: BaseException) -> str:
    """'retry' = not accepted and safe to send again, 'final' = refused, 'unknown' = could have been made."""
    if _never_connected(e):
        return "retry"                                          # it never reached the provider
    if isinstance(e, KeyLeakBlocked):
        return "final"                                          # stopped before it was sent
    if _status(e) == 429:
        return "retry"                                          # refused for rate or spend limits
    return "final" if _status(e) in REFUSED_STATUS else "unknown"


def _unknown(req: dict, why: str, operation_id: str = "") -> VideoOutcomeUnknown:
    costs.settle(req, "unknown", True, operation_id=operation_id, detail=why)
    return VideoOutcomeUnknown(_warning(req["request_id"]))


def _warning(request_id: str) -> str:
    return ("This AI video request MAY HAVE BEEN CHARGED and was not sent again. Check your Google billing, then unlock "
            f"it in the project's suggestions before trying again (request {request_id}).")


def _submit(send, *, request_type: str, seconds: int, shot_id: Optional[str], fingerprint: str) -> tuple:
    """Send one creation request. Returns (ledger request, provider answer). Every attempt is in the ledger first."""
    for attempt in range(1, VIDEO_429_ATTEMPTS + 1):
        cancel.check()
        with _slots:
            cancel.check()
            req = costs.open_request(VEO_MODEL, seconds * VEO_PRICE_PER_SECOND, request_type=request_type,
                                     attempt=attempt, shot=shot_id, fingerprint=fingerprint, seconds=seconds)
            if req is None:
                held = costs.blocking(costs.project.get() or "other", shot_id, fingerprint) or {}
                if held.get("request_id") in costs._sending:       # still on its way: nothing is wrong or lost
                    raise RuntimeError("Another clip from this same picture is still being made, so this one was not "
                                       "sent and nothing was charged for it. Try again when that one finishes.")
                raise VideoOutcomeUnknown(_warning(held.get("request_id", "?")))
            _wire.sent = False
            try:
                return req, send()
            except Exception as e:  # noqa: BLE001
                # "nothing was sent" needs both: no request reached the network, and the error is the kind raised
                # while a request is being built. Anything else keeps the careful classification.
                local = not _wire.sent and isinstance(e, (ValueError, TypeError))
                kind = "final" if local else _rejection(e)
                if kind == "unknown":
                    raise _unknown(req, f"{type(e).__name__}: {e}") from e
                # a 429 is sent again, but its price stays counted: nothing documents that it is free
                costs.settle(req, "confirmed_failure", _status(e) == 429, detail=f"{type(e).__name__}: {e}")
                error = e
        if local:
            raise RuntimeError("The AI video request could not be made, so nothing was sent or charged: "
                               f"{str(error)[:300]}") from error
        if kind == "retry" and attempt < VIDEO_429_ATTEMPTS:
            cancel.sleep(8.0 * (2 ** (attempt - 1)) * random.uniform(0.8, 1.2))
            continue
        if _status(error) == 429:
            provider_health.failure("Gemini")
            raise QuotaExhausted("Gemini", str(error)) from error
        if _status(error) is not None and any(k in str(error).lower() for k in SAFETY_WORDS):
            raise GenerationBlocked(str(error)[:500]) from error       # refused before anything was made
        raise error
    raise AssertionError("unreachable")


def _deliver(req: dict, operation_id: str, save, out_path: Path) -> None:
    """The video was made (so it is charged): save it, and remember if it never reached this computer."""
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        save()
    except Exception as e:  # noqa: BLE001
        costs.settle(req, "success", True, operation_id=operation_id, delivered=False, detail=str(e))
        raise VideoOutcomeUnknown("The AI video was made and charged, but could not be saved here. It was not requested "
                                  f"again - unlock it in the project's suggestions to retry (request "
                                  f"{req['request_id']}).") from e
    costs.settle(req, "success", True, operation_id=operation_id)


def video(prompt: str, start_image: Path, duration: int, out_path: Path,
          last_frame: Optional[Path] = None, timeout_s: int = 900, shot_id: Optional[str] = None,
          aspect: str = "16:9", talking: bool = False) -> None:
    """Animate a still image. `talking`: the prompt is a whole request for a character saying words aloud; you buy
    these one at a time, so they are allowed in still-picture mode once "Talking shots" is switched on. VEO_MODEL decides the engine: gemini-omni-* uses the Interactions API,
    anything else (veo-*) uses generate_videos. A creation request is never repeated unless it surely was not
    accepted (see _rejection)."""
    from app.studio import prefs
    if config.STILLS_MODE and not (talking and prefs.value("TALKING_SHOTS")):
        raise RuntimeError("Paid AI video is switched off (still-picture mode). Nothing was sent.")
    if costs.automatic.get():
        raise RuntimeError("Paid AI video waits for you: work the studio resumed by itself never starts it. Nothing "
                           "was sent.")
    if talking and not VEO_MODEL.startswith("gemini-omni"):
        raise RuntimeError("Talking clips need a Gemini Omni video model. Nothing was sent.")
    fingerprint = hashlib.sha256(Path(start_image).read_bytes()).hexdigest()[:24]
    client(), video_client()               # a missing key fails here, before anything is written down
    from app.studio import assets
    with assets.about(shot=shot_id, purpose="clip"), assets.making(
            "clip", out_path, prompt, VEO_MODEL, {"seconds": duration, "resolution": VEO_RESOLUTION, "aspect": aspect},
            inputs=[("start image", start_image)] + ([("last frame", last_frame)] if last_frame else [])) as take:
        with frame.use(frame.VERTICAL if aspect == "9:16" else frame.HORIZONTAL):
            _video(prompt, start_image, duration, take, last_frame, timeout_s, shot_id, fingerprint, talking)


def _video(prompt: str, start_image: Path, duration: int, out_path: Path, last_frame: Optional[Path], timeout_s: int,
           shot_id: Optional[str], fingerprint: str, talking: bool = False) -> None:
    if VEO_MODEL.startswith("gemini-omni"):
        return _omni_video(prompt, start_image, duration, out_path, last_frame, timeout_s, shot_id, fingerprint, talking)
    cfg = dict(
        aspect_ratio=frame.aspect(),
        duration_seconds=duration,
        resolution=VEO_RESOLUTION,
        negative_prompt=VIDEO_NEGATIVE,
        number_of_videos=1,
    )
    if last_frame:
        cfg["last_frame"] = _img(last_frame)
    full_prompt = f"{prompt}. Smooth animation, consistent characters, no talking, {NO_TEXT}"
    start = _img(start_image)

    req, op = _submit(lambda: video_client().models.generate_videos(
        model=VEO_MODEL, prompt=full_prompt, image=start, config=types.GenerateVideosConfig(**cfg)),
        request_type="video.generate_videos", seconds=duration, shot_id=shot_id, fingerprint=fingerprint)
    name = getattr(op, "name", "") or ""
    costs.settle(req, "submitted", True, operation_id=name)
    deadline = time.time() + timeout_s
    try:                                   # only status checks from here: asking again never makes a second video
        while not op.done:
            if time.time() > deadline:
                raise TimeoutError("Veo did not finish within 15 minutes")
            time.sleep(10)
            op = _retry(lambda: client().operations.get(op), stoppable=False)
    except Exception as e:  # noqa: BLE001
        raise _unknown(req, str(e), name) from e

    # Google bills Veo only for a video it actually generated, so a failure or a filtered result is not charged
    if getattr(op, "error", None):
        costs.settle(req, "confirmed_failure", False, operation_id=name, detail=str(op.error))
        raise RuntimeError(f"Veo could not make this video: {str(op.error)[:300]}")
    res = op.response or op.result
    vids = getattr(res, "generated_videos", None) or []
    if not vids:
        reasons = getattr(res, "rai_media_filtered_reasons", None)
        costs.settle(req, "confirmed_failure", False, operation_id=name, detail=f"filtered: {reasons}")
        raise RuntimeError(f"Veo returned no video (filtered: {reasons}). Change the motion words and try again.")
    v = vids[0].video

    def save():
        if v.video_bytes:
            out_path.write_bytes(v.video_bytes)
            return
        data = _retry(lambda: client().files.download(file=v), stoppable=False)
        if data:
            out_path.write_bytes(data)
        else:
            v.save(str(out_path))
    _deliver(req, name, save, out_path)


def _omni_video(prompt: str, start_image: Path, duration: int, out_path: Path, last_frame: Optional[Path],
                timeout_s: int, shot_id: Optional[str], fingerprint: str, talking: bool = False) -> None:
    """Gemini Omni Flash image-to-video (Interactions API). Its own audio track is dropped at assembly."""
    def img(p: Path) -> dict:
        return {"type": "image", "data": base64.b64encode(Path(p).read_bytes()).decode(), "mime_type": "image/png"}
    # Omni has no negative_prompt parameter, so the things to avoid go into the prompt itself
    text = (f"Animate this exact image as a {duration}-second shot: {prompt}. Keep the first frame, characters, "
            f"art style and lighting identical; smooth natural motion, no cuts. Characters do not talk. "
            f"{NO_TEXT} Avoid: {VIDEO_NEGATIVE}.")
    if talking:
        text = prompt              # it asks for speech and moving lips: none of the words above apply
    inputs = [img(start_image)] + ([img(last_frame)] if last_frame and duration <= 10 else []) + [{"type": "text", "text": text}]

    req, inter = _submit(lambda: video_client().interactions.create(
        model=VEO_MODEL, input=inputs, background=False, store=False, stream=False, timeout=timeout_s,
        automatic_continuation=False,      # a continuation would be a further request of its own
        response_format={"type": "video", "aspect_ratio": frame.aspect(), "resolution": VEO_RESOLUTION,
                         "duration": f"{int(duration)}s"}),
        request_type="video.interaction", seconds=duration, shot_id=shot_id, fingerprint=fingerprint)
    op_id = getattr(inter, "id", "") or ""
    status = str(getattr(inter, "status", "") or "unknown")
    out = getattr(inter, "output_video", None)
    data, uri = getattr(out, "data", None), getattr(out, "uri", None)
    if not (data or uri):
        if status == "failed":             # the provider says so; it documents no billing rule, so it stays counted
            costs.settle(req, "confirmed_failure", True, operation_id=op_id, detail="status: failed")
            raise RuntimeError("The AI video failed at Google. It may still have been charged; it was not sent again.")
        raise _unknown(req, f"no video in the answer (status: {status})", op_id)

    def save():
        if data:
            out_path.write_bytes(base64.b64decode(data) if isinstance(data, str) else data)
        else:
            client().files.download(file=uri, destination=str(out_path))
    _deliver(req, op_id, save, out_path)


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
