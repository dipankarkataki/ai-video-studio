"""Run AI-written Python safely.

Two layers:
 1. static check (AST): only allowed imports, no eval/exec/__import__/subprocess/sockets/etc.
 2. macOS sandbox (sandbox-exec): no network, can't read your files or .env (API keys), can only write
    inside the job folder, can't launch other programs; clean environment (no API keys), CPU/time limits.
"""
import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from app.core.config import ROOT

VENV = ROOT / ".venv"
PYTHON = str(VENV / "bin" / "python")
SANDBOX_EXEC = shutil.which("sandbox-exec")

ALLOWED_MODULES = {
    # stdlib
    "json", "csv", "math", "cmath", "statistics", "datetime", "time", "calendar", "re", "textwrap", "random",
    "string", "itertools", "collections", "functools", "operator", "decimal", "fractions", "io", "base64",
    "zipfile", "gzip", "tarfile", "xml", "html", "uuid", "hashlib", "pathlib", "os", "copy", "typing",
    "dataclasses", "enum", "struct", "bisect", "heapq", "array", "unicodedata", "colorsys", "wave",
    "audioop", "glob", "fnmatch", "tempfile", "shutil", "pprint", "secrets", "numbers", "abc", "contextlib",
    "warnings", "sys", "locale", "difflib", "binascii", "codecs", "zlib", "mimetypes", "plistlib", "sqlite3",
    # installed third-party
    "openpyxl", "docx", "fpdf", "PIL", "matplotlib", "numpy", "mpl_toolkits",
}
BANNED_NAMES = {"eval", "exec", "compile", "__import__", "breakpoint", "input", "globals", "vars", "memoryview",
                "getattr", "setattr", "delattr", "locals"}
BANNED_ATTRS = {"system", "popen", "spawn", "spawnl", "spawnv", "spawnve", "execv", "execve", "execl", "execlp",
                "execvp", "fork", "forkpty", "kill", "killpg", "setuid", "putenv", "unsetenv", "chroot",
                "__subclasses__", "__globals__", "__builtins__", "__code__", "_getframe", "modules",
                "symlink", "link", "symlink_to", "hardlink_to", "link_to", "mkfifo", "mknod", "chflags", "lchflags",
                "__dict__", "__getattribute__", "__class__", "__bases__", "__mro__", "__loader__", "__spec__"}


class UnsafeCode(Exception):
    pass


def check_code(code: str) -> None:
    """Raise UnsafeCode with a clear reason if the code uses anything outside the allowed set."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise UnsafeCode(f"Syntax error: {e}") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name in BANNED_ATTRS or a.name in BANNED_NAMES or a.name == "*":
                    raise UnsafeCode(f"importing '{a.name}' is not allowed")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for m in mods:
                if m.split(".")[0] not in ALLOWED_MODULES:
                    raise UnsafeCode(f"import of '{m}' is not available. If it is a proven library (e.g. qrcode, "
                                     f"python-pptx), install it with install_package first - do NOT write it yourself. "
                                     f"Currently available: {', '.join(sorted(ALLOWED_MODULES))}")
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            raise UnsafeCode(f"'{node.id}' is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr in BANNED_ATTRS:
            raise UnsafeCode(f"'.{node.attr}' is not allowed")


def _profile(work: Path, readable: List[Path]) -> str:
    q = lambda p: json.dumps(str(Path(p).resolve()))  # noqa: E731
    reads = " ".join(f"(subpath {q(p)})" for p in [VENV, work, *readable])
    py_real = Path(sys.executable).resolve()
    exec_roots = {"/opt/homebrew", "/usr/local", str(py_real.parents[3]) if len(py_real.parents) > 3 else str(py_real.parent)}
    execs = " ".join(f"(subpath {json.dumps(r)})" for r in exec_roots)
    return ("(version 1)(allow default)"
            "(deny network*)"
            "(deny process-exec*)" f"(allow process-exec* {execs})"
            "(deny file-write*)"
            f"(allow file-write* (subpath {q(work)}) (subpath \"/private/var/folders\") (literal \"/dev/null\"))"
            "(deny file-write-create (vnode-type SYMLINK))"
            "(deny file-link)"
            "(deny file-read-data (subpath \"/Users\"))"
            f"(allow file-read-data {reads})")


CPU_SECONDS = 150
MAX_FILE_BYTES = 800 * 1024 * 1024


def _launcher(runner: Path) -> str:
    """Python that sets the limits, then runs the script. The limits are set inside the sandboxed process itself (not
    with preexec_fn, which runs Python between fork and exec - unsafe in this many-threaded server). Hard = soft, so the
    script cannot raise them again; its line numbers and `from __future__` imports stay as written."""
    return ("import resource, runpy, sys\n"
            f"resource.setrlimit(resource.RLIMIT_CPU, ({CPU_SECONDS}, {CPU_SECONDS}))\n"
            f"resource.setrlimit(resource.RLIMIT_FSIZE, ({MAX_FILE_BYTES}, {MAX_FILE_BYTES}))\n"
            f"sys.argv = [{str(runner)!r}]\n"
            f"runpy.run_path({str(runner)!r}, run_name='__main__')\n")


_AVAILABLE: Optional[bool] = None


def available() -> bool:
    """True only if the OS sandbox exists AND actually works here (checked once)."""
    global _AVAILABLE
    if _AVAILABLE is None:
        _AVAILABLE = False
        if SANDBOX_EXEC:
            try:
                p = subprocess.run([SANDBOX_EXEC, "-p", "(version 1) (allow default)", "/usr/bin/true"],
                                   capture_output=True, timeout=10)
                _AVAILABLE = p.returncode == 0
            except (OSError, subprocess.SubprocessError):
                _AVAILABLE = False
    return _AVAILABLE


def run(script: str, work: Path, stdin: str = "", timeout: int = 180, readable: Optional[List[Path]] = None) -> dict:
    """Run a Python script (already checked) inside the sandbox with `work` as the current folder.

    Without a working OS sandbox nothing runs: the static check alone is not a security boundary."""
    if not available():
        return {"ok": False, "stdout": "", "code": -1, "sandboxed": False,
                "stderr": "Code can't run on this computer: no OS sandbox is available (macOS sandbox-exec). "
                          "Running AI-written code without it could read your files or API keys, so it was refused."}
    work.mkdir(parents=True, exist_ok=True)
    runner = work / ".bhim_run.py"
    runner.write_text(script, encoding="utf-8")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "MPLCONFIGDIR": str(work / ".mpl"),
           "PYTHONDONTWRITEBYTECODE": "1", "LANG": "en_US.UTF-8"}
    cmd = [SANDBOX_EXEC, "-p", _profile(work, readable or []), PYTHON, "-I", "-c", _launcher(runner)]
    try:
        p = subprocess.run(cmd, cwd=work, input=stdin, capture_output=True, text=True, timeout=timeout, env=env)
        out = {"ok": p.returncode == 0, "stdout": p.stdout[-8000:], "stderr": p.stderr[-4000:], "code": p.returncode}
    except subprocess.TimeoutExpired:
        out = {"ok": False, "stdout": "", "stderr": f"Timed out after {timeout}s", "code": -1}
    finally:
        runner.unlink(missing_ok=True)
        removed = scrub(work)
    out["sandboxed"] = True
    if removed:
        out["stderr"] += f"\n[security] removed links that pointed outside the folder: {', '.join(removed)}"
    return out


def unsafe_link(p: Path) -> bool:
    """A symlink, a hard link to something else, or a path that resolves outside its folder."""
    try:
        return p.is_symlink() or (p.is_file() and p.stat().st_nlink > 1)
    except OSError:
        return True


def scrub(work: Path) -> List[str]:
    """Delete every symlink / hard link inside the job folder so trusted code can never follow one."""
    removed = []
    for p in sorted(work.rglob("*"), key=lambda x: -len(x.parts)):
        if unsafe_link(p):
            try:
                p.unlink()
                removed.append(p.name)
            except OSError:
                pass
    return removed


def inside(base: Path, p: Path) -> bool:
    """True if p is a real file inside base (no links, no escaping)."""
    try:
        if unsafe_link(p):
            return False
        rp, rb = p.resolve(strict=True), base.resolve()
        return rb in rp.parents or rp == rb
    except OSError:
        return False


def snapshot(work: Path) -> dict:
    return {p.relative_to(work).as_posix(): p.lstat().st_mtime for p in work.rglob("*")
            if not unsafe_link(p) and p.is_file() and not any(part.startswith(".") for part in p.relative_to(work).parts)}


def new_files(before: dict, work: Path) -> List[str]:
    after = snapshot(work)
    return [k for k, v in after.items() if k not in before or before[k] != v]
