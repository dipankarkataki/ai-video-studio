"""BHIM's agents: a tall picture makes a tall paid clip, and a video for the channel goes to the Video Studio."""
import pytest
from PIL import Image

from app.ai import gemini
from app.bhim import agents, orchestrator, store, tools
from app.core import config


def animate(sid, size, monkeypatch):
    seen = {}
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(gemini, "video", lambda prompt, start, secs, out, **k: (seen.update(k), out.write_bytes(b"x")))
    Image.new("RGB", size).save(store.fdir(sid) / "shot.png")
    got = tools.animate_image_ai.__wrapped__(tools.Ctx(sid=sid, task_id="t", agent="media"), "shot.png", "slow push") \
        if hasattr(tools.animate_image_ai, "__wrapped__") else tools.REGISTRY["animate_image_ai"].fn(
            tools.Ctx(sid=sid, task_id="t", agent="media"), "shot.png", "slow push")
    return seen, got


@pytest.mark.parametrize("size, frame", [((1080, 1920), "9:16"), ((1920, 1080), "16:9"), ((1000, 1000), "16:9")])
def test_a_paid_clip_takes_the_shape_of_its_picture(studio, monkeypatch, size, frame):
    sid = store.new_session("x")["id"]
    seen, got = animate(sid, size, monkeypatch)
    assert seen["aspect"] == frame and got["ok"] and got["result"] == {"frame": frame}


def test_every_video_for_the_channel_goes_to_the_video_studio():
    rule = orchestrator.PLANNER if hasattr(orchestrator, "PLANNER") else open(orchestrator.__file__, encoding="utf-8").read()
    assert "ANY story, drama, episode or YouTube video" in rule and "do NOT plan separate media tasks" in rule
    creator = agents.AGENTS[agents.CREATOR]["role"]
    assert "never by hand" in creator and "Size the work to the output" in creator
    assert "One try, one fix at most" in agents.AGENTS[agents.MEDIA]["role"]
    assert "Match the length to the output" in agents.AGENTS[agents.CONTENT]["role"]
