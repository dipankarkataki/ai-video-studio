"""Speech to text on this computer, with whisper.cpp (`whisper-cli`) and a model file you put here yourself.

Nothing is downloaded and nothing leaves the computer. Without the program or the model the feature is simply not
available, and the message says what is missing.
"""
import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Tuple

from app.core.config import ROOT

CLI = os.getenv("WHISPER_CLI", "whisper-cli").strip()
MODEL = Path(os.getenv("WHISPER_MODEL", str(ROOT / "models" / "ggml-large-v3-turbo-q5_0.bin")).strip())


def available() -> Tuple[bool, str]:
    if not shutil.which(CLI):
        return False, "whisper.cpp is not installed (brew install whisper-cpp)"
    if not MODEL.is_file():
        return False, f"The speech model is not on this computer yet ({MODEL.name}, in {MODEL.parent}). It is never downloaded by the studio."
    return True, MODEL.name


def transcribe(files: List[Path], language: str = "hi", timeout: int = 3600) -> List[str]:
    """The text heard in each 16 kHz mono wav, in order. The model is loaded once for all of them."""
    ok, why = available()
    if not ok:
        raise RuntimeError(why)
    if not files:
        return []
    args = [CLI, "-m", str(MODEL), "-l", language, "-np", "-otxt"]     # not -nt: it drops the rest of longer audio
    for f in files:
        args += ["-f", str(f)]
    done = subprocess.run(args, capture_output=True, timeout=timeout)        # bytes: it can print half a character
    if done.returncode != 0:
        raise RuntimeError(f"The speech model could not run: {done.stderr.decode(errors='replace').strip()[-300:]}")
    heard = []
    for f in files:
        out = Path(f"{f}.txt")
        if not out.is_file():
            raise RuntimeError(f"The speech model wrote nothing for {f.name}")
        heard.append(out.read_text(encoding="utf-8", errors="replace").strip())
    return heard
