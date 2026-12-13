"""Narrator + character dialogue: beats, casting, timeline, recast, sound-effect credits."""
from app.ai import llm
from app.api import editing, projects
from app.api.schemas import NewProject
from app.media import sfx
from app.pipeline import script as pscript
from app.studio import dialogue

from conftest import ff, project_dir

BEATS = [
    {"kind": "line", "speaker": "narrator", "text_hi": "आधी रात थी। अचानक बिजली कड़की।", "emotion": "mysterious",
     "sound_en": "", "volume": 0, "pause": 0},
    {"kind": "sfx", "speaker": "", "text_hi": "", "emotion": "", "sound_en": "close thunder crack", "volume": 0.9,
     "pause": 1.2},
    {"kind": "line", "speaker": "ravan", "text_hi": "कौन है वहाँ? सामने आओ!", "emotion": "menacing", "sound_en": "",
     "volume": 0, "pause": 0},
    {"kind": "line", "speaker": "chhotu", "text_hi": "मैं… मैं छोटू हूँ।", "emotion": "scared", "sound_en": "",
     "volume": 0, "pause": 0},
    {"kind": "line", "speaker": "unknown_guy", "text_hi": "यह किसका बोल है?", "emotion": "angry", "sound_en": "",
     "volume": 0, "pause": 0},
]


def script(**k):
    return {"title_hi": "रात", "title_en": "Night", "slug_en": "night", "style_bible": "x",
            "characters": [
                {"id": "ravan", "name": "रावण", "description_en": "demon king", "gender": "male", "age": "adult",
                 "personality": "arrogant"},
                {"id": "chhotu", "name": "छोटू", "description_en": "small boy", "gender": "male", "age": "child",
                 "personality": "timid"}],
            "scenes": [{"beats": BEATS, "visual_en": "dark palace", "characters": ["ravan", "chhotu"],
                        "est_seconds": 10, "fact_ids": []},
                       {"beats": [{"kind": "line", "speaker": "narrator", "text_hi": "सुबह हुई।", "emotion": "",
                                   "sound_en": "", "volume": 0, "pause": 0}],
                        "visual_en": "sunrise", "characters": [], "est_seconds": 3, "fact_ids": []}]}


def picks(script, genre, narrator, only_missing=True):
    p = {"ravan": {"voice": "Charon", "why": "deep"}, "chhotu": {"voice": "Leda", "why": "bright"}}
    have = {c["id"] for c in script["characters"] if c.get("voice")}
    return {k: v for k, v in p.items() if not (only_missing and k in have)}


def test_dialogue_video(studio, monkeypatch, tmp_path, confirms):
    thunder = tmp_path / "thunder.wav"
    ff("-f", "lavfi", "-i", "anoisesrc=d=1.5", "-ar", "48000", str(thunder))
    monkeypatch.setattr(llm, "generate_script", script)
    monkeypatch.setattr(dialogue, "cast", picks)
    monkeypatch.setattr(sfx, "resolve_many", lambda descs, log=print: {d: (
        {"path": str(thunder), "licence": "CC BY 4.0", "source": "Wikimedia Commons", "title": "Thunder",
         "credit": '"Thunder" by Someone (CC BY 4.0)'} if "thunder" in d else None) for d in descs})

    slug = projects.create(NewProject(topic="night", duration_min=0.5, research=False, genre="fantasy"))["slug"]
    d = studio.wait(slug)
    beats = d["script"]["scenes"][0]["beats"]
    assert beats[-1]["speaker"] == "narrator"          # unknown speaker → narrator
    assert beats[-1]["emotion"] == ""                  # not an allowed emotion → dropped
    assert "## दृश्य 1" in pscript.script_markdown(d["script"], None)

    d = studio.to_review(slug)
    assert {c["id"]: c["voice"] for c in d["script"]["characters"]} == {"ravan": "Charon", "chhotu": "Leda"}
    assert {v for v, _ in studio.tts_calls} >= {"Charon", "Leda"}
    sc = d["script"]["scenes"][0]
    assert [e["kind"] for e in sc["timeline"]].count("sfx") == 1 and sc.get("sfx_audio")
    srt = (project_dir(slug) / d["final"]["srt"].split("?")[0]).read_text()
    assert srt.count("-->") >= 4

    studio.tts_calls.clear()
    r = editing.edit_character(slug, "chhotu", editing.CharacterEdit(voice="Puck", rerecord=True))
    d = studio.wait(slug)
    used = {v for v, _ in studio.tts_calls}
    assert r["scenes"] == [1] and "Puck" in used and "Leda" not in used  # chhotu now speaks with Puck
    assert d["final"].get("stale")

    editing.assemble(slug, replace=True)
    studio.wait(slug)
    d = studio.finish(slug)
    assert d["stage"] == "done"
    assert "Sound effects" in d["final"]["youtube"]["full_description"]
