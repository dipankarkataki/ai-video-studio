"""Playbook memory: repeats named by the growth analysis are retired (reversibly), never the creator's own rules."""
from app.studio import playbook


def test_consolidate_retires_repeats_and_keeps_rules(studio):
    keep = playbook.add("ch", "hook", "Open at 0:00 inside the threat with a sound cue", confidence=0.6, source="youtube")
    rep = playbook.add("ch", "hook", "Begin every script mid-danger, a sudden noise in the very first second",
                       confidence=0.7, source="youtube")
    rule = playbook.add("ch", "hook", "My rule: no greetings in the opening", source="creator")
    other = playbook.add(None, "visuals", "No readable writing in pictures", source="youtube")
    n = playbook.consolidate("ch", [{"keep": keep["id"], "retire": [rep["id"], rule["id"], "nope"]},
                                    {"keep": "missing", "retire": [other["id"]]}])
    assert n == 1                                              # only the true repeat; the rule and unknown ids stay
    live = {x["id"]: x for x in playbook.active("ch", 50)}
    assert rep["id"] not in live and rule["id"] in live and other["id"] in live
    assert live[keep["id"]]["confidence"] >= 0.7               # the kept wording inherits the repeat's strength
    playbook.update("ch", rep["id"], active=True)              # switched back on by the creator: it returns
    assert rep["id"] in {x["id"] for x in playbook.active("ch", 50)}
