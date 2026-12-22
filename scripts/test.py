#!/usr/bin/env python3
"""Run the tests at the level you need. Never touches your real data: every run uses a copy of the code.

    python scripts/test.py quick [tests/test_x.py ...]   the fast tests, plus the files you name
    python scripts/test.py full                          every test, split over several processes
    python scripts/test.py shard 1/4                     one part of every test, in this folder (CI runs the parts side by side)

`full` tests a snapshot of what is staged (`git add` first), so you can keep editing while it runs, and `git commit`
afterwards commits exactly what was tested. On macOS the runs are sandboxed: no network, no writes to projects/,
workspace/, train-data/, backups/, logs/ or .env. Timings of the last full run are kept in .test-timings.xml; they
balance the next run and decide which tests are "fast" (under a second).
"""
import collections
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from defusedxml.ElementTree import parse as parse_xml

ROOT = Path(__file__).resolve().parents[1]
TIMINGS = ROOT / ".test-timings.xml"
FAST_S = 1.0
PROCESSES = int(os.getenv("TEST_PROCESSES", "4"))
DURATIONS = ROOT / "tests" / "durations.json"     # seconds per test file, to balance the CI parts
PRIVATE = ["projects", "workspace", "train-data", "backups", "logs"]
ENV = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "DATABASE_URL")}


def git(*args, cwd=ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


def sandbox(work: Path) -> list:
    if sys.platform != "darwin" or not shutil.which("sandbox-exec"):
        print("note: no sandbox on this system - the tests' own isolation still applies")
        return []
    deny = " ".join(f'(subpath "{ROOT / name}")' for name in PRIVATE)
    profile = work / "tests.sb"
    profile.write_text('(version 1)\n(allow default)\n(deny network-outbound)\n(allow network-outbound (remote ip "localhost:*"))\n'
                       '(allow network-outbound (remote unix-socket))\n'
                       f'(deny file-write* {deny} (literal "{ROOT / ".env"}"))\n', encoding="utf-8")
    return ["sandbox-exec", "-f", str(profile)]


def timings() -> dict:
    """{"tests.test_x": {test name: seconds}} from the last full run."""
    got: dict = collections.defaultdict(dict)
    if TIMINGS.is_file():
        for case in parse_xml(TIMINGS).iter("testcase"):
            got[case.get("classname", "")][case.get("name", "")] = float(case.get("time") or 0)
    return got


def copy_of(tree: str, folder: Path) -> Path:
    subprocess.run(["git", "clone", "-q", str(ROOT), str(folder)], env=ENV, check=True)
    git("read-tree", "--reset", "-u", tree, cwd=folder)
    return folder


def pytest(work: Path, folder: Path, n: int, args: list) -> subprocess.Popen:
    cmd = [*sandbox(work), sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-rf",
           f"--basetemp={work / f'tmp{n}'}", f"--junitxml={work / f'p{n}.xml'}", *args]
    with open(work / f"p{n}.log", "w") as log:      # the child keeps its own copy of the handle
        return subprocess.Popen(cmd, cwd=folder, env=ENV, stdout=log, stderr=subprocess.STDOUT)


def quick(work: Path, named: list) -> int:
    slow = [f"--deselect={cls.replace('.', '/')}.py::{test}" for cls, tests in timings().items() for test, s in tests.items()
            if s >= FAST_S and f"{cls.replace('.', '/')}.py" not in named]
    if not TIMINGS.is_file():
        print("no timings yet: run `full` once, after which `quick` leaves the slow tests out")
    folder = copy_of(git("write-tree"), work / "code")
    for f in git("ls-files", "-m", "-o", "--exclude-standard").split():        # quick: what you have now, staged or not
        (folder / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, folder / f)
    code = pytest(work, folder, 0, ["-q", *slow]).wait()
    print((work / "p0.log").read_text()[-3000:])
    return code


def split(names: list, seconds: dict, parts: int) -> list:
    """The test files in `parts` groups of about equal time: longest first, each into the lightest group."""
    usual = sorted(seconds.values())[len(seconds) // 2] if seconds else 1
    groups, load = [[] for _ in range(parts)], [0.0] * parts
    for name in sorted(names, key=lambda n: (-seconds.get(n, usual), n)):
        i = load.index(min(load))
        groups[i].append(f"tests/{name}.py")
        load[i] += seconds.get(name, usual)
    return groups


def shard(which: str) -> int:
    """One part in this folder, for CI: its checkout is already a throwaway copy."""
    part, parts = (int(x) for x in which.split("/"))
    if not 1 <= part <= parts:
        print(__doc__)
        return 2
    seconds = json.loads(DURATIONS.read_text(encoding="utf-8"))
    files = split([f.stem for f in ROOT.glob("tests/test_*.py")], seconds, parts)[part - 1]
    print(f"part {part} of {parts}: {len(files)} test files", flush=True)
    return subprocess.call([sys.executable, "-m", "pytest", "-rf", "--durations=10", *files], cwd=ROOT, env=ENV)


def full(work: Path) -> int:
    tree = git("write-tree")
    if git("diff", "--name-only") or git("ls-files", "-o", "--exclude-standard"):
        print("note: unstaged or new files are NOT in this run - `git add` them to test them")
    folders = [copy_of(tree, work / f"code{i}") for i in range(PROCESSES)]
    seconds = {cls.split(".")[-1]: sum(tests.values()) for cls, tests in timings().items()}
    shards = split([f.stem for f in folders[0].glob("tests/test_*.py")], seconds, len(folders))
    running = [pytest(work, folders[i], i, shard) for i, shard in enumerate(shards) if shard]
    codes = [p.wait() for p in running]
    merged, total = ET.Element("testsuites"), collections.Counter()
    for i in range(len(running)):
        for suite in parse_xml(work / f"p{i}.xml").iter("testsuite"):
            merged.append(suite)
            total.update({k: int(suite.get(k, 0)) for k in ("tests", "failures", "errors", "skipped")})
        for line in (work / f"p{i}.log").read_text().splitlines():
            if line.startswith(("FAILED", "ERROR")):
                print(line)
    ET.ElementTree(merged).write(TIMINGS)
    passed = total["tests"] - total["failures"] - total["errors"] - total["skipped"]
    print(f"{passed} passed, {total['failures']} failed, {total['errors']} errors, {total['skipped']} skipped of "
          f"{total['tests']} - snapshot {tree[:12]}")
    return 0 if all(c == 0 for c in codes) else 1


def main() -> int:
    level = sys.argv[1] if len(sys.argv) > 1 else ""
    if level == "shard" and len(sys.argv) == 3:
        return shard(sys.argv[2])
    if level not in ("quick", "full"):
        print(__doc__)
        return 2
    start = time.time()
    with tempfile.TemporaryDirectory(prefix="studio-tests-") as tmp:
        work = Path(tmp)
        code = quick(work, sys.argv[2:]) if level == "quick" else full(work)
    print(f"{time.time() - start:.0f}s")
    return code


if __name__ == "__main__":
    sys.exit(main())
