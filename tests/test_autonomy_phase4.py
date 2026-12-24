"""Sandbox boundaries, provider cooldowns and isolated patch verification."""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.bhim import sandbox
from app.core import config, provider_health
from app.db.autonomy import AutonomyStore
from app.studio import autonomy, doctor, upgrader, youtube


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    monkeypatch.setattr(sandbox, "_AVAILABLE", None)
    monkeypatch.delenv("BHIM_SANDBOX_FALLBACK", raising=False)
    monkeypatch.delenv("BHIM_SANDBOX_IMAGE", raising=False)


def test_linux_detection_prioritizes_working_os_backends(linux, tmp_path, monkeypatch):
    def which(name):
        return "/usr/bin/" + name

    seen = []
    monkeypatch.setattr(sandbox.shutil, "which", which)
    monkeypatch.setattr(sandbox, "_probe", lambda cmd: True)

    def launch(cmd, **kw):
        assert kw["cwd"] == tmp_path
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

    monkeypatch.setattr(sandbox, "run_capped", launch)
    monkeypatch.setenv("BHIM_SANDBOX_FALLBACK", "1")
    assert sandbox.is_sandbox_available()
    r = sandbox.run_sandboxed("print('ok')", tmp_path)
    assert (r["backend"], r["ok"], r["sandboxed"]) == ("linux-bwrap", True, True)
    assert {"--unshare-net", "--ro-bind", "--tmpfs", "--die-with-parent"}.issubset(seen[-1])
    assert "RLIMIT_AS" in seen[-1][-1] and "RLIMIT_CPU" in seen[-1][-1]
    monkeypatch.setattr(sandbox, "_probe", lambda cmd: cmd[0].endswith("/docker"))
    assert sandbox.run_sandboxed("print('ok')", tmp_path)["backend"] == "linux-docker"
    assert {"--network=none", "--read-only", "--memory=256m", "--cpus=1", "--pull=never"}.issubset(seen[-1])
    monkeypatch.setattr(sandbox, "_probe", lambda cmd: False)
    assert sandbox.sandbox_backend() == "linux-rlimit-fallback"


@pytest.mark.skipif(sys.platform != "linux", reason="Runs the Linux fallback subprocess")
def test_linux_refuses_by_default_and_executes_only_restricted_fallback(linux, tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: None)
    work = tmp_path / "job"
    assert not sandbox.is_sandbox_available()
    assert sandbox.run_sandboxed("print('no')", work)["backend"] == "unavailable"
    assert not work.exists()
    monkeypatch.setenv("BHIM_SANDBOX_FALLBACK", "1")
    ok = sandbox.run_sandboxed("print(sum(range(10)))", work)
    assert ok["backend"] == "linux-rlimit-fallback" and ok["stdout"].strip() == "45" and not ok["sandboxed"]
    for denied in ("import socket", "import os", "open('outside', 'w')"):
        assert not sandbox.run_sandboxed(denied, work)["ok"]
    assert not work.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Applies Linux resource limits in a real subprocess")
def test_fallback_has_wall_cpu_and_address_space_limits(linux, tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: None)
    monkeypatch.setenv("BHIM_SANDBOX_FALLBACK", "1")
    timed = sandbox.run_sandboxed("while True: pass", tmp_path, timeout=0.15)
    assert not timed["ok"] and "Timed out" in timed["stderr"]
    monkeypatch.setattr(sandbox, "CPU_SECONDS", 1)
    cpu = sandbox.run_sandboxed("while True: pass", tmp_path, timeout=5)
    assert not cpu["ok"] and cpu["code"] < -1
    memory = sandbox.run_sandboxed("value = list(range(1000000000))", tmp_path, timeout=5)
    assert not memory["ok"] and "MemoryError" in memory["stderr"]


def test_provider_cooldown_stops_commissioning_and_expires(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(provider_health, "FILE", tmp_path / "provider-health.json")
    monkeypatch.setattr(config, "STILLS_MODE", True)
    monkeypatch.setattr(provider_health.time, "time", lambda: 30)
    monkeypatch.setattr(youtube, "_access", lambda: "mock")
    monkeypatch.setattr(youtube, "RETRY_WAITS", ())
    monkeypatch.setattr(youtube.requests, "get", lambda *a, **k: SimpleNamespace(
        status_code=403, json=lambda: {"error": {"message": "quota exceeded"}}))
    for _ in range(provider_health.THRESHOLD):
        with pytest.raises(RuntimeError, match="quota exceeded"):
            youtube._get("https://mock.invalid")
    assert provider_health.blocked() == ["YouTube"]
    assert provider_health.status()["YouTube"]["state"] == "cooldown"
    assert provider_health.status(now=30 + provider_health.COOLDOWN)["YouTube"]["state"] == "available"
    autonomy.set_autonomy_enabled(True)
    store = AutonomyStore(tmp_path / "health.db")
    assert autonomy.commission_next_video("channel", store=store) is None
    assert store.list("autonomy_jobs") == []


def test_doctor_emits_one_proposal_for_recurring_code_finding(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path)
    finding = doctor._f("repeated-error", "reliability", "high", "Recurring error", "Detail",
                        [], {"kind": "code"})
    monkeypatch.setattr(doctor, "CHECKS", (lambda: [finding],))
    doctor.audit()
    doctor.audit()
    row, = AutonomyStore().list("upgrade_proposals")
    assert (row["source"], row["status"]) == ("doctor", "pending")
    assert row["eval_json"]["evidence"] == [{"finding": "repeated-error", "severity": "high"}]
    same = doctor.emit_upgrade_proposal(" RELIABILITY ", "review doctor finding repeated-error", "Different wording")
    assert same["id"] == row["id"]


@pytest.fixture
def pipeline(tmp_path):
    root = tmp_path / "live"
    root.mkdir()
    src = root / "app"
    src.mkdir()
    (src / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "app/sample.py"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "baseline"], check=True)
    return upgrader.UpgradePipeline(AutonomyStore(tmp_path / "upgrade.db"), root=root, worktrees=tmp_path / "trees")


PATCH = """diff --git a/app/sample.py b/app/sample.py
--- a/app/sample.py
+++ b/app/sample.py
@@ -1 +1 @@
-VALUE = 1
+VALUE = 2
"""


@pytest.mark.parametrize("failing", [None, "pytest"])
def test_upgrade_verdict_uses_isolated_candidate_and_preserves_live_tree(pipeline, monkeypatch, failing):
    proposal = pipeline.create("Improve a sample", "Operator-reviewed source patch")
    seen = []
    monkeypatch.setenv("STUDIO_UPGRADE_IMAGE", "studio-verification:test")
    monkeypatch.setattr(upgrader.shutil, "which", lambda name: "/usr/bin/docker")

    def gate(cmd, **kwargs):
        state = pipeline.store.get("upgrade_proposals", proposal["id"])
        assert state["status"] == "verifying"
        candidate = pipeline.worktrees / proposal["id"]
        assert (candidate / "app" / "sample.py").read_text() == "VALUE = 2\n"
        assert {"--network=none", "--read-only", "--pull=never", "GEMINI_API_KEY="}.issubset(cmd)
        assert f"type=bind,source={candidate},target=/candidate,readonly" in cmd
        name = next((x for x in ("ruff", "pytest") if x in cmd), "offline_eval")
        seen.append(name)
        return subprocess.CompletedProcess(cmd, int(name == failing), "gate output", "")

    monkeypatch.setattr(upgrader, "run_capped", gate)
    result = pipeline.verify(proposal["id"], PATCH)
    assert result["status"] == ("rejected" if failing else "verified_ready"), result["eval_json"]
    meta = result["eval_json"]
    assert seen == ["ruff", "pytest", "offline_eval"], meta
    assert meta["paths"] == ["app/sample.py"] and meta["rollback_cmd"].startswith("git revert ")
    assert meta["branch_name"] == f"autonomy/upgrade-{proposal['id']}"
    assert meta["base_commit"] == subprocess.check_output(["git", "-C", str(pipeline.root), "rev-parse", "HEAD"], text=True).strip()
    assert Path(meta["worktree"]).is_relative_to(pipeline.worktrees)
    assert (pipeline.root / "app" / "sample.py").read_text() == "VALUE = 1\n"
    assert not subprocess.check_output(["git", "-C", str(pipeline.root), "status", "--porcelain"], text=True)


def test_upgrade_refuses_dirty_live_checkout_without_any_gate(pipeline, monkeypatch):
    proposal = pipeline.create("Clean only", "Do not consume work in progress")
    (pipeline.root / "note.txt").write_text("unsaved work", encoding="utf-8")
    monkeypatch.setattr(upgrader, "run_capped", lambda *a, **k: pytest.fail("No gate should execute"))
    result = pipeline.verify(proposal["id"], PATCH)
    assert result["status"] == "rejected" and "clean repository" in result["eval_json"]["error"]
    assert not result["eval_json"]["gates"] and not pipeline.worktrees.exists()
