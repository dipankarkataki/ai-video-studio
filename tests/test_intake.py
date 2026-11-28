"""BHIM separates a creator's script into what is spoken and what is an instruction for the studio."""
from app.ai import intake, llm
from app.api import projects
from app.api.schemas import NewProject
from app.studio import dialogue, storage

SCRIPT = """दृश्य 1: पुरानी हवेली
[Background: slow eerie music]
Visual: an old haveli at night, fog everywhere
उस रात हवा बहुत तेज़ चल रही थी (pause) और दरवाज़ा चरमराया।
SFX: door creak
Note: keep this part very scary
"कौन है वहाँ?" गौरव ने पूछा।
कृत्रिम बुद्धि (Artificial Intelligence) आज हर जगह है।
(यह बात सच थी)
Make the whole video dark and slow, use a female narrator."""


def test_rules_catch_obvious_notes_without_ai():
    r = intake.understand(SCRIPT, use_ai=False)
    spoken = r["spoken"]
    for gone in ("Background", "Visual:", "SFX:", "Note:", "(pause)", "दृश्य 1"):
        assert gone not in spoken, gone
    for kept in ("उस रात हवा बहुत तेज़ चल रही थी", "और दरवाज़ा चरमराया।", "कौन है वहाँ?", "(Artificial Intelligence)",
                 "(यह बात सच थी)"):
        assert kept in spoken, kept
    assert r["headings"] == ["दृश्य 1: पुरानी हवेली"]
    assert "⟦direction: (pause)⟧" in r["text"] and not r["ai"]
    assert intake.understand("भाग 2 में हमने देखा कि राजा लौट आया।", use_ai=False)["spoken"].startswith("भाग 2")


def test_ai_labels_are_applied_but_never_rewrite(monkeypatch):
    lines = SCRIPT.split("\n")
    last = len(lines)
    monkeypatch.setattr(intake, "_ai_labels", lambda ls: {
        last - 1: {"n": last, "kind": "global"},
        3: {"n": 4, "kind": "mixed", "cut": ["NOT IN THE LINE"]},          # invented text → ignored, nothing lost
        6: {"n": 7, "kind": "mixed", "cut": ["\"कौन है वहाँ?\" गौरव ने पूछा।"]},  # the whole line → never cut
    })
    r = intake.understand(SCRIPT)
    assert r["ai"] and r["global"] == [lines[-1]] and "female narrator" not in r["spoken"]
    assert "और दरवाज़ा चरमराया।" in r["spoken"] and "गौरव ने पूछा" in r["spoken"]


def test_fallback_narration_and_voice_guard_never_speak_directions(monkeypatch):
    def fake_json(system, user, schema, **k):
        if "set up the production" in system:
            return {"title_hi": "हवेली", "title_en": "Haveli", "slug_en": "haveli", "style_bible": "dark", "characters": []}
        if "VISUAL" in system.upper() and "numbered" in system:
            return {"items": []}
        return {"scenes": []}       # a model that returns nothing → the exact-text fallback
    monkeypatch.setattr(llm, "_json", fake_json)
    text = intake.understand(SCRIPT, use_ai=False)["text"]
    out = llm.adapt_script(text, "conversational", genre="horror")
    said = " ".join(b["text_hi"] for sc in out["scenes"] for b in sc["beats"])
    assert "⟦" not in said and "SFX" not in said and "दरवाज़ा चरमराया" in said
    assert out["source_check"]["words_kept"] == 1.0
    beats = dialogue.clean([{"kind": "line", "text_hi": "वह आया [slow music] ⟦direction: x⟧ {cut} और रुका"}], [])
    assert beats[0]["text_hi"] == "वह आया और रुका"


def test_own_script_project_passes_through_bhim(studio, monkeypatch):
    seen = {}

    def fake_adapt(source, style, genre="", notes="", **k):
        seen.update(source=source, notes=notes)
        return {"title_hi": "हवेली", "title_en": "Haveli", "slug_en": "haveli", "style_bible": "dark", "characters": [],
                "scenes": [{"beats": [{"kind": "line", "speaker": "narrator", "text_hi": intake.strip_marks(source)[:80],
                                       "emotion": ""}], "visual_en": "haveli", "space": "none", "characters": [],
                            "est_seconds": 3, "fact_ids": []}], "source_check": {"words_kept": 1.0, "parts": []}}
    monkeypatch.setattr(llm, "adapt_script", fake_adapt)
    lines = SCRIPT.split("\n")
    monkeypatch.setattr(intake, "_ai_labels", lambda ls: {len(lines) - 1: {"n": len(lines), "kind": "global"}})
    slug = projects.create(NewProject(topic="हवेली", script_text=SCRIPT, genre="horror"))["slug"]
    d = studio.wait(slug)
    assert "⟦direction: SFX: door creak⟧" in seen["source"]
    assert "female narrator" in seen["notes"] and "female narrator" in d["settings"]["notes"]
    it = d["script_intake"]
    assert it["global"] and any("door creak" in x["text"] for x in it["directions"]) and it["headings"]
    assert (storage.project_dir(slug) / "script" / "source-understood.json").exists()
