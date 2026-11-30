"""A long video has one channel: chosen on the whole video or on any part, it applies to all of them.
The channel's intro/ending go on the complete video once, never inside each part."""
from app.ai import llm
from app.api import projects
from app.api.schemas import NewProject, Settings
from app.studio import channels, storage

from test_series import SCRIPT, adapt


def test_channel_on_a_part_applies_to_the_whole_long_video(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    channels.DIR.mkdir()
    monkeypatch.setattr(llm, "adapt_script", adapt)
    ch = channels.save({"name": "Gyan"})
    (channels.DIR / ch["id"] / "intro.mp4").write_bytes(b"x")

    main = projects.create(NewProject(topic="राजा की कहानी", script_text=SCRIPT, genre="devotional", parts_mode="one"))["slug"]
    p1 = storage.load(main)["series"]["parts"][0]["slug"]
    studio.wait(p1)

    projects.update_settings(p1, Settings(channel_id=ch["id"]))          # chosen on the part page
    m, d1 = storage.load(main)["settings"], storage.load(p1)["settings"]
    assert m["channel_id"] == d1["channel_id"] == ch["id"]
    assert m["intro_mode"] == "channel"                                  # once, on the complete video
    assert d1["intro_mode"] == "none" and d1["outro_mode"] == "none"     # never inside a part

    projects.update_settings(main, Settings(channel_id=""))             # removed on the whole-video page
    assert storage.load(p1)["settings"]["channel_id"] is None
    assert storage.load(main)["settings"]["intro_mode"] == "default"


def test_channel_on_a_normal_video_is_unchanged(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    channels.DIR.mkdir()
    ch = channels.save({"name": "Gyan"})
    (channels.DIR / ch["id"] / "intro.mp4").write_bytes(b"x")
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    s = projects.update_settings(slug, Settings(channel_id=ch["id"]))
    assert s["channel_id"] == ch["id"] and s["intro_mode"] == "channel"


def test_channel_on_episodes_gives_every_part_its_intro(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    channels.DIR.mkdir()
    monkeypatch.setattr(llm, "adapt_script", adapt)
    ch = channels.save({"name": "Gyan"})
    (channels.DIR / ch["id"] / "intro.mp4").write_bytes(b"x")
    main = projects.create(NewProject(topic="राजा की कहानी", script_text=SCRIPT, genre="devotional"))["slug"]
    p1 = storage.load(main)["series"]["parts"][0]["slug"]
    studio.wait(p1)
    projects.update_settings(main, Settings(channel_id=ch["id"]))
    assert storage.load(p1)["settings"]["intro_mode"] == "channel"        # an episode is its own video
