"""Code-structure checks that catch mistakes the other tests might miss."""
import ast
import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_module_attribute_reference_exists():
    """`storage.load`, `pipeline.finalize`… - every `module.name` used anywhere must exist (catches refactor slips)."""
    bad = []
    for p in sorted((ROOT / "app").rglob("*.py")):
        tree = ast.parse(p.read_text())
        aliases = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module and n.module.startswith("app"):
                for a in n.names:
                    try:
                        importlib.import_module(f"{n.module}.{a.name}")
                        aliases[a.asname or a.name] = f"{n.module}.{a.name}"
                    except ModuleNotFoundError:
                        pass
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in aliases \
                    and not isinstance(n.ctx, ast.Store):
                if not hasattr(importlib.import_module(aliases[n.value.id]), n.attr):
                    bad.append(f"{p.relative_to(ROOT)}:{n.lineno} {n.value.id}.{n.attr}")
    assert not bad, bad


def test_no_relative_imports():
    offenders = [str(p.relative_to(ROOT)) for p in (ROOT / "app").rglob("*.py")
                 if any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(ast.parse(p.read_text())))]
    assert not offenders, offenders


def test_a_test_app_starts_no_background_work_that_changes_settings(studio, monkeypatch):
    """The start-up thread re-applied saved settings at any later moment, over whatever a test had set."""
    import threading

    from fastapi.testclient import TestClient

    from app import main
    started = []
    real = threading.Thread.start
    monkeypatch.setattr(threading.Thread, "start", lambda self: (started.append(self.name), real(self))[1])
    with TestClient(main.app, base_url="http://127.0.0.1:8000"):
        pass
    assert "db-migrate" not in started, started
