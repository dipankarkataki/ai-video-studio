"""Fixes for what the Studio Doctor raised: a cut-off answer is retried with more room, scripts are planned by scene count
so they stop overshooting the length, an FFmpeg that can burn Hindi subtitles is found by itself, and the coach knows what
was decided on purpose and what only needs waiting."""
import json
from types import SimpleNamespace

import pytest

from app.ai import llm
from app.core import config
from app.studio import selfcheck, youtube

REAL_GENERATE_SCRIPT = llm.generate_script        # the studio fixture replaces it with a stub; one test needs the real one


def _resp(reason, text='{"ok": true}'):
    return SimpleNamespace(candidates=[SimpleNamespace(finish_reason=reason)], text=text)


def test_a_cut_off_answer_is_retried_once_with_more_room_then_reported(monkeypatch):
    asked = []

    def gen(user, system, effort, **kw):
        asked.append(kw["max_output_tokens"])
        return _resp("FinishReason.MAX_TOKENS", "{") if len(asked) == 1 else _resp("STOP")
    monkeypatch.setattr(llm, "_generate", gen)
    assert llm._json("s", "u", {}, max_tokens=24000) == {"ok": True}
    assert asked == [24000, 48000]
    asked.clear()
    monkeypatch.setattr(llm, "_generate", lambda user, system, effort, **kw: (asked.append(kw["max_output_tokens"]), _resp("MAX_TOKENS", "{"))[1])
    with pytest.raises(RuntimeError, match="cut off"):
        llm._json("s", "u", {}, max_tokens=40000)
    assert asked == [40000, 65536]                                     # asked once more, then it says so


def test_the_script_is_planned_by_scenes_so_the_length_lands_near_the_target(monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: (seen.append(user), {})[1])
    REAL_GENERATE_SCRIPT("a haunted well", 10, "conversational", "", None, genre="horror")
    from app.studio import genres
    words = int(10 * genres.get("horror")["wpm"])
    assert f"{max(3, round(words / 55))} scenes of about 55 words" in seen[0]
    assert f"not more than {int(words * 1.15)}" in seen[0]


def test_an_ffmpeg_that_can_burn_subtitles_is_found_by_itself(monkeypatch, tmp_path):
    full = tmp_path / "ffmpeg-full" / "bin" / "ffmpeg"
    full.parent.mkdir(parents=True)
    full.write_text("x")
    monkeypatch.setattr(config.shutil, "which", lambda n: "/usr/bin/ffmpeg" if n == "ffmpeg" else None)
    monkeypatch.setattr(config, "_has_filter", lambda binary, name: binary == str(full))
    monkeypatch.delenv("FFMPEG_BIN", raising=False)
    monkeypatch.setattr(config, "_works", lambda binary: True)
    real_exists = config.Path.exists
    monkeypatch.setattr(config.Path, "exists", lambda self: True if str(self) == "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg" else real_exists(self))
    assert config._pick_ffmpeg() == "/usr/bin/ffmpeg"                  # neither has the filter in this case: keep the normal one
    monkeypatch.setattr(config, "_has_filter", lambda binary, name: binary == "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg")
    assert config._pick_ffmpeg() == "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg"
    monkeypatch.setattr(config, "_has_filter", lambda binary, name: True)
    assert config._pick_ffmpeg() == "/usr/bin/ffmpeg"                  # the normal one already can: nothing changes
    monkeypatch.setattr(config, "_works", lambda binary: binary != "/usr/bin/ffmpeg")     # the normal one is broken (a bad install)
    monkeypatch.setattr(config, "_has_filter", lambda binary, name: False)
    assert config._pick_ffmpeg() == "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg"          # a copy that can't start is never chosen
    monkeypatch.setenv("FFMPEG_BIN", "/custom/ffmpeg")
    assert config._pick_ffmpeg() == "/custom/ffmpeg"


def test_the_coach_knows_what_was_declined_on_purpose_and_what_only_needs_waiting(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(youtube, "DIR", tmp_path / "yt")
    assert youtube.reach_requested_days_ago() is None
    youtube._write("reach-job.json", {"created_at": __import__("time").time() - 86400, "status": 200})
    assert youtube.reach_requested_days_ago() == pytest.approx(1.0, abs=0.1)
    data = selfcheck.facts()["data"]
    assert "comments" in data["declined_by_design"][0].lower() and data["click_through_report"]["arrives_by_itself"]
    assert data["click_through_report"]["requested_days_ago"] == pytest.approx(1.0, abs=0.1)
    assert "declined_by_design" in selfcheck.COACH_SYSTEM and "by hand" in selfcheck.COACH_SYSTEM
    json.dumps(data)                                                    # everything the coach is given can be sent


def test_script_prompt_starts_with_the_fixed_text_and_ends_with_what_changes(monkeypatch):
    """Two scripts for the same channel and genre share a long identical start, so the AI can bill it at the cached price."""
    sent = []
    monkeypatch.setattr(llm, "_json", lambda system, user, *a, **k: (sent.append((system, user)), {})[1])
    for topic, mins, notes in (("a haunted well", 10, ""), ("a lost train in Assam", 6, "keep it gentle")):
        REAL_GENERATE_SCRIPT(topic, mins, "conversational", "", {"facts": [topic]}, notes=notes,
                             genre="horror", channel_brief="CHANNEL BRIEF")
    (s1, u1), (s2, u2) = sent
    assert s1 == s2
    start = 0
    while start < min(len(u1), len(u2)) and u1[start] == u2[start]:
        start += 1
    assert start > 600 and "CHANNEL BRIEF" in u1[:start]        # inside the part both share
    for word in ("a haunted well", "Target length", "VERIFIED RESEARCH"):
        assert u1.index(word) >= start - 20
