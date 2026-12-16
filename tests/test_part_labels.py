"""A video released in parts always says which part it is, and never names the wrong one."""
import pytest

from app.studio import part_labels, storage


@pytest.fixture
def parts(monkeypatch):
    series = {"publish_as": "episodes"}
    monkeypatch.setattr(storage, "load", lambda slug: {"series": series})
    return series


def _video(k, *lines, n=2):
    return {"part_of": {"id": "main", "k": k, "n": n}, "script": {"title_hi": "झील का राज़ | Horror Story", "scenes": [
        {"id": i, "narration_hi": t} for i, t in enumerate(lines, 1)]}}


def test_every_part_gets_its_number_in_the_title_once(parts):
    d = _video(2, "x")
    assert part_labels.title(d, "झील का राज़ | Horror Story") == "झील का राज़ | Horror Story | भाग 2"
    assert part_labels.title(d, "झील का राज़ | भाग 1") == "झील का राज़ | भाग 2"
    assert part_labels.title(d, "झील का राज़ - एपिसोड 1") == "झील का राज़ | भाग 2"
    assert len(part_labels.title(d, "अ" * 150)) <= 100
    assert part_labels.title({}, "झील") == "झील"


def test_joined_parts_are_left_alone(parts):
    parts["publish_as"] = "one"
    d = _video(2, "जानने के लिए देखिए दूसरा एपिसोड।")
    assert part_labels.info(d) is None and not part_labels.problem(d) and part_labels.title(d, "झील") == "झील"


@pytest.mark.parametrize("k, line, ok", [
    (2, "जानने के लिए देखिए चंद्रताल की पुकार का दूसरा एपिसोड।", False),    # the real mistake
    (2, "अगले भाग 3 में देखिए।", False),                                      # there is no part 3
    (1, "जानने के लिए देखिए दूसरा एपिसोड।", True),
    (2, "पिछले भाग में आरव झील पर गया था।", True),
    (2, "पहले भाग में आपने देखा था।", True),
    (2, "यह इस कहानी का भाग दो है।", True),
    (2, "वह डरकर भाग गया और दो लोग देखते रहे।", True),
])
def test_a_line_naming_the_wrong_part_is_found(parts, k, line, ok):
    assert bool(part_labels.problem(_video(k, "शुरुआत।", line))) is not ok


def test_only_the_closing_line_is_added_so_a_removed_opening_line_stays_removed(parts):
    first, second = _video(1, "झील शांत थी।"), _video(2, "झील शांत थी।")
    assert part_labels.apply(first, first["script"], 140) == ["आगे की कहानी देखिए भाग दो में।"]
    assert part_labels.apply(second, second["script"], 140) == []
    assert second["script"]["scenes"][0]["narration_hi"] == "झील शांत थी।"      # nothing about the part is put back
    for d in (first, second):
        assert not part_labels.apply(d, d["script"], 140) and not part_labels.problem(d)      # added once, and correct
        assert d["script"]["title_hi"].endswith(f"भाग {d['part_of']['k']}")


def test_autopilot_and_approval_stop_on_a_wrong_part_line(parts, monkeypatch):
    from app.api import autopilot
    monkeypatch.setattr(autopilot.prefs, "budget", lambda: 0)
    d = {**_video(2, "जानने के लिए देखिए दूसरा एपिसोड।"), "stage": "script"}
    assert "part 2 of 2" in autopilot.blocker(d)


def test_a_script_that_already_teases_the_next_part_gets_no_second_teaser(studio, monkeypatch):
    monkeypatch.setattr(part_labels, "info", lambda d: (1, 3))
    script = {"title_hi": "क", "scenes": [{"id": 1, "narration_hi": "कहानी शुरू।"},
                                           {"id": 2, "narration_hi": "अगले भाग में रुद्राक्ष का रहस्य। सब्सक्राइब करें।"}]}
    assert part_labels.apply({}, script, 140) == []
