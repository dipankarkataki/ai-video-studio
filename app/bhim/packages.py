"""Package installs for the Tools Manager: use proven libraries instead of writing capabilities from scratch.

- Vetted packages (well-known, maintained, no system dependencies) install automatically.
- Anything else needs the user's approval in the chat first.
Installed packages go into the app's .venv, are recorded in requirements-bhim.txt (run.sh installs them on a
fresh setup) and their modules become importable inside the sandbox.
"""
import importlib.metadata as md
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Dict, List

from app.core.config import ROOT
from app.bhim import sandbox, store

REQS = ROOT / "requirements-bhim.txt"
STATE = store.WORKSPACE / "packages.json"

# pip name → what it's for (all pure-Python or with ready wheels for macOS; no system libraries needed)
VETTED: Dict[str, str] = {
    "qrcode": "QR code images", "segno": "QR codes (PNG/SVG)", "python-barcode": "barcodes",
    "python-pptx": "PowerPoint presentations (.pptx)", "pypdf": "read/merge/split PDFs", "pypdfium2": "render PDF pages to images",
    "reportlab": "advanced PDF drawing", "xlsxwriter": "Excel files with rich charts/formatting", "pandas": "data analysis",
    "markdown": "Markdown → HTML", "ebooklib": "EPUB e-books", "svgwrite": "SVG drawing", "tabulate": "text tables",
    "wordcloud": "word-cloud images", "num2words": "numbers to words (incl. Hindi)", "python-dateutil": "dates",
    "pyyaml": "YAML files", "odfpy": "OpenDocument files", "icalendar": "calendar (.ics) files", "vobject": "vCards",
    "fonttools": "font tools", "imageio": "GIF/animation frames", "openpyxl": "Excel", "python-docx": "Word",
}
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def _modules_of(pkg: str) -> List[str]:
    """Top-level importable modules a distribution provides."""
    try:
        dist = md.distribution(pkg)
    except md.PackageNotFoundError:
        return []
    top = (dist.read_text("top_level.txt") or "").split()
    if not top:
        top = sorted({Path(str(f)).parts[0].removesuffix(".py") for f in (dist.files or [])
                      if not str(f).startswith(("..", "__pycache__")) and ".dist-info" not in str(f)
                      and (str(f).endswith(".py") or "/" in str(f))})
    return [m for m in top if m.isidentifier() and not m.startswith("_")]


def allow_installed() -> None:
    """Make previously installed packages importable in the sandbox (called at startup)."""
    for mods in _state().values():
        sandbox.ALLOWED_MODULES.update(mods)


def installed() -> dict:
    return _state()


def install(pkg: str) -> dict:
    """pip-install a package into the app's environment (trusted step, needs internet)."""
    if not NAME_RE.match(pkg or ""):
        return {"ok": False, "error": "invalid package name"}
    py = str(sandbox.VENV / "bin" / "python")
    p = subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-q", pkg],
                       capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        return {"ok": False, "error": (p.stderr or p.stdout)[-1200:]}
    mods = _modules_of(pkg)
    version = md.version(pkg)
    st = _state()
    st[pkg] = mods
    STATE.write_text(json.dumps(st, indent=1))
    lines = set(REQS.read_text().split()) if REQS.exists() else set()
    if not any(l.split("=")[0].lower() == pkg.lower() for l in lines):
        with REQS.open("a") as f:
            f.write(f"{pkg}>={version}\n")
    sandbox.ALLOWED_MODULES.update(mods)
    return {"ok": True, "package": pkg, "version": version, "modules": mods,
            "note": f"Installed. Import it as: {', '.join(mods) or pkg}"}


def request(sid: str, task_id: str, pkg: str, reason: str) -> dict:
    """Vetted → install now. Otherwise → ask the user in the chat."""
    if pkg in _state() or pkg.lower() in {k.lower() for k in _state()}:
        return {"ok": True, "package": pkg, "modules": _state().get(pkg, []), "note": "already installed"}
    if pkg.lower() in {k.lower() for k in VETTED}:
        store.task_log(sid, task_id, f"📦 installing vetted package {pkg}…")
        return install(pkg)
    aid = "a" + str(int(time.time() * 1000))[-8:]

    def fn(d):
        d.setdefault("approvals", []).append({"id": aid, "kind": "install_package", "package": pkg,
                                              "reason": reason[:300], "task": task_id, "status": "pending",
                                              "at": time.time()})
    store.update(sid, fn)
    return {"ok": False, "needs_user_approval": True, "approval_id": aid,
            "error": f"'{pkg}' is not on the vetted list - the user must approve installing it. Finish your task with "
                     f"status awaiting_user and tell them why you need it; they can approve it in the chat and ask "
                     f"BHIM to continue."}


def decide(sid: str, aid: str, approve: bool) -> dict:
    d = store.load(sid)
    a = next((x for x in d.get("approvals", []) if x["id"] == aid), None)
    if not a or a["status"] != "pending":
        raise ValueError("No pending approval with that id")
    result = install(a["package"]) if approve else {"ok": True}

    def fn(x):
        for y in x.get("approvals", []):
            if y["id"] == aid:
                y["status"] = ("installed" if result.get("ok") else "failed") if approve else "declined"
                y["result"] = result
        x["messages"].append({"role": "bhim", "kind": "answer", "at": time.time(), "files": [],
                              "text": (f"📦 Installed **{a['package']}** ({result.get('version', '')}). "
                                       "Say *continue* and I'll finish the job with it."
                                       if approve and result.get("ok") else
                                       f"⚠️ Installing {a['package']} failed: {result.get('error', '')[:300]}"
                                       if approve else f"OK - I won't install {a['package']}.")})
    store.update(sid, fn)
    return result
