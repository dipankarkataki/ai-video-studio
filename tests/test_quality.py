"""Free quality measurement and the self-audit of instructions: script lint, per-video metrics, the picture-detail
setting, the reference cap, and the audit that raises a concern when a new version of an instruction made things worse."""
import pytest
import io
from types import SimpleNamespace

from PIL import Image

from app.ai import batch_images, gemini, picture_memory
from app.pipeline import images
from app.studio import advisor, doctor, quality, storage
from app.studio import guidelines as g

SENTS = ["रात के बारह बजे कुएं से खटखट की आवाज़ आई।", "गाँव का हर आदमी सहम गया।", "किसी ने दरवाज़ा नहीं खोला और सुबह तक सन्नाटा रहा।",
         "पुरानी हवेली की खिड़की पर एक परछाईं हिली।", "बूढ़े चौकीदार ने लालटेन उठाई और धीरे से आगे बढ़ा।",
         "ठंडी हवा में नमी की अजीब गंध घुली हुई थी।", "दीवार पर किसी के हाथ के निशान उभर आए थे।",
         "कुएं के पानी में चाँद का अक्स काँप रहा था।", "सीढ़ियों से किसी के उतरने की आहट सुनाई दी।",
         "तभी पीछे से एक धीमी सरसराहट गूँजी।", "उसने पलटकर देखा तो वहाँ कोई नहीं था।",
         "सुबह होते ही सब कुछ पहले जैसा शांत हो गया।"]
GOOD = " ".join(SENTS[:3])


def _scene(i):
    """Four different sentences (about 35 words): a scene that passes every check."""
    return " ".join(SENTS[(4 * i) % 12:(4 * i) % 12 + 4])


def _script(*texts):
    return {"title_hi": "x", "scenes": [{"id": i + 1, "narration_hi": t} for i, t in enumerate(texts)]}


def _kinds(script):
    return {x["kind"] for x in quality.script_lint(script)}


# ---------------------------------------------------------------- free script lint

def test_a_clean_script_passes_and_each_known_mistake_is_found():
    scene = _scene(0)
    assert quality.script_lint(_script(_scene(0), _scene(1), _scene(2))) == []
    assert "weak_opening" in _kinds(_script("दोस्तों आज हम बात करेंगे एक पुरानी कहानी की। " + scene))
    assert "digits_in_speech" in _kinds(_script(scene + " 2025 में यह हुआ।"))
    assert "direction_in_speech" in _kinds(_script(scene + " (धीमी आवाज़ में) चुप रहो।"))
    assert "long_sentence" in _kinds(_script(" ".join(["शब्द"] * 35) + "।"))
    long_scene = " ".join(["बात"] * 140) + "।"
    assert "scene_length" in _kinds(_script(long_scene)) and "scene_length" in _kinds(_script("छोटा।"))
    assert "same_start" in _kinds(_script("वह गया। वह रुका। वह मुड़ा। वह डरा। वह भागा। " + scene))
    assert "latin_in_speech" in _kinds(_script(scene + " यह NASA का काम था।"))
    again = _script(_scene(0), "यह बिलकुल नई बात है। " + SENTS[0] + " " + SENTS[5] + " " + SENTS[6])
    assert "repeated_line" in _kinds(again)
    assert quality.script_lint(None) == [] and quality.script_lint({"scenes": []}) == []


def test_real_failures_are_kept_once_per_draft_and_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(quality, "FAILURES", tmp_path / "evals" / "f.jsonl")
    d = {"slug": "v1", "script_version": 1, "guidelines": {"script.writer": 2},
         "script": _script("दोस्तों आज हम बात करेंगे। " + _scene(0))}
    n = quality.remember_failures(d)
    assert n >= 1 and quality.remember_failures(d) == 0                       # the same draft is kept once
    assert quality.failures()[0]["guidelines"] == {"script.writer": 2}
    assert quality.remember_failures({**d, "script_version": 2}) >= 1          # a new draft is a new example
    monkeypatch.setattr(quality, "MAX_FAILURES", 3)
    quality.remember_failures({**d, "slug": "v2"})
    assert len(quality.failures(100)) <= 3
    assert quality.remember_failures({"slug": "ok", "script": _script(_scene(0), _scene(1))}) == 0


def test_video_metrics_are_counted_from_the_project_itself(studio):
    shots = [{"id": f"1{c}", "image_status": "done", "qa": {"ok": True, **({"auto_fixed": "duplicate person"} if c == "a" else {})}}
             for c in "abcd"]
    d = {"script_version": 3, "review": {"issues": [{"severity": "important"}, {"severity": "info"}]},
         "script": {"scenes": [{"id": 1, "narration_hi": "दोस्तों आज हम बात करेंगे। " + _scene(0), "shots": shots}]}}
    m = quality.metrics(d)
    assert m["pictures"] == 4 and m["redrawn"] == 1 and m["redraw_rate"] == 0.25
    assert m["script_issues"] == 2 and m["script_important"] == 1 and m["drafts"] == 3 and "weak_opening" in m["lint_kinds"]
    assert quality.average([{"x": 1}, {"x": 3}, {"x": None}], "x") == 2.0 and quality.average([], "x") is None


def test_the_advisor_shows_the_free_script_check_with_a_fix_button(studio):
    storage.create_project("lintme", {"stage": "script", "topic": "t", "settings": {}, "script_version": 1,
                                      "script": _script("दोस्तों आज हम बात करेंगे। " + _scene(0), _scene(1))})
    tip = next(t for t in advisor.review(storage.load("lintme")) if t["key"] == "script-lint")
    assert "greeting" in tip["detail"] and tip["action"]["url"].endswith("/script/revise")


# ---------------------------------------------------------------- picture detail and references

def test_the_picture_detail_setting_asks_for_a_sharper_size_only_where_chosen():
    d = {"settings": {"studio": {"IMAGE_DETAIL": "opening"}}, "script": {"scenes": [{"id": 1}, {"id": 2}]}}
    assert images.detail_for(d, {"scene": 1}) == "2K" and images.detail_for(d, {"scene": 2}) == ""
    d["settings"]["studio"]["IMAGE_DETAIL"] = "all"
    assert images.detail_for(d, {"scene": 2}) == "2K"
    d["settings"]["studio"]["IMAGE_DETAIL"] = "standard"
    assert images.detail_for(d, {"scene": 1}) == ""


def test_a_sharper_picture_is_its_own_picture_in_the_memory_and_the_batch_request():
    base = picture_memory.key("m", "p", "16:9", None)
    assert picture_memory.key("m", "p", "16:9", None, "") == base                 # existing memories still match
    assert picture_memory.key("m", "p", "16:9", None, "2K") != base
    assert batch_images._request("p", [], "16:9")["generation_config"]["image_config"] == {"aspect_ratio": "16:9"}
    assert batch_images._request("p", [], "16:9", "2K")["generation_config"]["image_config"] == {"aspect_ratio": "16:9", "image_size": "2K"}


@pytest.mark.fullsize
def test_an_image_size_the_model_rejects_falls_back_to_the_normal_size(tmp_path, monkeypatch):
    png = io.BytesIO()
    Image.new("RGB", (64, 36), (10, 20, 30)).save(png, "PNG")
    part = SimpleNamespace(inline_data=SimpleNamespace(data=png.getvalue()), text=None)
    ok = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])
    seen = []

    class Models:
        def generate_content(self, model, contents, config):
            ic = getattr(config, "image_config", None)
            seen.append(getattr(ic, "image_size", None))
            if ic is not None and ic.image_size:
                raise ValueError("image_size is not supported by this model")
            return ok
    monkeypatch.setattr(gemini, "client", lambda: SimpleNamespace(models=Models()))
    monkeypatch.setattr(gemini, "_retry", lambda fn, **k: fn())
    gemini._draw_image("a quiet street", tmp_path / "o.png", None, "16:9", None, "2K")
    assert seen == ["2K", None] and Image.open(tmp_path / "o.png").size == (1920, 1080)      # tried 2K, then the normal size


def test_no_more_than_four_character_pictures_are_sent_as_references(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "_p", lambda slug: tmp_path)
    names = "abcdef"
    for n in names:
        (tmp_path / f"char-{n}.png").write_bytes(b"x")
    d = {"script": {"style_bible": "S", "characters": [{"id": n, "name": n.upper(), "description_en": "d", "ref_image": f"char-{n}.png"}
                                                        for n in names], "scenes": [{"id": 1, "shots": []}]}}
    refs = images._image_refs(d, "s", {"id": "1a", "people_in_frame": list(names)}, tmp_path / "o.png")
    assert [lab for lab, _ in refs] == ["character:A", "character:B", "character:C", "character:D"]


# ---------------------------------------------------------------- the audit of instructions

def _video(slug, version, redrawn_of_ten, issues):
    shots = [{"id": f"1{i}", "image_status": "done", "qa": {"ok": True, **({"auto_fixed": "x"} if i < redrawn_of_ten else {})}}
             for i in range(10)]
    storage.create_project(slug, {"stage": "images", "topic": slug, "settings": {}, "script_version": 1,
                                  "guidelines": {"shots.planner": version} if version else {},
                                  "review": {"issues": [{"severity": "info"}] * issues},
                                  "script": {"title_hi": slug, "scenes": [{"id": 1, "narration_hi": _scene(0), "shots": shots}]}})


def test_the_audit_raises_a_concern_when_a_new_version_made_videos_worse(studio):
    for i in range(3):
        _video(f"old{i}", 0, 1, 1)                      # built-in text: 10% redrawn
    for i in range(3):
        _video(f"new{i}", 1, 5, 1)                      # version 1: 50% redrawn
    g.set_text("shots.planner", g.get("shots.planner") + "\nA change.", reason="test")
    found = g.audit()
    assert any(x["id"] == "shots.planner" and x["metric"] == "redraw_pct" for x in found)
    c = g.detail("shots.planner")["concerns"][0]
    assert c["by"] == "audit" and "10" in c["concern"] and "50" in c["concern"]
    g.audit()
    assert g.detail("shots.planner")["concerns"][0]["count"] == 1                  # running it again adds nothing
    perf = {p["version"]: p for p in g.performance("shots.planner")}
    assert perf[0]["redraw_pct"] == 10.0 and perf[1]["redraw_pct"] == 50.0 and perf[1]["scripts"] == 3


def test_the_audit_stays_quiet_with_too_little_data(studio):
    for i in range(2):
        _video(f"a{i}", 0, 1, 1)
        _video(f"b{i}", 1, 6, 1)                         # clearly worse, but only two videos on each side
    g.set_text("shots.planner", g.get("shots.planner") + "\nA change.", reason="test")
    assert g.audit() == [] and g.detail("shots.planner")["concerns"] == []


def test_the_audit_stays_quiet_when_the_new_version_is_not_worse(studio):
    for i in range(3):
        _video(f"a{i}", 0, 2, 1)
        _video(f"b{i}", 1, 1, 1)                         # a new version that is better
    g.set_text("shots.planner", g.get("shots.planner") + "\nA change.", reason="test")
    assert g.audit() == []


def test_the_doctor_checks_the_instructions_for_free(studio):
    for i in range(3):
        _video(f"o{i}", 0, 1, 1)
        _video(f"n{i}", 1, 6, 1)
    g.add_concern("script.writer", "The opening rule may not suit kids stories at all.", by="analysis")
    found = doctor.check_instructions([storage.load(f"o{i}") for i in range(3)])
    ids = {f["id"] for f in found}
    assert "instruction-worse-shots.planner-1-redraw_pct" in ids or "instruction-concerns" in ids
    assert all(f["area"] == "quality" and f["fix"] for f in found)
    assert doctor.check_instructions in doctor.CHECKS
