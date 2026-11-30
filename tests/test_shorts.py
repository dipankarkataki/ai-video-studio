"""Shorts are cut from the finished video: vertical 9:16, timed like the long video, sound from the final mix."""
from app.api import projects
from app.api.schemas import NewProject
from app.media import ffmpeg as media
from app.pipeline import shorts
from app.studio import storage

from conftest import project_dir


def test_make_a_vertical_short(studio, monkeypatch):
    slug = projects.create(NewProject(topic="उल्लू", duration_min=0.5, research=False))["slug"]
    studio.to_review(slug)
    d = studio.finish(slug)
    ids = [s["id"] for s in d["script"]["scenes"]]
    monkeypatch.setattr(shorts, "pick", lambda d, n=3: [{"scenes": ids[:2], "title_hi": "उल्लू का राज़", "why": "hook"}])
    shorts.make_shorts(slug)
    s = storage.load(slug)["final"]["shorts"][0]
    f = project_dir(slug) / s["file"].split("?")[0]
    info = media.probe(f)
    v = next(x for x in info["streams"] if x["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920)
    assert any(x["codec_type"] == "audio" for x in info["streams"])
    assert abs(float(info["format"]["duration"]) - s["seconds"]) < 0.6
