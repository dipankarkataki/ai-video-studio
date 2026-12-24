"""PE2.2: every take is a file of its own, and nothing paid is deleted or written over.

The real gemini.image, gemini.tts and gemini.video run over a fake network (see test_assets). Nothing leaves the computer."""
import ast
import collections
import hashlib
import io
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from PIL import Image

from app.ai import gemini, picture_memory
from app.api import approvals
from app.api.schemas import Rejection
from app.pipeline import jobs, publish, voice
from app.studio import assets, series, storage
from conftest import fake_script
from test_assets import (approve_to_the_end, clip_project, draw, net, old_project, only, project, web)  # noqa: F401
from test_economy import Killed, drawn, google, resume, waiting  # noqa: F401
# ruff: noqa: F811 - the imported names are pytest fixtures

ROOT = Path(__file__).resolve().parent.parent


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def contents(slug, under="") -> dict:
    """{path: hash} of every file in the project (or under one folder)."""
    root = storage.project_dir(slug)
    return {p.relative_to(root).as_posix(): sha(p.read_bytes()) for p in (root / under).rglob("*") if p.is_file()}


def media_hashes(slug) -> set:
    return {h for p, h in contents(slug).items() if p.rsplit(".", 1)[-1] in ("png", "jpg", "wav", "mp4")
            and not p.startswith("work/") and "/." not in p and not p.startswith(".")}


def assert_takes_untouched(slug, before: dict):
    now = contents(slug, "takes")
    assert all(now.get(p) == h for p, h in before.items()), {p for p, h in before.items() if now.get(p) != h}


def assert_consistent(slug):
    """Every record of a finished generation points at a file that holds exactly what was generated."""
    for a in assets.load(slug):
        if a.get("made") and a["operation"]["kind"] != "reuse":
            assert a["file"], a
            data = (storage.project_dir(slug) / a["file"]).read_bytes()
            assert sha(data) in (a.get("take_sha"), a["sha256"]), a


def png(colour) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (32, 18), colour).save(b, "PNG")
    return b.getvalue()


# ------------------------------------------------------------------ pictures

def test_a_redraw_is_a_new_file_and_the_original_stays(studio, net):
    slug = project()
    out = draw(slug)
    first = out.read_bytes()
    before = contents(slug, "takes")
    draw(slug, prompt="an old well at night")
    assert out.read_bytes() != first and len(contents(slug, "takes")) == 2
    assert_takes_untouched(slug, before)
    old, new = assets.load(slug)
    assert old["state"] == "replaced" and old["file"] != new["file"] and old["file"].startswith("takes/images/")
    assert (storage.project_dir(slug) / old["file"]).read_bytes() == first
    assert old["prompt"] == "an old well" and old["model"] and old["settings"] and old["billing"]["status"] == "confirmed"
    assert_consistent(slug)


def test_rejecting_a_picture_deletes_nothing(studio, web, net, monkeypatch, confirms):
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: fake_script()["title_hi"])
    slug = approve_to_the_end(studio, web)
    storage.update(slug, lambda d: d.__setitem__("stage", "review"))          # as after "Re-open for editing"
    takes, had = contents(slug, "takes"), media_hashes(slug)
    approved = [a for a in assets.load(slug) if (a.get("decision") or {}).get("status") == "approved"]
    assert approved
    shot = storage.all_shots(storage.load(slug))[-1]
    approvals.reject_image(slug, shot["id"], Rejection(prompt="something else entirely"))
    studio.wait(slug)
    assert had <= media_hashes(slug) and len(contents(slug, "takes")) > len(takes)
    assert_takes_untouched(slug, takes)
    rejected = [a for a in assets.load(slug) if (a.get("decision") or {}).get("status") == "rejected"]
    assert rejected and all(a["file"] for a in rejected)
    for a in approved:                                    # approved work is still there, whole
        now = only(slug, id=a["id"])
        assert now["file"] and sha((storage.project_dir(slug) / now["file"]).read_bytes()) in (now.get("take_sha"), now["sha256"])
    assert_consistent(slug)


def test_an_older_projects_files_are_preserved_before_they_change(studio, web, net):
    slug = old_project()
    path = storage.project_dir(slug) / "images" / "x.png"
    original = path.read_bytes()
    draw(slug, "x.png")                                            # redrawn over a picture that has no record
    assert original in [p.read_bytes() for p in (storage.project_dir(slug) / "takes").rglob("x-*.png")]
    second = path.read_bytes()
    jobs.delete_rejected(slug, "images/x.png", "picture")
    assert not path.exists() and {sha(original), sha(second)} <= media_hashes(slug)
    assert web.get(f"/api/projects/{slug}").status_code == 200


def test_the_batch_result_gets_a_take_and_your_redraw_keeps_it(studio, google, drawn):
    from app.pipeline import economy
    slug, ids = waiting(studio, google, drawn)
    resume(slug)
    got = [a for a in assets.load(slug) if a["operation"]["kind"] == "batch"]
    assert len(got) == len(ids) and all(a["file"].startswith("takes/") for a in got)
    takes, had = contents(slug, "takes"), media_hashes(slug)
    storage.update(slug, lambda d: d.__setitem__("unchecked_pictures", ids))
    economy.decide(slug, keep=False)
    assert had <= media_hashes(slug)
    assert_takes_untouched(slug, takes)


def test_a_remembered_picture_and_your_upload_replace_nothing(studio, net, tmp_path):
    from app.studio import assistant
    slug = project()
    out = draw(slug)                                                 # "an old well" is now remembered
    draw(slug, prompt="a market")
    market = out.read_bytes()
    draw(slug)                                                       # recalled from memory over the market
    assert out.read_bytes() != market and sha(market) in media_hashes(slug)
    sheet = storage.project_dir(slug) / "images" / "char-asha.png"
    sheet.write_bytes(png((9, 9, 9)))
    Image.new("RGB", (64, 36), (200, 1, 1)).save(tmp_path / "mine.png")
    assistant._to_png(tmp_path / "mine.png", sheet, fit=False)
    assert sha(png((9, 9, 9))) in media_hashes(slug)


def test_the_picture_memory_never_drops_or_writes_over_a_picture(studio, tmp_path):
    for i, colour in enumerate([(1, 2, 3), (4, 5, 6)]):
        (tmp_path / f"{i}.png").write_bytes(png(colour))
        picture_memory.remember("ab" + "c" * 62, tmp_path / f"{i}.png")
    held = lambda: {sha(p.read_bytes()) for p in picture_memory.DIR.rglob("*.png")}      # noqa: E731
    assert held() == {sha(png((1, 2, 3))), sha(png((4, 5, 6)))}
    assert picture_memory.prune(days=-1) >= 0 and len(held()) == 2


@pytest.mark.parametrize("what", ["image", "video"])
def test_approving_a_test_take_keeps_what_the_shot_already_had(studio, what):
    from app.pipeline import clips, images
    slug = old_project()                                             # files made before there were takes
    root = storage.project_dir(slug)
    shot = storage.all_shots(storage.load(slug))[0]
    folder, ext = ("images", "png") if what == "image" else ("video", "mp4")
    dst = storage.image_file(slug, shot) if what == "image" else storage.clip_file(slug, shot)
    test = root / folder / f"{what}-test-01.{ext}"
    for path, data in ((dst, b"the one already there"), (test, b"the test take")):
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    storage.update(slug, lambda d: d.__setitem__("test", {what: {"shot_id": shot["id"], "n": 1, "file": f"{folder}/{test.name}"}}))
    (images.approve_test_image if what == "image" else clips.approve_test_video)(slug)
    assert dst.read_bytes() == b"the test take" and not test.exists()
    assert {sha(b"the one already there"), sha(b"the test take")} <= {sha(p.read_bytes()) for p in (root / "takes").rglob("*") if p.is_file()}


def test_a_batch_result_does_not_write_over_a_file_that_is_there(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    there = storage.image_file(slug, storage.find_shot(storage.load(slug), ids[0]))
    there.parent.mkdir(exist_ok=True)
    there.write_bytes(b"a picture from before")
    resume(slug)
    assert there.read_bytes() != b"a picture from before" and sha(b"a picture from before") in media_hashes(slug)


# ------------------------------------------------------------------ voice

def test_rerecording_keeps_every_earlier_take(studio, web, net, monkeypatch, confirms):
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: fake_script()["title_hi"])
    slug = approve_to_the_end(studio, web)
    storage.update(slug, lambda d: d.__setitem__("stage", "review"))          # as after "Re-open for editing"
    takes, had = contents(slug, "takes"), media_hashes(slug)
    voices = [a for a in assets.load(slug) if a["type"] == "voice"]
    scene = storage.load(slug)["script"]["scenes"][0]["id"]
    approvals.rerecord_scene(slug, scene)
    studio.wait(slug)
    assert had <= media_hashes(slug), "an earlier recording is gone"
    assert_takes_untouched(slug, takes)
    for a in voices:
        now = only(slug, id=a["id"])
        assert now["file"] and now["decision"] == a["decision"] and now["prompt"] == a["prompt"] and now["billing"] == a["billing"]
    again = [a for a in assets.load(slug) if a["type"] == "voice" and a["scene"] == scene]
    assert len({a["file"] for a in again}) == len(again) > len([a for a in voices if a["scene"] == scene])
    assert_consistent(slug)
    approvals.rerecord_all(slug)                                       # every scene at once
    studio.wait(slug)
    assert had <= media_hashes(slug)


def test_recording_all_voices_again_keeps_the_scene_recordings(studio, monkeypatch):
    """A scene mixed from several speakers is written straight to its file, over the recording that was there."""
    slug = old_project()
    storage.update(slug, lambda d: d["script"]["scenes"][0].update(beats=[{}], audio="audio/scene-001.wav"))
    wav = storage.project_dir(slug) / "audio" / "scene-001.wav"
    wav.parent.mkdir(exist_ok=True)
    wav.write_bytes(b"the earlier recording")

    def mixed(slug, d, sc, wav, *a):
        wav.write_bytes(b"a new mix")
        return {"audio_duration": 1.0, "spoken_text": "x", "timeline": [], "sfx_audio": None}
    for name, fake in (("cast_characters", lambda s: None), ("_resolve_sfx", lambda s, i: None), ("_record_beats", mixed)):
        monkeypatch.setattr(voice, name, fake)
    voice.record_voice(slug)                       # every scene, as after going back to the script
    assert wav.read_bytes() == b"a new mix" and sha(b"the earlier recording") in media_hashes(slug)


def test_the_shared_voice_memory_is_not_written_over(studio, net):
    for _ in range(2):
        voice._tts(project(), "पुराना कुआँ", "Kore", storage.project_dir(project()) / "work" / "a.wav", True)
    assert len({sha(p.read_bytes()) for p in voice.SHARED_LINES.rglob("*.wav")}) == 2


# ------------------------------------------------------------------ clips

def test_new_and_rejected_clips_leave_every_clip(studio, net, monkeypatch):
    slug, start = clip_project(net, monkeypatch)
    out = storage.project_dir(slug) / "video" / "c.mp4"
    net.clip = net.clip + b"one"
    gemini.video("push", start, 4, out, shot_id="1a")
    jobs.approve(slug, "final")
    first, takes = out.read_bytes(), contents(slug, "takes")
    jobs.keep_clip(slug, out)
    net.clip = net.clip + b"two"
    gemini.video("pull", start, 4, out, shot_id="1a")
    assert out.read_bytes() != first
    assert_takes_untouched(slug, takes)
    old, new = [a for a in assets.load(slug) if a["type"] == "clip"]
    assert old["file"] != new["file"] and (storage.project_dir(slug) / old["file"]).read_bytes() == first
    assert old["decision"]["status"] == "approved"
    had = media_hashes(slug)
    jobs.delete_rejected(slug, "video/c.mp4", "clip of shot 1a")
    assert had <= media_hashes(slug)
    assert_consistent(slug)


def test_publish_pictures_are_kept_before_they_are_made_over(studio):
    slug = project()
    src, dst = storage.project_dir(slug) / "images" / "a.png", storage.project_dir(slug) / "publish" / "thumbnail.jpg"
    dst.parent.mkdir(exist_ok=True)
    for colour in ((10, 0, 0), (0, 200, 0)):
        src.write_bytes(png(colour))
        had = media_hashes(slug)
        publish._save_jpg(src, dst)
        assert had - {sha(png((10, 0, 0))), sha(png((0, 200, 0)))} <= media_hashes(slug)
    assert len(list((storage.project_dir(slug) / "takes" / "publish").glob("thumbnail-*.jpg"))) == 1


def test_a_series_character_sheet_is_kept_before_a_later_one(studio):
    main_slug = project("series")
    src = storage.project_dir(project("part")) / "images" / "char-a.png"
    for colour in ((1, 1, 1), (2, 2, 2)):
        src.write_bytes(png(colour))
        series.save_asset({"part_of": {"id": main_slug}}, "char-a", src)
    assert {sha(png((1, 1, 1))), sha(png((2, 2, 2)))} <= media_hashes(main_slug)


# ------------------------------------------------------------------ interrupted work

def test_a_generation_cut_off_halfway_leaves_the_working_file_alone(studio, net, monkeypatch):
    slug = project()
    out = draw(slug)
    first = out.read_bytes()

    def half(prompt, target, *a):
        target.write_bytes(b"half a picture")
        raise Killed()
    with monkeypatch.context() as m:
        m.setattr(gemini, "_draw_image", half)
        with pytest.raises(Killed):
            draw(slug, prompt="next")
    assert out.read_bytes() == first
    partial = list((storage.project_dir(slug) / "takes").rglob("incoming-*/*"))
    assert [p.read_bytes() for p in partial] == [b"half a picture"]      # whatever arrived is not thrown away
    assert [a["state"] for a in assets.load(slug)] == ["available", "failed"]
    draw(slug, prompt="next")                                            # and the work can simply be done again
    assert sha(first) in media_hashes(slug)
    assert_consistent(slug)


def test_killed_between_the_take_and_the_working_file(studio, net, monkeypatch):
    slug = project()
    out = draw(slug)
    first = out.read_bytes()

    def die(*a):
        raise Killed()
    with monkeypatch.context() as m:
        m.setattr(assets, "put", die)
        with pytest.raises(Killed):
            draw(slug, prompt="next")
    assert out.read_bytes() == first
    new = assets.load(slug)[-1]
    assert new["state"] == "replaced" and new["file"].startswith("takes/")        # paid for, on disk, on record
    assert_consistent(slug)


def test_if_a_file_cannot_be_preserved_it_is_not_touched(studio, net):
    slug = old_project()
    path = storage.project_dir(slug) / "images" / "x.png"
    original = path.read_bytes()
    (storage.project_dir(slug) / "takes").write_text("in the way")
    for act in (lambda: jobs.delete_rejected(slug, "images/x.png", "picture"), lambda: draw(slug, "x.png"),
                lambda: assets.put(path.parent / "x.png", path) or assets.discard(path)):
        with pytest.raises(OSError):
            act()
        assert path.read_bytes() == original
    assert net.sent == []


# ------------------------------------------------------------------ concurrency

def test_takes_made_at_once_are_all_kept(studio, net):
    """Different files at once (one file at once is refused since PE2.4, see test_pe24)."""
    slug = project()
    errors = []

    def one(i):
        try:
            draw(slug, f"{i}.png", f"take {i}", fresh=True)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=one, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = assets.load(slug)
    assert not errors and len(got) == 12 and len({a["file"] for a in got}) == 12
    assert not list(storage.project_dir(slug).rglob("*.tmp")) and not list(storage.project_dir(slug).rglob("incoming-*"))
    assert_consistent(slug)


def test_two_processes_keeping_one_file_make_one_take(studio):
    slug = project()
    picture = storage.project_dir(slug) / "images" / "x.png"
    picture.write_bytes(png((5, 5, 5)) * 1)
    code = ("import sys\nfrom pathlib import Path\nfrom app.studio import assets, storage\n"
            "storage.PROJECTS_DIR = Path(sys.argv[1])\n"
            "for i in range(40): assets.keep(Path(sys.argv[2]))\n")
    procs = [subprocess.Popen([sys.executable, "-B", "-c", code, str(storage.PROJECTS_DIR), str(picture)], cwd=ROOT) for _ in range(4)]
    assert [p.wait(120) for p in procs] == [0, 0, 0, 0]
    took = list((storage.project_dir(slug) / "takes").rglob("*"))
    assert [p.read_bytes() for p in took if p.is_file()] == [picture.read_bytes()]


# ------------------------------------------------------------------ the Library

def test_the_library_shows_takes_and_will_not_delete_them(studio, web, net):
    slug = project()
    draw(slug)
    take = only(slug, type="picture")["file"]
    listed = [f["path"] for p in web.get("/api/library").json()["projects"] if p["slug"] == slug for f in p["files"]]
    assert take in listed
    for path in (take, "images/../" + take, "Takes" + take[5:]):
        r = web.post("/api/library/delete", json={"items": [{"type": "project", "id": slug, "path": path}]}).json()
        assert not r["deleted"], r        # refused (on a disk that minds case, "Takes/…" is simply not found)
        assert r["refused"][0]["reason"] == "not found" or "kept until the project is deleted" in r["refused"][0]["reason"], r
    assert (storage.project_dir(slug) / take).exists()


# ------------------------------------------------------------------ no new way to lose a file

# Every call in app/ that can delete, move or write over a file. Each has been checked: it preserves first (assets.keep,
# put, move, discard), or works on temporary, rendered, user-managed or bookkeeping files - never on a generated take.
# A new entry fails the test below: route it through app/studio/assets.py, or add it here having checked the same.
REVIEWED = """
ai/batch_images:save_png image-save 1
ai/batch_images:save_png rename 1
ai/batch_images:submit unlink 1
ai/gemini:_draw_image image-save 1
ai/gemini:_omni_video write_bytes 1
ai/gemini:_speak write_bytes 1
ai/gemini:_video write_bytes 2
ai/gemini:_ref_jpeg image-save 1
ai/picture_memory:prune unlink 1
api/bhim:bhim_delete_session rmtree 1
api/bhim:bhim_remove_tool rmtree 1
api/bhim:bhim_zip unlink 1
api/bhim:bhim_upload unlink 1
api/workspace:upload_sound rename 1
api/workspace:upload_sound unlink 2
api/files:download_zip unlink 1
bhim/bridge:ask_bhim copyfile 1
bhim/bridge:import_from_video_project copyfile 1
bhim/factory:retire rename 1
bhim/frontdesk:_new_chat copyfile 1
bhim/sandbox:_run unlink 1
bhim/sandbox:scrub unlink 1
bhim/skillbook:_save rename 1
bhim/store:save rename 1
bhim/tools:_write_manifest rename 1
bhim/tools:create_tool rmtree 1
bhim/tools:create_tool shutil.copy 1
bhim/tools:generate_image image-save 1
bhim/tools:images_to_video copyfile 1
bhim/tools:images_to_video rmtree 1
core/metrics:save rename 1
core/provider_health:failure rename 1
core/remote:_write rename 1
core/remote_setup:_write_private write_bytes 1
core/remote_setup:make_certificates write_bytes 2
core/tasks:_persist rename 1
media/disclaimer:narration os.replace 1
media/disclaimer:narration unlink 1
media/disclaimer:render image-save 1
media/ffmpeg:apply_filter rename 1
media/ffmpeg:change_tempo rename 1
media/score:_make os.replace 1
media/ffmpeg:thumbnail_with_text image-save 1
media/sfx:_listen_and_pick write_bytes 1
media/sfx:_save_index rename 1
media/titlecard:apply rename 1
media/titlecard:preview unlink 1
media/ffmpeg:_render unlink 2
pipeline/assemble:_assemble copyfile 1
pipeline/assemble:_assemble rename 2
pipeline/assemble:keep_previous copy2 1
pipeline/economy:keep_copy copy2 1
pipeline/jobs:delete_rejected rename 1
pipeline/jobs:keep_clip copy2 1
pipeline/publish:_fit_jpg image-save 1
pipeline/publish:_save_jpg image-save 1
pipeline/publish:_social_plain image-save 1
pipeline/publish:_social_plain unlink 1
pipeline/publish:add_title rename 1
pipeline/publish:add_title unlink 3
pipeline/publish:draw_titled rename 1
pipeline/publish:draw_titled unlink 4
pipeline/publish:launch_check unlink 1
pipeline/shorts:make_shorts rename 1
pipeline/voice:_record_beats rmtree 2
pipeline/voice:_record_scene rmtree 2
studio/assets:_add copy2 1
studio/assets:_add os.replace 1
studio/assets:_add unlink 1
studio/assets:_drop_if_empty rmdir 1
studio/assets:discard unlink 1
studio/assets:making unlink 1
studio/assets:put copyfile 1
studio/assets:put os.replace 1
studio/assets:recover_files unlink 2
studio/assets:write os.replace 1
studio/assistant:_to_png image-save 1
studio/assistant:add_upload_file copyfile 1
studio/assistant:save_upload write_bytes 1
studio/backup:make rename 1
studio/backup:make unlink 1
studio/branding:copy_to_default copyfile 1
studio/branding:copy_to_default unlink 1
studio/branding:remove_default unlink 1
studio/branding:save rename 1
studio/branding:save unlink 2
studio/branding:set_aside rename 1
studio/calibration:record_length rename 1
studio/channels:delete rmtree 1
studio/channels:remove_media unlink 1
studio/channels:save_media rename 1
studio/channels:save_media unlink 1
studio/channels:save_media write_bytes 1
studio/characters:_write rename 1
studio/characters:remove rename 1
studio/doctor:_write rename 1
bhim/tools:edit_image image-save 1
studio/storybooks:_write_json rename 1
studio/storybooks:add_book write_bytes 1
studio/storybooks:remove rename 1
studio/media_backup:run copy2 1
studio/media_backup:run rename 1
studio/growth:_write rename 1
studio/growth:link unlink 1
intelligence/planner:_save rename 1
studio/guidelines:_save rename 1
studio/lessons:_load rename 1
studio/lessons:_save rename 1
studio/music:set_info rename 1
studio/playbook:_save rename 1
studio/prefs:_write_file rename 1
studio/references:_save rename 1
studio/references:add rename 1
studio/references:add unlink 1
studio/references:delete shutil.move 1
studio/references:study unlink 1
studio/reservoir:_save write_bytes 1
studio/series:build_complete copyfile 1
studio/series:build_complete copytree 1
studio/series:build_complete rename 1
studio/series:create rmtree 1
studio/speech_check:run rmtree 2
studio/storage:save rename 2
studio/storage:save unlink 2
studio/tracking:startup unlink 1
studio/trash:move shutil.move 1
studio/trash:move_file shutil.move 1
studio/trash:purge rmtree 2
studio/trash:purge_file rmtree 1
studio/trash:restore shutil.move 1
studio/trash:restore unlink 1
studio/trash:restore_file rmtree 1
studio/trash:restore_file shutil.move 1
studio/world:remove rename 1
studio/world:save rename 1
studio/youtube:_write rename 1
studio/youtube:_write unlink 1
studio/youtube:disconnect unlink 2
"""


def destructive_calls() -> collections.Counter:
    def risky(node):
        f = node.func
        if not isinstance(f, ast.Attribute):
            return None
        a, args = f.attr, node.args
        base = f.value.id if isinstance(f.value, ast.Name) else ""
        if a in ("unlink", "rmtree", "rmdir", "copy2", "copyfile", "copytree", "write_bytes"):
            return a
        if a == "rename" or (a == "replace" and len(args) == 1 and not node.keywords):
            return "rename"
        if a in ("replace", "remove", "rename", "move", "copy") and base in ("os", "shutil"):
            return f"{base}.{a}"
        if a == "save" and (any(k.arg == "quality" for k in node.keywords) or (len(args) > 1 and isinstance(args[1], ast.Constant))):
            return "image-save"
        return None

    found: collections.Counter = collections.Counter()

    def walk(node, module, where):
        for child in ast.iter_child_nodes(node):
            inner = child.name if not where and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else where
            if isinstance(child, ast.Call) and (op := risky(child)):
                found[f"{module}:{inner or '-'} {op}"] += 1
            walk(child, module, inner)
    for path in sorted((ROOT / "app").rglob("*.py")):
        walk(ast.parse(path.read_text(encoding="utf-8")), path.relative_to(ROOT / "app").with_suffix("").as_posix(), "")
    return found


def test_no_unreviewed_code_deletes_or_writes_over_files():
    reviewed = collections.Counter({k: int(n) for k, n in (line.rsplit(" ", 1) for line in REVIEWED.strip().splitlines())})
    assert destructive_calls() - reviewed == collections.Counter(), "a new call can delete or replace files"


# The functions that handle generated files must preserve before they act (the list above can't tell that).
PRESERVES = {"pipeline/publish": ["_save_jpg", "_fit_jpg", "_social_plain", "add_title", "draw_titled"], "studio/assistant": ["_to_png"],
             "pipeline/economy": ["_collect", "decide"], "pipeline/jobs": ["delete_rejected"], "pipeline/voice": ["_record_scene"]}


@pytest.mark.parametrize("module", sorted(PRESERVES))
def test_functions_that_replace_generated_files_preserve_them_first(module):
    tree = ast.parse((ROOT / "app" / f"{module}.py").read_text(encoding="utf-8"))
    for name in PRESERVES[module]:
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
        assert any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name)
                   and c.func.value.id == "assets" and c.func.attr in ("keep", "put", "write", "discard") for c in ast.walk(fn)), name
