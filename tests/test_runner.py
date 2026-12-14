"""CI runs the tests in parts (scripts/test.py shard): no file may fall between them."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("studio_test_runner", ROOT / "scripts" / "test.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_every_test_file_is_in_exactly_one_part():
    names = [f.stem for f in (ROOT / "tests").glob("test_*.py")]
    seconds = json.loads(runner.DURATIONS.read_text(encoding="utf-8"))
    groups = runner.split([*names, "test_brand_new"], seconds, 4)      # a file nobody has timed yet
    assert sorted(f for g in groups for f in g) == sorted(f"tests/{n}.py" for n in [*names, "test_brand_new"])
    assert all(groups)
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "part: [1, 2, 3, 4]" in ci and "shard ${{ matrix.part }}/4" in ci
