"""Economy pictures: the same model, the same prompts and references, through Gemini's Batch mode at half price.

Google processes batch jobs asynchronously - usually within minutes to a few hours, at most 24 hours - for 50% of
the normal price. The pictures are identical in quality; only the waiting time differs.

submit()  writes one JSONL request per shot (prompt + reference images, downscaled to keep the file small),
          uploads it and starts the batch job; returns the job name (kept on the project so a restart resumes it).
status()  the job's state and progress.
results() {shot id: PNG bytes | error} once the job has finished; usage is recorded at the batch price.
The whole batch is held in the spend ledger before it is sent. A picture with no usage figures keeps its share of
the hold, and so does a batch that was cancelled, failed or expired.
"""
import base64
import io
import json
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

from app.ai import gemini
from app.core import costs
from app.core.config import GEMINI_IMAGE_MODEL

DONE = {"JOB_STATE_SUCCEEDED", "JOB_STATE_PARTIALLY_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED",
        "JOB_STATE_EXPIRED"}
BATCH_DISCOUNT = 0.5


def _ref_part(path: Path) -> dict:
    return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(gemini.ref_jpeg(path)).decode()}}


def _request(prompt: str, refs: List[Tuple[str, Path]], aspect: str, size: str = "") -> dict:
    parts: list = []
    text = f"{prompt}\n\n{gemini.NO_TEXT}"
    real = [(lab, p) for lab, p in refs if p and Path(p).exists()]
    if real:
        text = gemini.REF_INTRO + text
    parts.append({"text": text})
    for lab, p in real:
        parts.append({"text": gemini.ref_caption(lab)})
        parts.append(_ref_part(Path(p)))
    return {"contents": [{"role": "user", "parts": parts}],
            "generation_config": {"response_modalities": ["TEXT", "IMAGE"], "image_config": {"aspect_ratio": aspect, **({"image_size": size} if size else {})}}}


def _bound(items: List[dict]) -> float:
    """The most the batch can cost."""
    total = 0.0
    for it in items:
        req = _request(it["prompt"], [], it.get("aspect", "16:9"), it.get("size", ""))
        chars = sum(len(p.get("text", "")) for p in req["contents"][0]["parts"]) + len(gemini.REF_INTRO)
        tokens = chars + costs.IMAGE_IN_TOKENS * len(it.get("refs") or [])
        out = costs.IMAGE_OUT_TOKENS.get(it.get("size", ""), costs.IMAGE_OUT_TOKENS["4K"])
        total += costs.price("image", tokens, out) * BATCH_DISCOUNT
    return total


def submit(items: List[dict], label: str) -> str:
    """items: [{key, prompt, refs: [(label, path)], aspect}] → the batch job name."""
    from google.genai import types
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps({"key": it["key"], "request": _request(it["prompt"], it.get("refs") or [], it.get("aspect", "16:9"), it.get("size", ""))}) + "\n")
        path = f.name
    try:
        up = gemini._retry(lambda: gemini.client().files.upload(
            file=path, config=types.UploadFileConfig(display_name=f"{label}.jsonl", mime_type="jsonl")))
        most = _bound(items)

        def create():
            hold = costs.reserve(GEMINI_IMAGE_MODEL, most, note="batch (half price)",
                                 extra={"items": len(items), "intent": label})
            gemini._wire.sent = False
            try:
                job = gemini.client().batches.create(model=GEMINI_IMAGE_MODEL, src=up.name,
                                                     config={"display_name": label[:120]})
            except BaseException as e:
                costs._settle_quietly(hold, "released" if gemini.not_charged(e) else "uncertain")
                raise
            costs._settle_quietly(hold, "batch-open", extra={"batch": job.name})
            return job
        job = gemini._retry(create, idempotent=False)   # never two batches
    finally:
        Path(path).unlink(missing_ok=True)
    return job.name


def status(name: str) -> dict:
    job = gemini._retry(lambda: gemini.client().batches.get(name=name), stoppable=False)
    st = getattr(job.state, "name", str(job.state))
    cs = job.completion_stats
    return {"state": st, "done": st in DONE, "ok": st == "JOB_STATE_SUCCEEDED",
            "succeeded": int(getattr(cs, "successful_count", 0) or 0) if cs else 0,
            "failed": int(getattr(cs, "failed_count", 0) or 0) if cs else 0,
            "file": getattr(job.dest, "file_name", None) if job.dest else None,
            "error": str(job.error)[:300] if job.error else ""}


def results(name: str) -> Dict[str, object]:
    """{key: PNG bytes, or an error string}, from whatever result file a finished batch has, successful or not.
    A successful batch is charged at the batch price; any other keeps its whole hold, uncertain."""
    st = status(name)
    if not st.get("file"):
        if st["ok"]:
            raise RuntimeError(f"The finished batch has no result file ({st['state']})")
        costs.close_batch(name)
        return {}
    raw = gemini._retry(lambda: gemini.client().files.download(file=st["file"]), stoppable=False)
    out: Dict[str, object] = {}
    hold = costs.batch_hold(name)        # None for a batch sent before batches were held
    spent, tokens_in, tokens_out, priced = 0.0, 0, 0, 0
    for line in raw.decode("utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:           # a cut-off line: that picture counts as not returned
            continue
        key = row.get("key")
        resp = row.get("response") or {}
        if row.get("error") or not resp:
            out[key] = f"error: {str(row.get('error'))[:200]}"
            continue
        u = resp.get("usageMetadata") or resp.get("usage_metadata") or {}
        tin = int(u.get("promptTokenCount") or u.get("prompt_token_count") or 0)
        tout = int(u.get("candidatesTokenCount") or u.get("candidates_token_count") or 0)
        usd = costs.price("image", tin, tout) * BATCH_DISCOUNT
        if not hold:
            costs.record(GEMINI_IMAGE_MODEL, tin, tout, usd=usd, note="batch (half price)")
        elif tin or tout:
            spent, tokens_in, tokens_out, priced = spent + usd, tokens_in + tin, tokens_out + tout, priced + 1
        data = None
        for cand in resp.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    try:
                        data = base64.b64decode(inline["data"])
                    except ValueError:
                        data = None
                    break
            if data:
                break
        out[key] = data if data else f"error: no picture returned ({(resp.get('candidates') or [{}])[0].get('finishReason', 'blocked')})"
    if hold and not st["ok"]:
        costs.close_batch(name)      # Google's billing of an unsuccessful batch is unknown: nothing is released
    elif hold:
        items = hold["items"] or len(out) or 1
        unpriced = max(0, items - priced)       # no usage figures for these: their share of the hold stays
        costs.close_batch(name, spent + hold["usd"] * unpriced / items, tokens_in, tokens_out)
    return out


def save_png(data: bytes, out: Path, aspect: str = "16:9") -> None:
    img = Image.open(io.BytesIO(data))
    out.parent.mkdir(parents=True, exist_ok=True)
    if aspect in ("16:9", "9:16"):
        img = gemini._fit_frame(img, aspect)
    part = out.with_name(out.name + ".part")
    img.convert("RGB").save(part, "PNG")
    part.replace(out)            # the file is either whole or not there


def find(label: str) -> Optional[str]:
    """The name of the batch sent under this label, from Google's list of batches (a read, not a paid call)."""
    jobs = gemini._retry(lambda: list(gemini.client().batches.list(config={"page_size": 100})))
    return next((j.name for j in jobs if j.display_name == label), None)


def cancel(name: Optional[str]) -> None:
    """Raises when Google doesn't confirm, and then leaves the hold open. Only ever called on your word."""
    if name:
        gemini.client().batches.cancel(name=name)
        costs.close_batch(name)          # Google may still bill what it had made: the whole hold stays counted
