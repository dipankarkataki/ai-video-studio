"""The video assembly guideline: it is in the Guidelines catalog, the storyboard planner reads its camera language and sets a camera for
every shot, and the editor performs those moves with ease-in and ease-out."""
import pytest

from app.ai import llm
from app.media import ffmpeg as media
from app.pipeline import images
from app.studio import assembly_guide as ag
from app.studio import guidelines as g


def test_the_assembly_guideline_is_in_the_catalog_with_both_parts():
    e = g.CATALOG["assembly.director"]
    assert e.area == "craft" and g.get("assembly.director") == ag.ASSEMBLY_GUIDE and g.version("assembly.director") == 0
    assert "=== PART A" in ag.ASSEMBLY_GUIDE and "=== PART B" in ag.ASSEMBLY_GUIDE
    assert set(e.required) == {"=== PART A", "=== PART B"}                 # the split between the planner's part and the reference stays
    for must in ("GOLDEN RULE", "narration controls the picture", "CLASSIFY EVERY SCENE", "SAFE FRAME", "CONTINUITY", "MANDATORY RULES",
                 "TRANSITIONS", "AUDIO MIXING", "QUALITY CHECK", "not a slideshow"):
        assert must.lower() in ag.ASSEMBLY_GUIDE.lower(), must


def test_every_scene_type_and_transition_of_the_pasted_guideline_is_covered():
    t = ag.ASSEMBLY_GUIDE.lower()
    for scene in ("establishing", "character introduction", "conversation", "emotional", "suspense", "horror", "action", "historical",
                  "spiritual", "investigation", "transitional", "revelation"):
        assert scene in t, scene
    for tr in ("cross dissolve", "fade to black", "fade through white", "match cut", "whip pan", "film burn", "blur", "fog"):
        assert tr in t, tr
    for fx in ("fog and mist", "smoke", "fire and candlelight", "rain", "dust and particles", "light rays", "film grain"):
        assert fx in t, fx
    for tech in ("2.5d parallax", "rack focus", "dutch angle", "handheld", "macro", "orbit"):
        assert tech in t, tech


def test_the_planner_reads_part_a_only_and_every_camera_the_editor_can_perform_is_in_it():
    part = ag.planner_part(ag.ASSEMBLY_GUIDE)
    assert "PART A" in part and "PART B" not in part and "B3." not in part
    for cam in ag.CAMERAS:
        assert cam in part, cam
    assert len(part.split()) < 2200                                              # one stable prompt prefix, not the whole document


def test_techniques_the_editor_cannot_do_are_marked_not_available_so_nobody_assumes_them():
    t = ag.ASSEMBLY_GUIDE
    assert "Not available yet: 2.5D parallax" in t and "Not available yet: match cut" in t
    assert "Not available yet: animated fog" in t


def test_the_shots_schema_asks_for_a_camera_from_exactly_the_editors_moves():
    props = llm.SHOTS_SCHEMA["properties"]["scenes"]["items"]["properties"]["shots"]["items"]
    assert props["properties"]["camera"]["enum"] == list(ag.CAMERAS) and "camera" in props["required"]
    assert set(media.CAMERA_MOVE) == set(ag.CAMERAS)                            # nothing the planner may ask for is unknown to the editor


def test_plan_shots_sends_the_camera_language_and_gives_every_shot_a_camera(monkeypatch):
    seen = {}

    def fake(system, user, schema, **k):
        seen["system"] = system
        return {"scenes": [{"scene_id": 1, "ledger": None, "shots": [
            {"image_prompt_en": "wide temple", "motion_prompt_en": "slow tilt up", "camera": "tilt_up", "narration_part": "x"}]}]}
    monkeypatch.setattr(llm, "_json", fake)
    spec = {"scene_id": 1, "narration_hi": "x", "visual_en": "v", "characters": [], "duration_seconds": 10, "n_shots": 3}
    out = llm.plan_shots({"characters": [], "title_en": "t", "style_bible": "s"}, [spec], genre="horror")[1]
    assert "A3. THE CAMERA LANGUAGE" in seen["system"] and "PART B" not in seen["system"] and "storyboard artist" in seen["system"]
    cams = [s["camera"] for s in out]
    assert cams[0] == "tilt_up" and len(out) == 3 and all(c in ag.CAMERAS for c in cams)
    assert cams[1] != cams[2] or cams[1] in ("pan_left", "pan_right")           # padded shots get a camera of their own, not a copy


def test_an_amended_part_b_never_changes_the_planners_prompt():
    amended = ag.ASSEMBLY_GUIDE.replace("B7. AUDIO MIXING", "B7. AUDIO MIXING (reworded)")
    assert ag.planner_part(amended) == ag.planner_part(ag.ASSEMBLY_GUIDE)


def test_the_camera_the_planner_chose_wins_then_the_motion_words_then_what_the_picture_shows():
    km = media.kb_motion
    assert km("slow pan left", 0, camera="tilt_up") == "up"                     # an explicit camera field first
    assert [km("", 0, camera=c) for c in ag.CAMERAS] == ["in", "out", "left", "right", "up", "down", "static"]
    assert km("the camera tilts down over the hall", 1) == "down" and km("crane up to reveal the temple", 1) == "up"
    assert km("locked-off shot, no camera movement", 1) == "static" and km("slow push-in", 1) == "in"
    assert km("", 0, context="Wide shot of the ancient temple at dawn") == "up"          # a temple calls for a tilt up
    assert km("", 0, context="Extreme close-up of her tearful eyes") == "in"
    assert km("", 0, context="A wide establishing shot of the village street") == "right"
    assert km("", 0, context="A wide establishing shot of the village street", previous="right") == "left"   # directions alternate
    assert km("", 2) == media.KEN_BURNS[2]                                      # nothing to go on: the old rotation, as before
    assert km("", 0, previous="in") != "in" and km("", 3, context="plain room", previous="left") != "left"   # never the same move twice by accident


def _vf(monkeypatch, tmp_path, move, amount=0.1):
    """The -vf filter string that still_to_clip would give ffmpeg for this move (ffmpeg itself is not run)."""
    seen = []
    monkeypatch.setattr(media, "run", lambda cmd, cwd=None: seen.append(cmd))
    media.still_to_clip(tmp_path / "a.png", 2.0, tmp_path / f"{move}.mp4", motion=move, amount=amount)
    return seen[0][seen[0].index("-vf") + 1]


def test_every_move_eases_in_and_out_and_a_tilt_really_tilts(monkeypatch, tmp_path):
    for mv in ("in", "out", "left", "right", "up", "down", "static"):
        assert "(3-2*" in _vf(monkeypatch, tmp_path, mv), mv                     # smoothstep: ease-in and ease-out, never linear
    assert "y='(ih-ih/zoom)*(1-" in _vf(monkeypatch, tmp_path, "up")             # the view rises
    assert "y='(ih-ih/zoom)*(" in _vf(monkeypatch, tmp_path, "down") and "*(1-" not in _vf(monkeypatch, tmp_path, "down").split("y='")[1].split("'")[0]


def test_a_static_shot_still_breathes_so_it_is_never_a_frozen_frame(monkeypatch, tmp_path):
    assert "z='1+0.02*" in _vf(monkeypatch, tmp_path, "static", 0.12)                                               # at most a 2 percent drift: almost completely still


def test_the_editor_really_renders_the_new_moves(tmp_path):
    """Real ffmpeg: a tilt and a static shot come out at the planned length."""
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    from PIL import Image
    Image.new("RGB", (1920, 1080), (40, 60, 90)).save(tmp_path / "a.png")
    for mv in ("up", "down", "static"):
        out = tmp_path / f"{mv}.mp4"
        media.still_to_clip(tmp_path / "a.png", 1.0, out, motion=mv, amount=0.1)
        assert abs(media.duration(out) - 1.0) < 0.1


def test_the_planners_camera_is_kept_on_the_shot_and_only_when_it_is_a_real_move():
    script = {"characters": []}
    assert images.framing_fields({"camera": "tilt_up"}, script)["camera"] == "tilt_up"
    assert images.framing_fields({"camera": "orbit"}, script)["camera"] is None            # something the editor cannot do is not kept
    assert images.framing_fields({}, script)["camera"] is None


def test_editing_a_shots_motion_words_drops_the_old_camera_choice(studio):
    from app.pipeline.jobs import _update_shot
    from app.studio import storage
    storage.create_project("cam", {"slug": "cam", "topic": "t", "stage": "images", "settings": {},
                                   "script": {"title_en": "T", "characters": [], "scenes": [{"id": 1, "shots": [
                                       {"id": "1a", "camera": "push_in", "motion_prompt_en": "slow push-in"}]}]}})
    _update_shot("cam", "1a", image_status="done")
    assert storage.find_shot(storage.load("cam"), "1a")["camera"] == "push_in"             # other updates leave it alone
    _update_shot("cam", "1a", motion_prompt_en="pan left across the street")
    assert storage.find_shot(storage.load("cam"), "1a")["camera"] is None                  # new words decide the move


def test_the_cinematic_motion_amounts_stay_gentle():
    from app.studio import genres
    kb = [genres.get(gid)["kb"] for gid in genres.GENRES] if hasattr(genres, "GENRES") else []
    assert not kb or max(kb) <= 0.16 and min(kb) >= 0.05                      # a slow zoom of 5-16 percent at most (the fast genre is the top)
