"""The studio talks to the creator in English (Hinglish only to quote Hindi content); videos stay Hindi."""
import re
from pathlib import Path

from app.ai import english, strategist
from app.bhim import orchestrator
from app.studio import growth, ideas, selfcheck, trends

ROOT = Path(__file__).resolve().parents[1]


def test_every_creator_facing_agent_writes_english():
    assert english.RULE in strategist.system() and english.RULE in orchestrator.bhim_system()
    assert "clear English" in growth.ANALYST_SYSTEM and "English" in ideas.DIVE_SYSTEM
    assert "English" in selfcheck.COACH_SYSTEM and "English" in Path(trends.__file__).read_text()
    assert "title_hinglish" in ideas.CAND_SCHEMA["properties"]["ideas"]["items"]["properties"]


def test_interface_labels_are_english():
    allowed = ("placeholder", "।", "text_hi.slice", "नमस्ते, मैं")   # sample video content, sentence splitting
    for f in (ROOT / "static" / "js").glob("*.js"):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"[ऀ-ॿ]", line) and not any(a in line for a in allowed):
                raise AssertionError(f"Hindi label in {f.name}:{n}: {line.strip()[:80]}")
