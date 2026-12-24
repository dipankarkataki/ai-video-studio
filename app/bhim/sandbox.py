"""Run checked Python in an OS sandbox, or a deliberately limited Linux expression runner."""
import ast
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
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
MEMORY_BYTES = 256 * 1024 * 1024
DOCKER_HOST = "unix:///var/run/docker.sock"
FALLBACK_FILE_BYTES = 1024 * 1024
FALLBACK_BUILTINS = ("abs", "all", "any", "bool", "dict", "enumerate", "float", "int", "len", "list", "max",
                     "min", "print", "range", "round", "sorted", "str", "sum", "tuple", "zip")
FALLBACK_NODES = (ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.For, ast.While, ast.If, ast.Pass, ast.Break,
                  ast.Continue, ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.Call, ast.Name,
                  ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Subscript, ast.Slice, ast.keyword, ast.Load,
                  ast.Store, ast.operator, ast.unaryop, ast.boolop, ast.cmpop)


def _launcher(runner: Path, *, linux: bool = False, fallback: bool = False) -> str:
    """Python that sets the limits, then runs the script. The limits are set inside the sandboxed process itself (not
    with preexec_fn, which runs Python between fork and exec - unsafe in this many-threaded server). Hard = soft, so the
    script cannot raise them again; its line numbers and `from __future__` imports stay as written."""
    file_bytes = FALLBACK_FILE_BYTES if fallback else MAX_FILE_BYTES
    limits = ("import resource, runpy, sys\n"
              f"resource.setrlimit(resource.RLIMIT_CPU, ({CPU_SECONDS}, {CPU_SECONDS}))\n"
              f"resource.setrlimit(resource.RLIMIT_FSIZE, ({file_bytes}, {file_bytes}))\n")
    if linux:
        limits += (f"resource.setrlimit(resource.RLIMIT_AS, ({MEMORY_BYTES}, {MEMORY_BYTES}))\n"
                   "resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n")
    if fallback:
        return limits + (
            "import builtins\n"
            f"with open({str(runner)!r}, encoding='utf-8') as source:\n"
            "    code = compile(source.read(), '<restricted tool>', 'exec')\n"
            "def guard(event, args):\n"
            "    if event == 'open' or event.startswith(('socket.', 'os.', 'subprocess.', 'ctypes.')):\n"
            "        raise PermissionError('Operation forbidden in restricted fallback')\n"
            "sys.addaudithook(guard)\n"
            f"exec(code, {{'__builtins__': {{k: getattr(builtins, k) for k in {FALLBACK_BUILTINS!r}}}}})\n")
    return limits + f"sys.argv = [{str(runner)!r}]\nrunpy.run_path({str(runner)!r}, run_name='__main__')\n"


def _check_fallback(script: str) -> None:
    if len(script) > 64 * 1024:
        raise UnsafeCode("Restricted fallback scripts must fit within 64 KiB")
    check_code(script)
    tree = ast.parse(script)
    for node in ast.walk(tree):
        if (not isinstance(node, FALLBACK_NODES) or isinstance(node, ast.Name) and node.id.startswith("_")
                or isinstance(node, ast.Call) and (not isinstance(node.func, ast.Name)
                                                   or node.func.id not in FALLBACK_BUILTINS)):
            raise UnsafeCode("Restricted fallback allows only basic computations: no imports, attributes or file access")


_AVAILABLE: Optional[bool] = None


def _mac_available() -> bool:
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


def _bubblewrap(binary: str, work=None, readable=()) -> list:
    cmd = [binary, "--unshare-all", "--unshare-net", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
           "--clearenv", "--tmpfs", "/tmp", "--proc", "/proc", "--dev", "/dev"]
    mounted = []
    for root in ("/usr", "/bin", "/lib", "/lib64", str(Path(sys.base_prefix).resolve()), str(VENV)):
        if Path(root).exists() and root != "/" and not any(root == p or root.startswith(p + "/") for p in mounted):
            cmd += ["--ro-bind", root, root]
            mounted.append(root)
    if work is not None:
        cmd += ["--bind", str(work), str(work), "--chdir", str(work)]
    for path in readable:
        cmd += ["--ro-bind", str(path), str(path)]
    return cmd


def docker_command(binary: str, name: str, *, memory="256m") -> list:
    return [binary, "--host", DOCKER_HOST, "run", "--rm", "--pull=never", "--name", name, "--network=none", "--read-only",
            f"--memory={memory}", "--cpus=1", "--pids-limit=64", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--user", f"{os.getuid()}:{os.getgid()}", "--log-driver=none", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m"]


def run_capped(cmd, *, cwd=None, stdin="", env=None, timeout, output_tail=8000):
    end = time.monotonic() + timeout
    with (tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr):
        source.write(stdin.encode("utf-8"))
        source.seek(0)
        with subprocess.Popen(cmd, cwd=cwd, stdin=source, stdout=stdout, stderr=stderr, env=env) as proc:
            try:
                while proc.poll() is None:
                    if time.monotonic() >= end:
                        raise subprocess.TimeoutExpired(cmd, timeout)
                    if sum(os.fstat(f.fileno()).st_size for f in (stdout, stderr)) > 2 * 1024 * 1024:
                        raise subprocess.SubprocessError("Sandbox output limit exceeded")
                    try:
                        proc.wait(timeout=0.05)
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            output = []
            for stream in (stdout, stderr):
                stream.seek(max(0, os.fstat(stream.fileno()).st_size - output_tail))
                output.append(stream.read(output_tail).decode(errors="replace"))
            return subprocess.CompletedProcess(cmd, proc.returncode, *output)


def stop_container(binary, name, env):
    try:
        result = subprocess.run([binary, "--host", DOCKER_HOST, "rm", "-f", name],
                                capture_output=True, timeout=8, env=env)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 or b"No such container" in result.stderr


@functools.lru_cache(maxsize=8)
def _probe(command: tuple) -> bool:
    try:
        return subprocess.run(command, capture_output=True, timeout=8).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def sandbox_backend() -> str:
    if sys.platform == "darwin":
        return "macos-sandbox-exec" if _mac_available() else "unavailable"
    if sys.platform == "linux":
        if _AVAILABLE is False:
            return "unavailable"
        binary = shutil.which("bwrap")
        if binary and _probe(tuple(_bubblewrap(binary) + ["--", sys.executable, "-I", "-c", "pass"])):
            return "linux-bwrap"
        binary = shutil.which("docker")
        image = os.getenv("BHIM_SANDBOX_IMAGE", "python:3.11-slim")
        if binary and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@-]{0,250}", image) and _probe(
                tuple(docker_command(binary, "bhim-backend-probe") + ["--entrypoint", "python", image, "-I", "-c", "pass"])):
            return "linux-docker"
        if os.getenv("BHIM_SANDBOX_FALLBACK") == "1":
            return "linux-rlimit-fallback"
    return "unavailable"


def is_sandbox_available() -> bool:
    return sandbox_backend() != "unavailable"


def available() -> bool:
    return is_sandbox_available()


def run_sandboxed(script: str, work: Path, stdin: str = "", timeout: int = 180, readable: Optional[List[Path]] = None) -> dict:
    """Run checked Python in the job folder; fallback only accepts limited computations with no file access."""
    backend = sandbox_backend()
    fallback = backend == "linux-rlimit-fallback"
    out = {"ok": False, "stdout": "", "code": -1, "sandboxed": backend not in ("unavailable", "linux-rlimit-fallback"),
           "backend": backend}
    if backend == "unavailable":
        return {**out, "stderr": "Code was refused because no working OS sandbox is available."}
    if fallback:
        try:
            _check_fallback(script)
        except (UnsafeCode, RecursionError) as e:
            return {**out, "stderr": str(e)}
        with tempfile.TemporaryDirectory(prefix="bhim-restricted-") as temp:
            return _run(script, Path(temp), "", timeout, [], out)
    return _run(script, work.resolve(), stdin, timeout, [p.resolve(strict=True) for p in readable or []], out)


def _run(script, work, stdin, timeout, readable, out):
    backend = out["backend"]
    work.mkdir(parents=True, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "MPLCONFIGDIR": str(work / ".mpl"),
           "PYTHONDONTWRITEBYTECODE": "1", "LANG": "en_US.UTF-8", "TMPDIR": "/tmp"}
    container = None
    with tempfile.NamedTemporaryFile(dir=work, prefix=".bhim-run-", suffix=".py", delete=False) as source:
        source.write(script.encode("utf-8"))
        runner = Path(source.name)
    try:
        launcher = _launcher(runner, linux=backend.startswith("linux"), fallback=backend == "linux-rlimit-fallback")
        if backend == "macos-sandbox-exec":
            cmd = [SANDBOX_EXEC, "-p", _profile(work, readable), PYTHON, "-I", "-c", launcher]
        elif backend == "linux-bwrap":
            settings = [item for key, value in env.items() for item in ("--setenv", key, value)]
            cmd = _bubblewrap(shutil.which("bwrap"), work, readable) + settings + ["--", sys.executable, "-I", "-c", launcher]
        elif backend == "linux-docker":
            binary = shutil.which("docker")
            container = "bhim-" + uuid.uuid4().hex
            image = os.getenv("BHIM_SANDBOX_IMAGE", "python:3.11-slim")
            mounts = [item for path, mode in [(work, "rw"), *((p, "ro") for p in readable)]
                      for item in ("-v", f"{path}:{path}:{mode}")]
            settings = [item for k, v in env.items() if k != "PATH" for item in ("-e", f"{k}={v}")]
            cmd = docker_command(binary, container) + mounts + settings + [
                "-i", "-w", str(work), "--entrypoint", "python", image, "-I", "-c", launcher]
        else:
            cmd = [sys.executable, "-I", "-c", launcher]
        p = run_capped(cmd, cwd=work, stdin=stdin, timeout=timeout, env=env)
        out.update(ok=p.returncode == 0, code=p.returncode, stdout=p.stdout, stderr=p.stderr[-4000:])
    except subprocess.SubprocessError as e:
        out["stderr"] = f"Timed out after {timeout}s" if isinstance(e, subprocess.TimeoutExpired) else str(e)
        if container and not stop_container(binary, container, env):
            out["stderr"] += "; could not confirm container cleanup"
    except OSError as e:
        out["stderr"] = f"Could not start the sandbox: {type(e).__name__}"
    finally:
        runner.unlink(missing_ok=True)
        removed = scrub(work)
    if removed:
        out["stderr"] += f"\n[security] removed links that pointed outside the folder: {', '.join(removed)}"
    return out


def run(script: str, work: Path, stdin: str = "", timeout: int = 180, readable: Optional[List[Path]] = None) -> dict:
    return run_sandboxed(script, work, stdin, timeout, readable)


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
