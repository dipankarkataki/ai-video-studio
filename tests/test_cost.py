"""Gemini spend: draw only the pictures the video shows, and use the cheap model where it is enough."""
from app.core import config, costs
from app.pipeline import jobs


def test_stills_one_picture_per_14s(monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", True)
    late = 60.0                                           # after the opening 30 s (which has its own faster pace)
    assert jobs.shots_for(40, {}, start=late)[0] == 3     # was 5 at the 8 s video-clip limit
    assert jobs.shots_for(5, {}, start=late)[0] == 1
    assert jobs.shots_for(40, {"still_seconds": 20}, start=late)[0] == 2
    n, per = jobs.shots_for(70, {"still_seconds": 99}, start=late)   # clamped: no picture longer than 20 s
    assert per <= 20 and n == 4
    at, total = 0.0, 0
    for s in [39] * 34:                                     # a 22-minute part: 34 scenes of ~39 s
        total += jobs.shots_for(s, {}, start=at)[0]
        at += s
    assert total <= 34 * 3 + 5                              # ~100 pictures instead of ~170 (+5 for the opening)


def test_ai_video_keeps_the_8s_clip_limit(monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    n, clip = jobs.shots_for(40, {})
    assert n == 5 and clip == 8


def test_fast_model_priced_lower(monkeypatch, tmp_path):
    monkeypatch.setattr(costs, "DIR", tmp_path)
    monkeypatch.setattr(config, "GEMINI_FAST_MODEL", "flash-x")
    monkeypatch.setattr(config, "GEMINI_TEXT_MODEL", "big-y")
    fast = costs.record("flash-x", 100_000, 10_000)["usd"]
    big = costs.record("big-y", 100_000, 10_000)["usd"]
    assert fast < big / 3


def test_economy_batch_draws_and_falls_back(studio, monkeypatch):
    import io

    from PIL import Image

    from app.ai import batch_images, gemini
    from app.api import approvals, projects
    from app.api.schemas import NewProject
    from app.core import cancel
    from app.pipeline import images
    from app.studio import storage
    slug = projects.create(NewProject(topic="economy", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug); studio.wait(slug)
    approvals.approve_voice(slug); studio.wait(slug)
    storage.update(slug, lambda x: x["settings"].__setitem__("image_mode", "economy"))
    ids = [s["id"] for s in storage.all_shots(storage.load(slug))]
    png = io.BytesIO(); Image.new("RGB", (64, 36), (9, 9, 9)).save(png, "PNG")
    submitted, states = [], iter([{"done": False, "ok": False, "succeeded": 1, "state": "RUNNING"},
                                  {"done": True, "ok": True, "succeeded": len(ids) - 1, "state": "JOB_STATE_SUCCEEDED"}])
    monkeypatch.setattr(batch_images, "submit", lambda items, label: submitted.append(items) or "batches/x1")
    monkeypatch.setattr(batch_images, "status", lambda name: next(states))
    monkeypatch.setattr(batch_images, "results", lambda name: {k: png.getvalue() for k in ids[1:]} | {ids[0]: "error: blocked"})
    monkeypatch.setattr(cancel, "sleep", lambda s: None)
    normal = []
    real = gemini.image
    monkeypatch.setattr(gemini, "image", lambda prompt, out, **k: (normal.append(prompt), real(prompt, out, **k)))
    images.generate_images(slug, ids)
    d = storage.load(slug)
    assert len(submitted[0]) == len(ids) and all(i["refs"] is not None for i in submitted[0])
    assert all(s["image_status"] == "done" for s in storage.all_shots(d)) and "image_batch" not in d
    assert len(normal) == 1                                   # only the missing picture was drawn at full price


def test_attention_model_learns_from_data(monkeypatch):
    from app.studio import attention, trends
    monkeypatch.setattr(trends, "demand", lambda: {"genres": {"horror": {"median_long_minutes": 14}}})
    monkeypatch.setattr(attention, "_scene_rows", lambda g, *a: [])
    monkeypatch.setattr(attention, "_own_videos", lambda g, *a: [])
    m = attention.compute("horror")
    assert m["total_min"] == 14 and m["scene_s"] == 28 and m["evidence"]["confidence"] == "low"   # market + defaults
    own = [{"duration_s": 300, "avg_pct": 55, "avg_view_s": 165, "genre": "horror"} for _ in range(6)] + \
          [{"duration_s": 840, "avg_pct": 20, "avg_view_s": 168, "genre": "horror"} for _ in range(6)]
    monkeypatch.setattr(attention, "_own_videos", lambda g, *a: own)
    m = attention.compute("horror")
    assert 6 < m["total_min"] < 11          # 4-8 min holds ≥30% → pulls 14 min toward 6 (weight 12/17)
    assert any("your videos 4-8" in d["metric"] for d in m["evidence"]["data"])
    sc = [{"video_id": f"v{v}", "duration_s": d, "avg_shot_s": shot, "loss_per_min": loss}
          for v in range(10) for d, shot, loss in ((15, 10, 2.0), (55, 18, 9.0))]
    monkeypatch.setattr(attention, "_scene_rows", lambda g, *a: sc)
    m = attention.compute("horror")
    assert m["scene_s"] < 28 and m["picture_s"] <= 13 and m["evidence"]["confidence"] == "medium"
    assert m["evidence"]["pacing"]["status"] == "measured" and m["evidence"]["length"]["videos"] == 12


def test_switch_from_economy_to_draw_now(studio, monkeypatch):
    from app.ai import batch_images, gemini
    from app.api import approvals, projects
    from app.api.schemas import NewProject
    from app.core import cancel
    from app.pipeline import images
    from app.studio import storage
    slug = projects.create(NewProject(topic="switch", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug); studio.wait(slug)
    approvals.approve_voice(slug); studio.wait(slug)
    storage.update(slug, lambda x: x["settings"].__setitem__("image_mode", "economy"))
    ids = [s["id"] for s in storage.all_shots(storage.load(slug))]
    cancelled = []
    monkeypatch.setattr(batch_images, "submit", lambda items, label: "batches/slow")
    monkeypatch.setattr(batch_images, "status", lambda name: {"done": bool(cancelled), "ok": False, "succeeded": 0,
                                                              "state": "CANCELLED" if cancelled else "RUNNING"})
    monkeypatch.setattr(batch_images, "cancel", lambda name: cancelled.append(name))
    pressed = []

    def sleep(s):                         # the creator presses "Draw now instead" while the batch waits
        if not pressed:
            pressed.append(1)
            assert images.request_draw_now(slug)
    monkeypatch.setattr(cancel, "sleep", sleep)
    drawn = []
    real = gemini.image
    monkeypatch.setattr(gemini, "image", lambda prompt, out, **k: (drawn.append(1), real(prompt, out, **k)))
    images.generate_images(slug, ids)
    d = storage.load(slug)
    assert cancelled == ["batches/slow"] and "image_batch" not in d and d["settings"]["image_mode"] == "now"
    assert len(drawn) == len(ids) and all(s["image_status"] == "done" for s in storage.all_shots(d))
