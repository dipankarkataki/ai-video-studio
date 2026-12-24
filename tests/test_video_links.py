"""M1: a video's learning data is tied to the right project, and nothing paid or destructive happens by itself."""
import os
import stat

import pytest

from app import db
from app.ai import llm
from app.studio import attention, channels, growth, storage, warehouse, youtube


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two channel profiles, each on its own YouTube channel, and finished videos that belong to them."""
    monkeypatch.setattr(youtube, "DIR", tmp_path / "_yt")
    monkeypatch.setattr(growth, "DIR", tmp_path / "_growth")
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    monkeypatch.setattr(storage, "PROJECTS_DIR", tmp_path / "_projects")
    for d in (channels.DIR, storage.PROJECTS_DIR):
        d.mkdir()
    a, b = channels.save({"name": "Alpha"})["id"], channels.save({"name": "Beta"})["id"]
    for cid, acc in ((a, "UCa"), (b, "UCb")):
        youtube._write(f"accounts/{acc}.json", {"refresh_token": "r", "channel_id": acc, "title": acc})
        channels.set_youtube(cid, acc)
    monkeypatch.setattr(youtube, "connected", lambda: True)
    return a, b


def _project(slug, cid=None, title="The same title", **extra):
    storage.create_project(slug, {"topic": title, "stage": "done", "approvals": {}, "job": {"state": "idle"},
                                  "settings": {"channel_id": cid, "genre": "horror"},
                                  "script": {"title_hi": title, "scenes": [{"id": 1, "scene_duration": 60, "narration_hi": "x"}]},
                                  "final": {"duration": 60, "video": "publish/v.mp4"}, **extra})


def _sync(account, *videos):
    with youtube.use(account):
        youtube._write(youtube._data_name(), {"channel": {"id": account, "title": account}, "videos": [
            {"id": v, "title": "The same title", "published": "2026-01-01", "duration": 60, "short": False,
             "a": {"avg_pct": 40.0}, "retention": [[i / 10, 1 - i / 20, 0.5] for i in range(1, 11)]} for v in videos]})


def test_each_channel_sees_only_its_own_projects(world):
    a, b = world
    _project("mine", a)
    _project("theirs", b)
    _project("nobody")
    assert {p["slug"]: p["channel_id"] for p in storage.list_projects()} == {"mine": a, "theirs": b, "nobody": None}
    _sync("UCa", "v1")
    with growth.scope(a):
        assert [s["slug"] for s in growth.link_suggestions()] == ["mine"]       # the same title elsewhere is not offered
        assert growth.report_card()["finished_videos"] == 1
    assert not any(storage.load(s).get("youtube_id") for s in ("mine", "theirs", "nobody"))


def test_saved_links_count_only_on_the_profiles_own_channel(world):
    a, b = world
    _project("right", a, youtube_id="v1")
    _project("wrong", b, youtube_id="v1x")
    _sync("UCa", "v1", "v1x")
    _sync("UCb")
    with growth.scope(a):
        assert growth.link_projects() == {"v1": "right"}
    with growth.scope(b):
        assert growth.link_projects() == {}
    assert storage.load("wrong")["youtube_id"] == "v1x"                          # reported by absence, never rewritten
    _project("copy", a, youtube_id="v1")
    with growth.scope(a):
        assert growth.link_projects() == {}                                      # two claims: link neither


def test_episode_parts_are_included_and_joined_parts_are_not(world):
    a, _ = world
    for name, mode in (("eps", "episodes"), ("one", "one")):
        storage.create_project(name, {"topic": name, "kind": "series", "stage": "parts", "settings": {"channel_id": a},
                                      "series": {"publish_as": mode, "parts": [], "n": 2}})
    _project("episode-part", a, part_of={"id": "eps", "k": 1, "n": 2}, youtube_id="v1")
    _project("joined-part", a, title="Another", part_of={"id": "one", "k": 1, "n": 2})
    _sync("UCa", "v1", "v2")
    with growth.scope(a):
        assert growth.link_projects() == {"v1": "episode-part"}
        assert growth.link_suggestions() == []


def test_removing_a_link_clears_only_what_came_from_it(world, monkeypatch):
    a, _ = world
    upload = {"long": {"video_id": "v1", "channel": "UCa"}}
    _project("p", a, youtube_id="v1", uploads=upload)
    _sync("UCa", "v1")
    sql = []
    monkeypatch.setattr(db, "enabled", lambda: True)
    monkeypatch.setattr(db, "execute", lambda q, p=None: sql.append((q, p)))
    growth.link("p", None)
    assert [p for _, p in sql] == [("v1", "p"), ("v1", "p")]
    assert sql[0][0].startswith("DELETE FROM scene_retention WHERE video_id") and sql[1][0].startswith("UPDATE yt_videos")
    assert not any(t in q for q, _ in sql for t in ("yt_retention", "yt_video_stats", "DELETE FROM yt_videos", "DELETE FROM scenes "))
    d = storage.load("p")
    assert d["youtube_id"] is None and d["uploads"] == upload and d["youtube_rejected"] == ["v1"]
    with youtube.use("UCa"):
        assert youtube.data()["videos"][0]["retention"]
    with growth.scope(a):
        assert growth.link_suggestions() == []                                   # not offered again
    growth.link("p", "v1")
    assert storage.load("p")["youtube_rejected"] == []


def test_a_video_can_belong_to_one_project_and_reviews_never_run_alone(world, monkeypatch):
    a, _ = world
    _project("p", a, youtube_id="v1")
    _project("q", a)
    _sync("UCa", "v1")
    with pytest.raises(ValueError):
        growth.link("q", "v1")
    asked = []
    monkeypatch.setattr(llm, "_json", lambda system, *x, **k: (asked.append(system), {"lessons": [], "duplicates": [], "next_videos": [], "fixes": []})[1])
    monkeypatch.setattr(growth, "scout", lambda g: [])
    with growth.scope(a):
        growth.analyze()
        assert not any("retention analyst" in s for s in asked) and len(growth.due_reviews()) == 1
        assert growth.run_reviews(0) == "0 of 0 videos reviewed"


def test_only_the_review_button_and_horizon_tracker_can_start_a_review():
    root = growth.__file__.rsplit("/", 2)[0]
    callers = []
    for folder, _, files in os.walk(root):
        for f in (x for x in files if x.endswith(".py")):
            text = open(os.path.join(folder, f), encoding="utf-8").read()
            callers += [f"{f}:{name}" for name in ("postmortem(", "run_reviews(") if name in text.replace("def " + name, "")]
    assert sorted(callers) == ["grow.py:run_reviews(", "growth.py:postmortem(", "horizons.py:postmortem("]


def test_a_video_changed_after_upload_is_not_mapped_to_scenes(world):
    a, _ = world
    _project("p", a, youtube_id="v1", final={"duration": 600, "video": "publish/v.mp4"})
    _sync("UCa", "v1")
    with youtube.use("UCa"):
        assert growth.scene_drops(youtube.data()["videos"][0], storage.load("p")) == []


def test_a_failed_report_is_shown_and_files_are_private(world, monkeypatch):
    def fake(progress=None):
        youtube._safe("retention abcdefghijk", lambda: 1 / 0, [])
        youtube._safe("retention lmnopqrstuv", lambda: 1 / 0, [])
        return {"synced_at": 5, "videos": [], "channel": {}}
    monkeypatch.setattr(youtube, "_sync", fake)
    with youtube.use("UCa"):
        youtube.sync()
        st = youtube.status()
        assert st["problems"] == [{"report": "retention", "why": "division by zero", "videos": 2}] and st["not_collected"]
        f = youtube.DIR / youtube._data_name()
        assert stat.S_IMODE(f.stat().st_mode) == 0o600 and stat.S_IMODE(youtube.DIR.stat().st_mode) == 0o700
        monkeypatch.setattr(youtube, "_sync", lambda p=None: (_ for _ in ()).throw(RuntimeError("sign-in expired")))
        with pytest.raises(RuntimeError):
            youtube.sync()
        assert youtube.status()["last_error"]["why"] == "sign-in expired" and youtube.status()["synced_at"] == 5


def test_an_unchanged_attention_model_adds_no_history(world, monkeypatch):
    rows = []
    monkeypatch.setattr(db, "enabled", lambda: True)
    monkeypatch.setattr(db, "executemany", lambda q, r: rows.extend(r))
    monkeypatch.setattr(attention, "_own_videos", lambda g, *a: [])
    monkeypatch.setattr(attention, "_scene_rows", lambda g, *a: [])
    monkeypatch.setattr(db, "query", lambda q, p=None: [])
    first = attention.model(save=True)
    n = len(rows)
    assert n == len(first)
    monkeypatch.setattr(db, "query", lambda q, p=None: [
        {**{k: m[k] for k in ("total_min", "scene_s", "picture_s", "beat_s", "own_videos", "scenes_measured", "evidence")},
         "genre": g, "confidence": m["evidence"]["confidence"]} for g, m in first.items()])
    attention.model(save=True)
    assert len(rows) == n


def test_backfill_writes_only_what_a_link_adds(world, monkeypatch):
    a, _ = world
    _project("p", a, youtube_id="v1")
    _sync("UCa", "v1")
    sql = []
    monkeypatch.setattr(db, "enabled", lambda: True)
    monkeypatch.setattr(db, "executemany", lambda q, r: sql.append((q, list(r))))
    with growth.scope(a):
        assert warehouse.backfill_links() == {"linked": 1, "scene_rows": 1}
    assert [q.split()[0:3] for q, _ in sql] == [["UPDATE", "yt_videos", "SET"], ["INSERT", "INTO", "scene_retention"]]
    assert sql[0][1] == [("p", "horror", "v1")]


def test_the_review_button_is_a_paid_action_from_a_phone_too():
    from app.core import remote
    assert remote.classify("POST", "/api/grow/reviews") == "spend"
