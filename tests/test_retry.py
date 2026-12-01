"""Retrying Google calls: dropped connections ("Broken pipe") and busy answers are retried; bad requests are not;
a call that creates something billed is only retried when the request surely never arrived."""
import httpx2 as httpx
import pytest
from google.genai import errors

from app.ai import gemini


def _api_error(code):
    return errors.APIError(code, {"error": {"code": code, "message": "x", "status": "X"}})


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    monkeypatch.setattr(gemini.cancel, "sleep", lambda s: None)


def _flaky(exc, fails=1):
    calls = []

    def fn():
        calls.append(1)
        if len(calls) <= fails:
            raise exc
        return "ok"
    return fn, calls


def test_broken_pipe_is_retried():
    fn, calls = _flaky(httpx.ReadError("[Errno 32] Broken pipe"))
    assert gemini._retry(fn) == "ok" and len(calls) == 2


@pytest.mark.parametrize("exc", [httpx.ConnectError("refused"), httpx.RemoteProtocolError("closed"),
                                 httpx.ReadTimeout("slow"), BrokenPipeError(32, "Broken pipe"),
                                 _api_error(503), _api_error(429)])
def test_temporary_failures_are_retried(exc):
    assert gemini._transient(exc)


@pytest.mark.parametrize("exc", [_api_error(400), _api_error(403), ValueError("bad prompt")])
def test_real_errors_are_not_retried(exc):
    fn, calls = _flaky(exc)
    with pytest.raises(type(exc)):
        gemini._retry(fn)
    assert len(calls) == 1


def test_create_call_is_not_retried_after_a_mid_request_drop():
    """The batch may already exist on Google's side: retrying could bill it twice."""
    fn, calls = _flaky(httpx.ReadError("[Errno 32] Broken pipe"))
    with pytest.raises(httpx.ReadError):
        gemini._retry(fn, idempotent=False)
    assert len(calls) == 1
    fn, calls = _flaky(httpx.ConnectError("refused"))          # never arrived: safe to retry
    assert gemini._retry(fn, idempotent=False) == "ok" and len(calls) == 2
    assert gemini._transient(_api_error(503), idempotent=False)   # Google answered: nothing was created


def test_references_are_sent_compact(tmp_path):
    """A ~3 MB character sheet goes to the model as a small JPEG, so pictures with many characters stay far below
    the request size limit (the cause of INVALID_ARGUMENT / "Broken pipe" on big casts)."""
    import io
    import os

    from PIL import Image
    big = tmp_path / "sheet.png"
    Image.frombytes("RGB", (2400, 1350), os.urandom(2400 * 1350 * 3)).save(big)   # noise: worst case for size
    data = gemini.ref_jpeg(big)
    img = Image.open(io.BytesIO(data))
    assert img.format == "JPEG" and max(img.size) == gemini.REF_MAX_SIDE
    assert len(data) < big.stat().st_size / 4
