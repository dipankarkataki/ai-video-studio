"""The web page's replace-a-finished-video buttons, run for real in Node: Cancel sends and saves nothing."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "static" / "js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def function(name: str, file: str) -> str:
    src = (JS / file).read_text(encoding="utf-8")
    return re.search(rf"^function {name}\(.*?^}}", src, re.M | re.S).group(0)


def line(file: str, start: str) -> str:
    return next(x for x in (JS / file).read_text(encoding="utf-8").splitlines() if x.strip().startswith(start))


def click(handler: str, yes: bool, has_final: bool = True) -> list:
    """What happens, in order, when the button is pressed and the question is answered."""
    code = f"""
const log = [], P = "/api/projects/p";
const data = {{ final: {json.dumps({"video": "publish/v.mp4"} if has_final else None)} }};
const confirm = () => {{ log.push("asked"); return {json.dumps(yes)}; }};
const api = async (m, url) => log.push(m + " " + url);
const act = async (fn) => fn();
const saveSettings = async () => log.push("saved settings");
let press; const on = (sel, fn) => {{ press = fn; }};
{function("remake", "steps.js")}
{handler}
Promise.resolve(press()).then(() => setTimeout(() => console.log(JSON.stringify(log)), 20));
"""
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


BUTTONS = {"#assembleBtn": "assemble", "#useStills": "use-stills"}


@pytest.mark.parametrize("button", BUTTONS)
def test_cancel_changes_nothing(button):
    assert click(line("bind.js", f'on("{button}"'), yes=False) == ["asked"]


@pytest.mark.parametrize("button", BUTTONS)
def test_yes_asks_first_then_replaces(button):
    got = click(line("bind.js", f'on("{button}"'), yes=True)
    saved = ["saved settings"] if button == "#assembleBtn" else []
    assert got == ["asked", *saved, f"POST /api/projects/p/{BUTTONS[button]}?replace=true"]


def test_a_first_video_is_not_asked_about():
    got = click(line("bind.js", 'on("#assembleBtn"'), yes=False, has_final=False)
    assert got == ["saved settings", "POST /api/projects/p/assemble"]


@pytest.mark.parametrize("handler", ["rd.onclick", "rc.onclick"])
def test_rejecting_does_not_say_the_clip_is_deleted(handler):
    src = (JS / "bind.js").read_text(encoding="utf-8")
    question = re.search(rf"{re.escape(handler)} = \(\) => confirm\(`(.*?)`\)\n", src).group(1)
    assert "kept in video/kept" in question and "delete the clip" not in question and "(and its clip)" not in question


def full_video_button(all_done: bool, stage: str, final) -> dict:
    """The Create full video button as the parts page builds it (None = disabled)."""
    src = (JS / "parts.js").read_text(encoding="utf-8")
    block = re.search(r"^  const made = .*?: null;$", src, re.M | re.S).group(0)
    code = f"""
const data = {{ slug: "p", stage: {json.dumps(stage)}, final: {json.dumps(final)} }};
const allDone = {json.dumps(all_done)}, ep = false;
{block}
console.log(JSON.stringify(create));"""
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


def test_the_full_video_button_stays_enabled_when_it_replaces():
    got = full_video_button(True, "parts", {"video": "publish/v.mp4"})
    assert got["url"].endswith("/parts/merge?replace=true") and "replaces your finished" in got["confirm"]


def test_the_full_video_button_asks_and_waits_for_every_part():
    first = full_video_button(True, "parts", None)
    assert first["url"].endswith("/parts/merge") and "paid AI call" in first["confirm"]
    assert full_video_button(False, "parts", None) is None and full_video_button(True, "done", None) is None
