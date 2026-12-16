"""Changing an instruction on evidence (T27): propose, try it on the evaluation questions, then you decide.

A proposal is stored beside the instruction and changes nothing. Testing it asks the fixed question with the text in
use and again with the proposed text (two paid AI calls, only on your click) and counts what each answer got wrong.
Only Approve saves it, as a new version with the results written into the history.
"""
import time
import uuid

from app.studio import channels
from app.core import costs
from app.intelligence import calibration, evaluate
from app.studio import guidelines


def _evidence(gid: str, given: str, cid) -> str:
    if given.strip() or gid != "script.reviewer":
        return given.strip()
    got = calibration.report(cid, calibration.shape_to_show(cid, channels.orientation(cid)))
    return f"typical miss {got['typical_miss']:+} points over {got['videos']} videos" if got["videos"] else ""


def propose(gid: str, text: str, why: str, evidence: str = "", cid=None) -> dict:
    """Keep a proposed text. ValueError if it could not be used anyway. Free."""
    clean = guidelines.check_text(gid, text)
    if clean == guidelines.get(gid):
        raise ValueError("That is the text already in use.")
    if not why.strip():
        raise ValueError("Say why you want this change.")
    item = {"id": uuid.uuid4().hex[:8], "at": time.time(), "text": clean, "why": " ".join(why.split())[:400],
            "evidence": _evidence(gid, evidence, cid)[:600], "base_version": guidelines.version(gid), "status": "open",
            "testable": gid in evaluate.EXERCISES, "results": None}
    guidelines.put_proposal(gid, item)
    return item


def _find(gid: str, pid: str) -> dict:
    item = next((p for p in guidelines.proposals(gid) if p["id"] == pid and p["status"] == "open"), None)
    if not item:
        raise KeyError(pid)
    return dict(item)


def _ask(kind: str) -> list:
    costs.project.set("other")
    costs.step.set("eval")
    return evaluate.problems(kind, evaluate.ASK[kind](), evaluate.case_of(kind))


def test(gid: str, pid: str) -> dict:
    """Before and after on the instruction's evaluation question (two paid calls)."""
    item = _find(gid, pid)
    kind = evaluate.EXERCISES.get(gid)
    if not kind:
        raise ValueError("There is no evaluation question for this instruction: judge it yourself.")
    before = _ask(kind)
    with guidelines.trying(gid, item["text"]):
        after = _ask(kind)
    item["results"] = {"at": time.time(), "version": guidelines.version(gid), "before": before, "after": after}
    guidelines.put_proposal(gid, item)
    return item


def approve(gid: str, pid: str, confirm: bool = False) -> dict:
    """Your decision: the proposal becomes a new version. Refused if the instruction changed since it was written."""
    item = _find(gid, pid)
    if guidelines.version(gid) != item["base_version"]:
        raise RuntimeError("The instruction changed after this was proposed. Dismiss it and propose again.")
    got = item.get("results")
    tried = f"; problems on the test question {len(got['before'])} before, {len(got['after'])} after" if got else "; not tested"
    saved = guidelines.set_text(gid, item["text"], by="you", reason=item["why"], evidence=item["evidence"] + tried, confirm=confirm)
    guidelines.put_proposal(gid, {**item, "status": "approved", "version": saved["v"]})
    return saved


def dismiss(gid: str, pid: str) -> None:
    guidelines.put_proposal(gid, {**_find(gid, pid), "status": "dismissed"})
