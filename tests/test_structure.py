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
