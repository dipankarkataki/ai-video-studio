"""A vertical video stays vertical everywhere: chat tools, camera moves, the shot planner and wide clips."""
from PIL import Image

from app.ai import gemini, llm
from app.bhim import store, tools
from app.media import ffmpeg as media
from app.media import frame


def ctx():
    return tools.Ctx(sid=store.new_session("x")["id"], task_id="t", agent="media")


def fn(name):
    f = getattr(tools, name)
    return getattr(f, "__wrapped__", None) or getattr(f, "fn", f)


def picture(c, name, size):
    Image.new("RGB", size, (90, 40, 20)).save(c.dir / name)
    return name


def test_a_video_from_tall_pictures_is_tall_and_from_wide_ones_wide(studio):
    for size, want in (((270, 480), False), ((480, 270), True)):
        c = ctx()
        got = fn("images_to_video")(c, [picture(c, "a.png", size)], seconds_per_image=1)
        assert got["ok"] and media.is_wide(c.dir / got["files"][0]) is want


def test_editing_a_tall_picture_keeps_it_tall(studio, monkeypatch):
    seen = {}

    def draw(prompt, out, edit=None, aspect="16:9", **k):
        seen["aspect"] = aspect
        Image.new("RGB", (1600, 900)).save(out)            # the model ignored the shape
    monkeypatch.setattr(gemini, "image", draw)
    c = ctx()
    got = fn("edit_image")(c, picture(c, "tall.png", (1080, 1920)), "add a scar")
    assert seen["aspect"] == "9:16" and not media.is_wide(c.dir / got["files"][0])


def test_a_new_picture_takes_the_video_shape_when_none_is_named(studio, monkeypatch):
    seen = []
    monkeypatch.setattr(gemini, "image", lambda prompt, out, refs=None, aspect="16:9", **k:
                        (seen.append((aspect, prompt)), Image.new("RGB", (8, 8)).save(out)))
    c = ctx()
    fn("generate_image")(c, "a door")                                               # the studio's default: vertical
    fn("generate_image")(c, "a chart", aspect="16:9")                               # named: as asked
    fn("generate_image")(c, "a door again", reference_files=[picture(c, "w.png", (480, 270))])
    assert [a for a, _ in seen] == ["9:16", "16:9", "16:9"]
    assert frame.PICTURE_NOTE in seen[0][1] and frame.PICTURE_NOTE not in seen[1][1]


def test_a_tall_video_tilts_and_zooms_instead_of_panning():
    with frame.use(frame.VERTICAL):
        moves, last = [], None
        for i, scene in enumerate(["a wide village street", "a crowd", "a room", "a market", "a hall", "a road"]):
            last = media.kb_motion("", i, context=scene, previous=last)
            moves.append(last)
        assert not {"left", "right"} & set(moves)
        assert media.kb_motion("", 0, camera="pan_left") == "left"                  # a move the planner chose is kept
    assert media.kb_motion("", 0, context="a wide village street") == "right"       # wide videos are as before


def test_the_shot_planner_is_told_the_frame_is_tall(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: seen.update(system=system) or {"scenes": []})
    script = {"title_en": "t", "style_bible": "s", "characters": []}
    specs = [{"scene_id": 1, "n_shots": 2, "visual_en": "a door", "narration_hi": "दरवाज़ा"}]
    with frame.use(frame.VERTICAL):
        shots = llm.plan_shots(script, specs, "horror")[1]
    assert frame.SCRIPT_NOTE in seen["system"] and "The video is 16:9" not in seen["system"]
    assert shots[1]["camera"] in ("tilt_up", "tilt_down")
    llm.plan_shots(script, specs, "horror")
    assert frame.SCRIPT_NOTE not in seen["system"]


def test_a_wide_clip_is_never_zoomed_into_a_tall_video(studio):
    """At assembly the still is used instead; the clip itself is kept."""
    from app.api.projects import NewProject
    from app.api import projects
    from app.pipeline import jobs
    import importlib
    assembly = importlib.import_module("app.pipeline.assemble")      # the package exports a function of the same name
    from app.studio import storage
    slug = projects.create(NewProject(topic="a door", duration_min=0.5, research=False, orientation="vertical"))["slug"]
    d = studio.to_review(slug)
    sh = storage.all_shots(d)[0]
    clip = storage.clip_file(slug, sh)
    clip.parent.mkdir(exist_ok=True)
    media.run(["-f", "lavfi", "-i", "color=c=red:s=320x180:d=1:r=30", "-pix_fmt", "yuv420p", str(clip)])
    jobs._update_shot(slug, sh["id"], clip=storage.rel(clip, slug), clip_status="done")
    used = []
    real = assembly.media.normalize_clip
    assembly.media.normalize_clip = lambda a, *rest: used.append(a) or real(a, *rest)
    try:
        assembly.assemble(slug, replace=True)
    finally:
        assembly.media.normalize_clip = real
    assert used == [] and clip.exists()
    assert any("its clip is wide" in str(x) for x in storage.load(slug).get("log", []))
