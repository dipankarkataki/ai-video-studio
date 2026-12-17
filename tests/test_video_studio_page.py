"""The Video Studio page: videos being made, where they came from, and the link BHIM gives the moment one starts."""
from app.api.projects import NewProject
from app.api import projects, workspace
from app.bhim import orchestrator, store
from app.studio import overview, storage


def make(studio, **kw):
    return projects.create(NewProject(topic="a story", duration_min=0.5, research=False, **kw))["slug"]


def test_a_video_started_by_bhim_is_listed_with_its_chat_and_gets_a_link_at_once(studio, monkeypatch):
    sid = store.new_session("Doosra Chehra")["id"]
    said = []
    monkeypatch.setattr(orchestrator, "_say", lambda s, t, **k: said.append((t, k.get("links"))))
    ctx = type("Ctx", (), {"sid": sid, "task_id": "t1", "agent": "creator", "path": lambda self, p: p})()
    monkeypatch.setattr(store, "get_task", lambda d, tid: {})
    got = orchestrator.ORCH.start_video_project(ctx, {"topic": "Doosra Chehra", "duration_min": 1, "research": False})
    slug = got["result"]["project"]
    assert got["result"]["link"] == f"/#p/{slug}"                       # opens inside the page; no full reload
    assert said and said[0][1] == [f"/#p/{slug}"]                       # the chat has the link before the video is done
    assert storage.load(slug)["origin"] == {"chat": sid}
    studio.wait(slug)
    storage.update(slug, lambda d: d.__setitem__("job", {"state": "running", "name": "Script", "done": 1, "total": 2}))
    mine = [v for v in workspace.video_studio_page()["videos"] if v["slug"] == slug]
    assert len(mine) == 1 and mine[0]["status"] == "running" and mine[0]["chat"]["id"] == sid and mine[0]["progress"] == 0.5


def test_the_page_orders_by_what_needs_you_and_names_the_chat():
    cards = [
        {"slug": "a", "topic": "A", "title_hi": "", "stage": "script", "job": {"state": "error"}, "queue": [], "attention": None,
         "updated": 1, "origin": None},
        {"slug": "b", "topic": "B", "title_hi": "", "stage": "research", "job": {"state": "running", "name": "Research",
         "done": 1, "total": 4}, "queue": [], "attention": None, "updated": 2, "origin": {"chat": "c1"}},
        {"slug": "c", "topic": "C", "title_hi": "", "stage": "script", "job": {}, "queue": [],
         "attention": {"kind": "approve", "text": "Script ready", "action": {"label": "Open", "open": "c"}}, "updated": 3,
         "origin": None},
        {"slug": "d", "topic": "D", "title_hi": "", "stage": "done", "job": {}, "queue": [], "attention": None, "updated": 4,
         "origin": None},
    ]
    chats = [{"id": "c1", "title": "Doosra Chehra", "state": "running"}, {"id": "c2", "title": "Other", "state": "idle"}]
    page = overview.video_studio(cards, chats)
    assert [v["slug"] for v in page["videos"]] == ["b", "c", "a"]       # making, waiting on you, stopped; the finished one is absent
    assert page["videos"][0]["chat"] == {"id": "c1", "title": "Doosra Chehra", "busy": True}
    assert page["videos"][0]["progress"] == 0.25 and page["videos"][1]["chat"] is None
    assert page["count"]["running"] == 1 and page["count"]["waiting"] == 1 and page["count"]["failed"] == 1
    assert page["bhim"] == [{"id": "c1", "title": "Doosra Chehra", "state": "running"}]


def test_a_video_made_on_the_new_video_page_is_listed_without_a_chat(studio):
    slug = make(studio)
    studio.wait(slug)
    cards = overview.cards()
    assert next(c for c in cards if c["slug"] == slug)["origin"] is None


def test_a_video_built_inside_a_chat_is_shown_but_its_loose_clips_are_not(studio):
    sid = store.new_session("Doosra Chehra")["id"]
    for name in ("episode_1.mp4", "clip_01.mp4", "_check.mp4", "shot.png"):
        path = store.fdir(sid) / name
        path.write_bytes(b"x")
        store.register_file(sid, path, "media", "made")
    store.update(sid, lambda d: d["files"].append({"name": "gone.mp4", "path": "gone.mp4", "kind": "video", "by": "media"}))
    got = workspace.video_studio_page()["chat_videos"]
    assert [(v["name"], v["chat"], v["chat_title"]) for v in got] == [("episode_1.mp4", sid, "Doosra Chehra")]
