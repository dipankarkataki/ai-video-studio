"""Verify an operator-supplied source patch in a separate Git worktree and offline container."""
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from app.bhim.sandbox import docker_command, run_capped, stop_container
from app.core import config
from app.db.autonomy import AutonomyStore

TABLE = "upgrade_proposals"
MAX_PATCH = 512 * 1024
TESTS = ("tests/test_autonomy_phase4.py", "tests/test_autonomy_phase1.py", "tests/test_autonomy_phase2.py",
         "tests/test_autonomy_phase3.py", "tests/test_doctor_fixes.py")
_lock = threading.Lock()


def _env():
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_TERMINAL_PROMPT": "0"}


def _git(repo, *args, patch=None):
    result = subprocess.run(["git", "-C", str(repo), *args], input=patch, capture_output=True,
                            text=True, env=_env(), timeout=45)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-4000:] or "Git operation failed")
    return result.stdout


def _candidate_paths(worktree):
    raw = _git(worktree, "diff", "--cached", "--name-only", "--no-renames", "-z")
    paths = [Path(p) for p in raw.split("\0") if p]
    if not paths:
        raise ValueError("The patch did not change any files")
    for path in paths:
        target = worktree / path
        if (path.is_absolute() or ".." in path.parts or path.parts[0] != "app" or path.suffix != ".py"
                or any(not re.fullmatch(r"[a-zA-Z0-9_.-]+", part) or part.startswith(".") for part in path.parts)
                or target.is_symlink() or (target.exists() and (not target.is_file() or not target.resolve().is_relative_to(worktree)))):
            raise ValueError("Candidate patches may change only regular Python source files under app/")
    entries = _git(worktree, "diff", "--cached", "--raw", "--no-renames", "-z")
    for entry in entries.split("\0")[::2]:
        if entry and not (entry.startswith(":") and set(entry[1:].split()[:2]) <= {"000000", "100644"}):
            raise ValueError("Candidate patches may not change executable bits, Git links, or symlinks")
    return [p.as_posix() for p in paths]


class UpgradePipeline:
    def __init__(self, store=None, *, root=None, worktrees=None):
        self.store = store or AutonomyStore()
        self.root = Path(root or config.ROOT).resolve()
        self.worktrees = Path(worktrees or self.root.parent / ".studio-upgrades").resolve()
        if self.worktrees.is_relative_to(self.root):
            raise ValueError("Upgrade worktrees must be outside the live source tree")

    def create(self, title, description):
        if not title.strip() or not description.strip():
            raise ValueError("A proposal needs a title and description")
        return self.store.create(TABLE, source="operator", category="code", title=title[:200],
                                 description=description[:2000], status="pending", eval_json={})

    def _verify_gate(self, worktree, name, args, timeout):
        binary = shutil.which("docker")
        image = os.getenv("STUDIO_UPGRADE_IMAGE", "")
        if not binary or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@-]{0,250}", image):
            return {"gate": name, "ok": False, "exit_code": None,
                    "output": "Configure STUDIO_UPGRADE_IMAGE with a trusted, locally installed verification image and enable local Docker."}
        container = "studio-check-" + uuid.uuid4().hex
        cmd = docker_command(binary, container, memory="1g") + [
            "--mount", f"type=bind,source={worktree},target=/candidate,readonly",
            "--tmpfs", "/candidate/logs:rw,nosuid,nodev,size=32m,mode=1777",
            "--tmpfs", "/candidate/workspace:rw,nosuid,nodev,size=64m,mode=1777",
            "-e", "HOME=/tmp", "-e", "PROJECTS_DIR=/tmp/projects", "-e", "DATABASE_URL=",
            "-e", "GEMINI_API_KEY=", "-e", "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
            "-w", "/candidate", "--entrypoint", "python", image, "-B", *args]
        try:
            result = run_capped(cmd, timeout=timeout, env=_env(), output_tail=12000)
            return {"gate": name, "ok": result.returncode == 0, "exit_code": result.returncode,
                    "output": {"stdout": result.stdout, "stderr": result.stderr}}
        except subprocess.SubprocessError as e:
            stopped = stop_container(binary, container, _env())
            return {"gate": name, "ok": False, "exit_code": None,
                    "output": "Verification timed out or exceeded its output limit" + ("" if stopped else "; container cleanup unconfirmed"),
                    "error_type": type(e).__name__}
        except OSError as e:
            return {"gate": name, "ok": False, "exit_code": None, "output": f"Could not start local Docker: {type(e).__name__}"}

    def verify(self, proposal_id, patch):
        with _lock:
            row = self.store.get(TABLE, proposal_id)
            if not row or row["source"] not in ("doctor", "operator") or row["status"] != "pending":
                raise ValueError("Only a pending code upgrade proposal may be verified")
            return self._verify(row, patch)

    def _verify(self, row, patch):
        proposal_id = row["id"]
        if not re.fullmatch(r"[0-9a-f]{32}", proposal_id):
            raise ValueError("Invalid upgrade proposal ID")
        verdict = {**(row["eval_json"] or {}), "gates": [], "started_at": time.time()}
        branch = None
        self.store.update(TABLE, proposal_id, status="verifying", eval_json=verdict)
        try:
            if not isinstance(patch, str) or not 0 < len(patch.encode("utf-8")) <= MAX_PATCH:
                raise ValueError("Provide a nonempty Git patch no larger than 512 KiB")
            if _git(self.root, "status", "--porcelain") or _git(self.root, "rev-parse", "--show-toplevel").strip() != str(self.root):
                raise ValueError("Run verification from a clean repository root")
            base = _git(self.root, "rev-parse", "HEAD").strip()
            candidate = self.worktrees / proposal_id
            self.worktrees.mkdir(mode=0o700, parents=True, exist_ok=True)
            want = f"autonomy/upgrade-{proposal_id}"
            _git(self.root, "worktree", "add", "--no-checkout", "-b", want, str(candidate), base)
            branch = want
            verdict.update(base_commit=base, branch_name=branch, worktree=str(candidate),
                           rollback_cmd="git revert <merged-candidate-commit>")
            _git(candidate, "read-tree", "HEAD")
            _git(candidate, "checkout-index", "-a", "-u")
            _git(candidate, "apply", "--index", "--whitespace=error", "-", patch=patch)
            verdict["paths"] = _candidate_paths(candidate)
            _git(candidate, "diff", "--cached", "--check")
            for scratch in ("workspace", "logs"):
                mountpoint = candidate / scratch
                if mountpoint.is_symlink():
                    raise ValueError("Verification scratch mount may not be a symlink")
                mountpoint.mkdir(exist_ok=True)
            for name, args, timeout in (
                    ("ruff", ["-m", "ruff", "check", "--no-cache", "app", "tests"], 90),
                    ("pytest", ["-m", "pytest", "-p", "no:cacheprovider", *TESTS], 240),
                    ("offline_eval", ["scripts/eval.py"], 90)):
                verdict["gates"].append(self._verify_gate(candidate, name, args, timeout))
            ok = all(gate["ok"] for gate in verdict["gates"])
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
            verdict["error"] = str(e)[:4000]
            ok = False
        verdict["finished_at"] = time.time()
        return self.store.update(TABLE, proposal_id, branch_name=branch, eval_json=verdict,
                                 status="verified_ready" if ok else "rejected")
