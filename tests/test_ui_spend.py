"""PE1.4: the spending screens' own JavaScript, run in Node with a stand-in page: the approval card, the New video
amount, uncertain charges and the cost estimate. Declining a question sends nothing; filling a box approves nothing."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "static" / "js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

PAGE = """
const log = [], els = {}, answer = { yes: true };
const el = (sel) => els[sel] ??= { value: "", innerHTML: "", dataset: {}, list: [], querySelectorAll(q) { return this.list[q] || []; } };
const $ = (sel) => el(sel);
const confirm = (q) => { log.push(["asked", q]); return answer.yes; };
const toast = (t) => log.push(["toast", t]);
const refresh = () => {};
const renderSpendPage = () => {};
let reply = {};
const api = async (method, url, body) => { log.push(["sent", method, url, body ?? null]); return reply; };
let current = "p", data = {};
const tick = () => new Promise((r) => setTimeout(r, 0));
"""


def run(script: str):
    core = (JS / "core.js").read_text(encoding="utf-8")
    helpers = "\n".join(re.search(rf"^const {n} = .*$", core, re.M).group(0) for n in ("esc", "money"))
    files = "\n".join((JS / f).read_text(encoding="utf-8") for f in ("approval.js", "estimate.js"))
    code = f"{PAGE}\n{helpers}\n{files}\n(async () => {{\n{script}\n}})();"
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def sent(log):
    return [x[1:] for x in log if x[0] == "sent"]


def status(**over):
    return {"video": "p", "enforced": True, "approved_usd": None, "counted": 2.0, "charged": 2.0, "uncertain": 0,
            "remaining": None, "likely": 3.0, "maximum": 9.0, "history": [],
            "suggested": {"total": 6.5, "likely_total": 5.0, "maximum_total": 11.0, "largest_hold": 1.0,
                          "above_maximum": False}, **over}


def card(steps: str, yes: bool = True, **over):
    return run(f"""answer.yes = {json.dumps(yes)};
const s = {json.dumps(status(**over))};
bindApprovalForm(s, "p");
{steps}
await tick();
console.log(JSON.stringify({{ log, box: el("#approveAmount").value, html: approvalHtml(s) }}));""")


# ------------------------------------------------------------------ the approval card

def test_filling_in_the_suggestion_approves_nothing():
    got = card('el("#useSuggested").onclick();')
    assert got["box"] == 6.5 and got["log"] == []


@pytest.mark.parametrize("yes", [False, True])
def test_approving_asks_first_and_declining_sends_nothing(yes):
    got = card('el("#approveAmount").value = "7"; el("#approveSpend").onclick();', yes=yes)
    assert got["log"][0][0] == "asked" and "$7.00" in got["log"][0][1]
    assert sent(got["log"]) == ([["POST", "/api/projects/p/budget", {"max_usd": 7, "confirm": True}]] if yes else [])


@pytest.mark.parametrize("typed", ["", "-1", "abc"])
def test_no_usable_amount_asks_and_sends_nothing(typed):
    got = card(f'el("#approveAmount").value = {json.dumps(typed)}; el("#approveSpend").onclick();')
    assert got["log"] == [["toast", "Enter an amount first"]]


def test_an_amount_under_what_is_counted_says_nothing_more_will_run():
    got = card('el("#approveAmount").value = "1"; el("#approveSpend").onclick();', yes=False)
    assert "no further paid step will run" in got["log"][0][1]


@pytest.mark.parametrize("yes", [False, True])
def test_cancelling_an_approval_asks_first(yes):
    got = card('el("#cancelSpend").onclick();', yes=yes, approved_usd=8.0, remaining=6.0)
    assert got["log"][0][0] == "asked"
    assert sent(got["log"]) == ([["POST", "/api/projects/p/budget", {"max_usd": None, "confirm": True}]] if yes else [])


def test_the_card_says_when_it_stops_nothing_and_when_it_covers_all_parts():
    off = card("", enforced=False)["html"]
    assert "is off, so this amount stops nothing yet" in off and 'id="cancelSpend"' not in off
    part = card("", video="main", uncertain=0.5, approved_usd=8.0, remaining=6.0)["html"]
    assert "covers the whole long video" in re.sub(r"<[^>]+>", "", part).replace("cover the", "covers the")
    assert "uncertain" in part and 'id="cancelSpend"' in part


# ------------------------------------------------------------------ the New video page

def new_video(typed: str, yes: bool):
    return run(f"""answer.yes = {json.dumps(yes)};
el("#newApprove").value = {json.dumps(typed)};
const r = newVideoApproval();
console.log(JSON.stringify({{ r, log }}));""")


def test_a_new_video_with_no_amount_is_not_asked_about_and_approves_nothing():
    got = new_video("", True)
    assert got["r"] == {"ok": True, "value": None} and got["log"] == []


@pytest.mark.parametrize("yes", [False, True])
def test_a_new_video_amount_needs_your_yes(yes):
    got = new_video("12", yes)
    assert got["r"] == {"ok": yes, "value": 12} and got["log"][0][0] == "asked"


def test_the_new_video_estimate_only_reads_and_use_suggested_only_fills():
    estimate = {"remaining": [1, 2, 3], "parts": 2, "first_step": ["Research", [0, 0.1, 0.2]], "outline": True,
                "planning": 0.05, "suggested": status()["suggested"]}
    got = run(f"""reply = {json.dumps(estimate)};
newVideoEstimate(3, "educational", false);
await new Promise((r) => setTimeout(r, 400));
el("#newUse").onclick();
console.log(JSON.stringify({{ log, box: el("#newApprove").value, html: el("#newEstimate").innerHTML }}));""")
    assert [s[0] for s in sent(got["log"])] == ["GET"] and got["box"] == 6.5
    assert "2 parts" in got["html"] and "after the paid outline" in got["html"] and not [x for x in got["log"] if x[0] == "asked"]


# ------------------------------------------------------------------ uncertain charges

ROWS = [{"id": "h1", "at": 1, "usd": 0.4, "project": "<img src=x>", "step": "voice", "model": "m", "why_not": ""},
        {"id": "b1", "at": 1, "usd": 1.0, "project": "p", "step": "images", "model": "m",
         "why_not": "This batch is still waiting"}]


def uncertain(press: str, yes: bool = True, typed: str = ""):
    return run(f"""answer.yes = {json.dumps(yes)};
reply = {json.dumps(ROWS)};
const none = {{ dataset: {{ none: "0" }} }}, charged = {{ dataset: {{ charged: "0" }} }};
el("#uncertain").list = {{ "[data-none]": [none], "[data-charged]": [charged] }};
await renderUncertain();
el("#billed-0").value = {json.dumps(typed)};
{press}
await tick();
console.log(JSON.stringify({{ log, html: el("#uncertain").innerHTML }}));""")


def writes(got):
    return [s for s in sent(got["log"]) if s[0] == "POST"]


def test_listing_uncertain_charges_writes_nothing_and_escapes_names():
    got = uncertain("")
    assert writes(got) == [] and "<img src=x>" not in got["html"] and "&lt;img src=x&gt;" in got["html"]
    assert got["html"].count("data-none=") == 1 and "This batch is still waiting" in got["html"]


@pytest.mark.parametrize("yes", [False, True])
@pytest.mark.parametrize("press,typed,usd", [("none.onclick();", "", 0), ("charged.onclick();", "0.25", 0.25)])
def test_recording_a_charge_needs_your_yes(yes, press, typed, usd):
    got = uncertain(press, yes=yes, typed=typed)
    assert [x for x in got["log"] if x[0] == "asked"]
    assert writes(got) == ([["POST", "/api/uncertain/h1/reconcile", {"charged_usd": usd, "confirm": True}]] if yes else [])


def test_a_charged_amount_must_be_filled_in():
    got = uncertain("charged.onclick();")
    assert writes(got) == [] and ["toast", "Enter the amount Google charged"] in got["log"]


# ------------------------------------------------------------------ the cost estimate

def test_opening_the_estimate_only_reads():
    e = {"rough": True, "remaining": [1, 2, 3], "parts": [], "stages": [{"label": "<b>Voice</b>", "cost": [0.01, 0.02, 0.03]}],
         "spent": {"charged": 1.5, "uncertain": 0.2}, "projected_total": [2, 3, 4], "from_scratch": [3, 4, 5],
         "limits": {"month": {"budget": 510, "counted": 12, "verdict": "fits"}, "job_limit": 25, "note": "n",
                    "steps": [{"label": "Clips", "verdict": "pauses", "expected": 30, "maximum": 40,
                               "largest_hold": 1, "clips_before_pause": 44}]},
         "units": {}, "scenes": [], "assumptions": ["a"], "excluded": ["x"]}
    got = run(f"""reply = {json.dumps(e)};
el("#estimate").open = true;
bindEstimate();
await tick();
console.log(JSON.stringify({{ log, html: el("#estimateBody").innerHTML }}));""")
    assert sent(got["log"]) == [["GET", "/api/projects/p/estimate", None]]
    html = got["html"]
    assert "Rough" in html and "&lt;b&gt;Voice&lt;/b&gt;" in html and "about 44 clip(s)" in html and "uncertain" in html
