"""EN: what the studio sends to the AI for a Hindi video is byte for byte what it sent before milestone EN, and an
English video's requests carry no Hindi instructions.

tests/snapshots/hindi_requests.json was recorded from the code before EN was built (24 Dec 2026, checkpoint
refs/bhim-checkpoints/pre-english-2026-12-24) with   EN_RECORD=1 pytest tests/test_english_requests.py
Each request is captured where it leaves the studio: llm._generate (every text call: instruction, message, schema),
and the voice-check, narrator, talking-clip and thumbnail prompts built in code. The fake answers are built from the
schema, so the real request-building code runs end to end. No network, no cost.
"""
import json
import os
import re
from pathlib import Path

import pytest
from PIL import Image

from app.ai import gemini, llm, strategist
from app.pipeline import narrator, publish, talking
from app.pipeline import voice as pipeline_voice
from app.studio import dialogue, genres, policy, series, storage

SNAP = Path(__file__).resolve().parent / "snapshots" / "hindi_requests.json"
RECORD = os.environ.get("EN_RECORD") == "1"

# the real functions, taken before the `studio` fixture replaces them with fakes
REAL = {n: getattr(llm, n) for n in ("generate_script", "revise_scenes", "adapt_script", "review_script",
                                     "youtube_metadata", "title_ideas", "suggest_ideas", "plan_shots", "research")}
REAL_PLAN = strategist.plan
REAL_CAST = dialogue.cast
REAL_TAGS = pipeline_voice._spoken_tags


def _answer(schema):
    """The smallest answer of the right shape."""
    kind = (schema or {}).get("type")
    if kind == "object":
        return {k: _answer(v) for k, v in (schema.get("properties") or {}).items()}
    if kind == "array":
        return [_answer(schema.get("items") or {})]
    if "enum" in (schema or {}):
        return schema["enum"][0]
    return {"string": "x", "integer": 1, "number": 1.0, "boolean": False}.get(kind, "x")


class _Resp:
    def __init__(self, text):
        self.text = text
        self.candidates = [type("C", (), {"finish_reason": "STOP", "grounding_metadata": None})()]
        self.prompt_feedback = None


def _text(x):
    if isinstance(x, str):
        return x
    if isinstance(x, list):
        return [_text(p) if isinstance(p, (str, list)) else "<part>" for p in x]
    return "<part>"


SCRIPT = {
    "title_hi": "कुएँ की आवाज़", "title_en": "The Voice in the Well", "slug_en": "voice-in-the-well",
    "style_bible": "Painterly, dark. Always 16:9.",
    "characters": [{"id": "meera", "name": "मीरा", "description_en": "a girl of ten in a red frock", "gender": "female",
                    "age": "child", "personality": "brave, curious"}],
    "scenes": [
        {"id": 1, "narration_hi": "कुएँ के अंदर से किसी ने दस्तक दी। मीरा रुक गई।", "visual_en": "a well at night",
         "characters": ["meera"], "space": "outdoor", "est_seconds": 12, "fact_ids": [],
         "beats": [{"kind": "sfx", "speaker": "", "text_hi": "", "emotion": "", "sound_en": "knock", "volume": 0.8, "pause": 0.5},
                   {"kind": "line", "speaker": "narrator", "text_hi": "कुएँ के अंदर से किसी ने दस्तक दी।", "emotion": "",
                    "sound_en": "", "volume": 0, "pause": 0},
                   {"kind": "line", "speaker": "meera", "text_hi": "कौन है वहाँ?", "emotion": "whispering",
                    "sound_en": "", "volume": 0, "pause": 0}]},
        {"id": 2, "narration_hi": "अगली सुबह कुआँ सूखा था। पर आवाज़ अब भी आती थी।", "visual_en": "a dry well at dawn",
         "characters": [], "space": "outdoor", "est_seconds": 14, "fact_ids": [],
         "beats": [{"kind": "line", "speaker": "narrator", "text_hi": "अगली सुबह कुआँ सूखा था।", "emotion": "",
                    "sound_en": "", "volume": 0, "pause": 0}]},
    ]}
RESEARCH = {"summary_md": "Wells in folklore.", "facts": [{"id": "F1", "claim": "Wells appear in many tales."}],
            "caveats": [], "conflicts": [], "unverified": []}
SETTINGS = {"duration_min": 3, "language_style": "conversational", "audience": "", "genre": "horror"}
HINDI = {"script": SCRIPT, "settings": SETTINGS, "source": "मीरा कुएँ के पास गई।\n\nकुएँ से आवाज़ आई।",
         "line": "कुएँ से आवाज़ आई।", "question": "कौन है वहाँ?", "name": "मीरा", "title": "कुएँ की आवाज़"}


def _english_script() -> dict:
    import copy
    s = copy.deepcopy(SCRIPT)
    s.update(title_hi="The Voice in the Well", title_en="The Voice in the Well")
    s["characters"][0]["name"] = "Meera"
    s["scenes"][0].update(narration_hi="Something knocked from inside the well. Meera froze.")
    s["scenes"][0]["beats"][1]["text_hi"] = "Something knocked from inside the well."
    s["scenes"][0]["beats"][2]["text_hi"] = "Who's there?"
    s["scenes"][1].update(narration_hi="By morning the well was dry. But the voice still came.")
    s["scenes"][1]["beats"][0]["text_hi"] = "By morning the well was dry."
    return s


ENGLISH = {"script": _english_script(), "settings": {**SETTINGS, "language_style": "global_english", "language": "en"},
           "source": "Meera walked to the well.\n\nA voice came from inside.", "line": "A voice came from inside.",
           "question": "Who's there?", "name": "Meera", "title": "The Voice in the Well"}


def capture(monkeypatch, tmp_path, data=None) -> dict:
    data = data or HINDI
    SCRIPT, SETTINGS = data["script"], data["settings"]      # noqa: N806 - the same names as the Hindi run
    sent: dict = {}
    name = {"now": ""}

    def fake_generate(contents, system, effort, **kw):
        sent.setdefault(name["now"], []).append({"system": system, "contents": _text(contents), "effort": effort,
                                                 "schema": kw.get("response_json_schema")})
        schema = kw.get("response_json_schema")
        return _Resp(json.dumps(_answer(schema)) if schema else "research notes")

    monkeypatch.setattr(llm, "_generate", fake_generate)

    def run(label, fn):
        name["now"] = label
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - a flow that stops after its request is still captured
            sent.setdefault(label, []).append({"stopped": type(e).__name__})

    run("generate_script", lambda: REAL["generate_script"]("A well that knocks", 3, SETTINGS["language_style"], "", RESEARCH,
                                                           "notes", genre="horror", channel_brief="CHANNEL BRIEF"))
    run("revise_scenes", lambda: REAL["revise_scenes"](SCRIPT, [1], "make it scarier", genre="horror",
                                                       language_style=SETTINGS["language_style"]))
    run("adapt_script", lambda: REAL["adapt_script"](data["source"], SETTINGS["language_style"],
                                                     genre="horror", notes="n", channel_brief="CHANNEL BRIEF"))
    run("review_script", lambda: REAL["review_script"](SCRIPT, "horror", SETTINGS, RESEARCH, "CHANNEL BRIEF"))
    run("youtube_metadata", lambda: REAL["youtube_metadata"](SCRIPT, ["0:00", "0:12"], RESEARCH, "CHANNEL BRIEF"))
    run("title_ideas", lambda: REAL["title_ideas"](SCRIPT, "CHANNEL BRIEF"))
    run("suggest_ideas", lambda: REAL["suggest_ideas"]("horror", "CHANNEL BRIEF"))
    run("plan_shots", lambda: REAL["plan_shots"](SCRIPT, [
        {"scene_id": 1, "narration_hi": SCRIPT["scenes"][0]["narration_hi"], "visual_en": "a well", "characters": ["meera"],
         "duration_seconds": 12, "n_shots": 2}], "horror", "CHANNEL BRIEF"))
    from app.studio import reservoir
    monkeypatch.setattr(reservoir, "for_research", lambda topic: {"covered": False, "block": "", "sources": []})
    run("research", lambda: REAL["research"]("A well that knocks", 3, ""))
    run("strategist", lambda: REAL_PLAN("A well that knocks", 3, "horror", "n", "CHANNEL BRIEF"))
    run("cast", lambda: REAL_CAST(SCRIPT, "horror", "Kore", only_missing=False))
    run("series_outline", lambda: series.outline("A long tale", 20, 2, "horror", "", "CHANNEL BRIEF"))
    run("topic_check", lambda: policy.check("A well that knocks"))

    # prompts built in code for voice, video and pictures
    sent["narrator_prompt"] = [narrator.prompt_for({"seconds": 6, "words": data["line"], "start": 0.0, "end": 3.2})]
    d = {"script": SCRIPT, "settings": SETTINGS}
    sent["talking_prompt"] = [talking.prompt_for(d, SCRIPT["scenes"][0], {"motion_prompt_en": "she leans in",
                                                                          "people_in_frame": ["meera"]},
                                                 {"speaker": "meera", "beat": 2, "name": data["name"], "words": data["question"],
                                                  "seconds": 4, "start": 0.0, "end": 1.5})]
    heard = []

    class _Models:
        def generate_content(self, **kw):
            heard.append(_text(kw.get("contents")))
            return type("R", (), {"text": json.dumps({"spoken_direction_clips": []})})()

    monkeypatch.setattr(gemini, "client", lambda: type("Cl", (), {"models": _Models()})())
    wav = tmp_path / "line.wav"
    wav.write_bytes(b"RIFF0000WAVE")
    REAL_TAGS("x", [(wav, "whispering")])
    sent["voice_tag_check"] = heard

    drawn = []

    def fake_image(prompt, out, **kw):
        drawn.append(prompt)
        Image.new("RGB", (64, 36)).save(out)

    monkeypatch.setattr(gemini, "image", fake_image)
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: data["title"])
    monkeypatch.setattr(storage, "PROJECTS_DIR", tmp_path)
    storage.create_project("p", {"topic": "t", "settings": dict(SETTINGS), "script": SCRIPT})
    (tmp_path / "p" / "publish").mkdir(parents=True, exist_ok=True)
    base = tmp_path / "p" / "publish" / "thumbnail.jpg"
    Image.new("RGB", (1280, 720)).save(base)
    publish.add_title("p", data["title"], tries=1, base=base, out=tmp_path / "p" / "publish" / "t.jpg", size=(1280, 720))
    monkeypatch.setattr(publish, "image_or_reword", lambda slug, label, ask, raw, **kw: fake_image(ask, raw))
    publish.draw_titled("p", "a well at night", data["title"], tmp_path / "p" / "publish" / "t2.jpg", tries=1)
    sent["thumbnail_prompts"] = drawn
    sent["disclaimer"] = [policy.disclaimer({"settings": SETTINGS, "review": {"flags": ["supernatural"]}})]
    sent["genre_guides"] = [{g: genres.get(g)["script"] for g in sorted(genres.GENRES)}]
    return sent


def test_a_hindi_video_sends_exactly_what_it_sent_before(monkeypatch, tmp_path, studio):
    got = json.loads(json.dumps(capture(monkeypatch, tmp_path), ensure_ascii=False, sort_keys=True))
    if RECORD:
        SNAP.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        pytest.skip("snapshot recorded")
    want = json.loads(SNAP.read_text(encoding="utf-8"))
    assert sorted(got) == sorted(want)
    for key in want:
        assert got[key] == want[key], key


# what may still name Hindi in an English video's requests: examples that are about other languages, on purpose
ALLOWED = ("(Sanskrit, Hindi, Japanese…)", "never in Devanagari", "stop/cancel/रोको", "Sanskrit or Hindi term")
HINDI_WORDS = re.compile(r"Hindi|Devanagari|Hinglish|[\u0900-\u097F]")


def _leftovers(obj) -> list:
    text = json.dumps(obj, ensure_ascii=False)
    for ok in ALLOWED:
        text = text.replace(ok, "")
    return [m.group(0) for m in re.finditer(r".{0,60}(?:Hindi|Devanagari|Hinglish|[\u0900-\u097F]+).{0,40}", text)]


def test_an_english_video_sends_no_hindi_instructions(monkeypatch, tmp_path, studio):
    from app.core import language
    with language.using("en"):
        got = capture(monkeypatch, tmp_path, ENGLISH)
    assert got.keys() == json.loads(SNAP.read_text(encoding="utf-8")).keys()      # the same requests are made
    for key, reqs in got.items():
        if key == "disclaimer":      # a record holding both wordings; what an English video shows is tested in test_english
            continue
        assert _leftovers(reqs) == [], (key, _leftovers(reqs)[:3])
    # and they are really the English instructions, not the Hindi ones with the words removed
    assert got["generate_script"][0]["system"].startswith("You are an expert English YouTube scriptwriter")
    assert "English words of narration" in got["generate_script"][0]["contents"]
    assert got["research"][0]["system"].startswith("You are a meticulous fact-checker researching a topic for an educational English")
