"""The execution record of an AI call (T07): which instructions and versions, how big the context, and fingerprints of
what went in and came out. It goes on the call's own ledger line - no second log.

Never the text itself: only ids, versions, sizes and hashes, so nothing private and no key is stored.
"""
import contextvars
import hashlib
import re
from typing import List, Optional

_read: contextvars.ContextVar[tuple] = contextvars.ContextVar("instructions_read", default=())
_sources: contextvars.ContextVar[tuple] = contextvars.ContextVar("context_sources", default=())
KEEP = 24


def used(instruction: str, version: int, text: str) -> None:
    """An instruction was read in this context; the next call records it if it really carries it."""
    head = max(re.split(r"\{\w+\}", text), key=len)[:200]      # a template is recognised by its longest fixed stretch
    if len(head) >= 20:
        _read.set(tuple(x for x in _read.get() if x[0] != instruction)[-KEEP:] + ((instruction, version, head),))


def sources(names: List[str]) -> None:
    """What the context of the next call was built from (channel, playbook, lessons…)."""
    _sources.set(tuple(names))


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _walk(x, texts: list, files: list) -> None:
    if x is None:
        return
    if isinstance(x, str):
        texts.append(x)
    elif isinstance(x, (list, tuple)):
        for item in x:
            _walk(item, texts, files)
    elif hasattr(x, "tobytes") and hasattr(x, "size"):                  # a picture given as an image object
        files.append(x.tobytes())
    else:
        for part in getattr(x, "parts", None) or []:
            _walk(part, texts, files)
        if getattr(x, "text", None):
            texts.append(x.text)
        data = getattr(getattr(x, "inline_data", None), "data", None)
        if data:
            files.append(data)


def describe(contents, config_) -> dict:
    """The record of one call, and forget what was read for it."""
    texts: list = []
    files: list = []
    system = getattr(config_, "system_instruction", None)
    sys_texts: list = []
    _walk(system, sys_texts, files)
    _walk(contents, texts, files)
    whole = "\n".join([*sys_texts, *texts])
    prompts = [f"{i}@{v}" for i, v, head in _read.get() if head in whole]
    out = {"input": _digest(whole.encode("utf-8", "replace") + b"".join(_digest(f).encode() for f in files)),
           "system_chars": sum(map(len, sys_texts)), "chars": sum(map(len, texts)), "files": len(files)}
    if prompts:
        out["prompts"] = prompts
    if _sources.get():
        out["sources"] = list(_sources.get())
    _read.set(())
    _sources.set(())
    return out


def output(resp) -> Optional[str]:
    """A fingerprint of the answer."""
    parts: list = []
    try:
        for c in resp.candidates or []:
            for p in (c.content.parts if c.content else []) or []:
                parts.append((p.text or "").encode("utf-8", "replace") if p.text else (getattr(p.inline_data, "data", None) or b""))
    except (AttributeError, TypeError):
        return None
    return _digest(b"".join(parts)) if parts else None
