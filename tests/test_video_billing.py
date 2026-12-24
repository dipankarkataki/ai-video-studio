"""PE0: a paid video request is never sent a second time while the outcome of the first is unknown.

The real google-genai client is used over a fake network (no call leaves the computer), so these count the requests
that would actually reach Google, including any the library would repeat by itself."""
import base64
import json

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.ai import gemini
from app.core import cancel, config, costs
from app.core.errors import QuotaExhausted, VideoOutcomeUnknown
from app.pipeline import clips
from app.studio import advisor, revive, storage

CLIP = b"fake-mp4"


class Net:
    """Each request takes the next answer: a status code, "ok", an exception, or (code, json)."""

    def __init__(self):
        self.answers, self.sent = [], []

    def __call__(self, request):
        self.sent.append(request)
        a = self.answers.pop(0) if self.answers else "ok"
        if isinstance(a, type) and issubclass(a, Exception):
            raise a("boom", request=request)
        if a == "ok":
            return httpx.Response(200, json={"id": "int_123", "status": "completed", "steps": [{
                "type": "model_output", "content": [{"type": "video", "mime_type": "video/mp4",
                                                     "data": base64.b64encode(CLIP).decode()}]}]})
        code, body = a if isinstance(a, tuple) else (a, {"error": {"code": str(a), "message": "no"}})
        return httpx.Response(code, json=body)


@pytest.fixture
def net(monkeypatch, tmp_path):
    n = Net()
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(costs, "DIR", tmp_path / "costs")
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "_video_client", None)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(n)))
    monkeypatch.setattr(cancel, "sleep", lambda s: None)
    costs.project.set("p1")
    yield n
    costs.project.set(None)


@pytest.fixture
def client(studio):
    from app import main
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        yield c


@pytest.fixture
def picture(tmp_path):
    p = tmp_path / "start.png"
    Image.new("RGB", (16, 9), (10, 20, 30)).save(p)
    return p


def ask(picture, tmp_path, shot="1a"):
    out = tmp_path / "clip.mp4"
    gemini.video("slow push in", picture, 4, out, shot_id=shot)
    return out


def states():
    return [r["outcome"] for r in costs.video_requests("p1").values()]


def total():
    return round(sum(e["usd"] for e in costs.entries(project_slug="p1")), 6)


PRICE = round(4 * config.VEO_PRICE_PER_SECOND, 6)


def test_success_records_one_request(net, picture, tmp_path):
    assert ask(picture, tmp_path).read_bytes() == CLIP
    assert len(net.sent) == 1 and states() == ["success"] and total() == PRICE
    r = next(iter(costs.video_requests("p1").values()))
    assert (r["operation_id"], r["model"], r["provider"], r["request_type"], r["attempt"], r["shot"], r["may_have_charged"]) \
        == ("int_123", "gemini-omni-test", "google", "video.interaction", 1, "1a", True)
    assert r["request_id"] and r["at"] and costs.summary(project_slug="p1")["calls"] == 1


def test_a_second_clip_of_a_picture_still_being_made_is_not_sent_and_says_so(net, picture, tmp_path):
    token = costs.project.set("p1")
    try:
        first = costs.open_request("gemini-omni-test", PRICE, request_type="video.interaction", attempt=1,
                                   shot="1a", fingerprint="x", seconds=4)
    finally:
        costs.project.reset(token)
    with pytest.raises(RuntimeError, match="nothing was charged for it"):
        ask(picture, tmp_path)
    assert not net.sent and total() == PRICE              # only the one in flight is counted
    costs.settle(first, "success", True)


@pytest.mark.parametrize("answer", [httpx.ReadError, httpx.RemoteProtocolError, httpx.ReadTimeout, httpx.WriteError,
                                    503, 500, 502, 504, 408, 409])
def test_unknown_outcome_is_sent_once_and_stays_counted(net, picture, tmp_path, answer):
    net.answers = [answer]
    with pytest.raises(VideoOutcomeUnknown, match="MAY HAVE BEEN CHARGED"):
        ask(picture, tmp_path)
    assert len(net.sent) == 1                       # neither BHIM nor the library sent it again
    assert states() == ["unknown"] and total() == PRICE
    with pytest.raises(VideoOutcomeUnknown):        # asking again (any path) sends nothing
        ask(picture, tmp_path)
    assert len(net.sent) == 1 and total() == PRICE


def test_unknown_is_not_treated_as_worth_retrying():
    assert not gemini._transient(VideoOutcomeUnknown("timed out 503 Timeout"))


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_confirmed_rejection_costs_nothing_and_may_be_asked_again(net, picture, tmp_path, code):
    net.answers = [code]
    with pytest.raises(Exception) as e:
        ask(picture, tmp_path)
    assert not isinstance(e.value, VideoOutcomeUnknown)
    assert len(net.sent) == 1 and states() == ["confirmed_failure"] and total() == 0
    ask(picture, tmp_path)
    assert len(net.sent) == 2 and total() == PRICE


def test_429_is_retried_a_bounded_number_of_times(net, picture, tmp_path):
    net.answers = [429, "ok"]
    ask(picture, tmp_path)
    # nothing documents that a 429 is free, so the refused attempt stays counted beside the clip that was made
    assert len(net.sent) == 2 and states() == ["confirmed_failure", "success"] and total() == 2 * PRICE
    assert [r["attempt"] for r in costs.video_requests("p1").values()] == [1, 2]


def test_429_that_persists_pauses(net, picture, tmp_path):
    net.answers = [429] * 9
    with pytest.raises(QuotaExhausted):
        ask(picture, tmp_path)
    assert len(net.sent) == gemini.VIDEO_429_ATTEMPTS and total() == pytest.approx(gemini.VIDEO_429_ATTEMPTS * PRICE)


def test_a_request_that_never_left_is_retried(net, picture, tmp_path):
    net.answers = [httpx.ConnectError, "ok"]
    ask(picture, tmp_path)
    assert len(net.sent) == 2 and total() == PRICE


def test_no_video_in_the_answer_is_unknown(net, picture, tmp_path):
    net.answers = [(200, {"id": "int_9", "status": "in_progress", "steps": []})]
    with pytest.raises(VideoOutcomeUnknown):
        ask(picture, tmp_path)
    assert len(net.sent) == 1 and states() == ["unknown"]
    assert next(iter(costs.video_requests("p1").values()))["operation_id"] == "int_9"


def test_provider_failure_after_acceptance_is_not_resent(net, picture, tmp_path):
    net.answers = [(200, {"id": "int_9", "status": "failed", "steps": []})]
    with pytest.raises(RuntimeError, match="may still have been charged"):
        ask(picture, tmp_path)
    assert len(net.sent) == 1 and states() == ["confirmed_failure"] and total() == PRICE


def test_interrupted_process_leaves_the_request_held(net, picture, tmp_path, monkeypatch):
    def die(request):
        raise KeyboardInterrupt
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(die)))
    with pytest.raises(KeyboardInterrupt):
        ask(picture, tmp_path)
    costs._sending.clear()                          # as after a restart
    assert states() == ["submitted"] and total() == PRICE
    with pytest.raises(VideoOutcomeUnknown):
        ask(picture, tmp_path)


@pytest.mark.parametrize("charged,left", [(True, PRICE), (False, 0.0)])
def test_user_unlocks_after_checking(client, net, picture, tmp_path, charged, left):
    net.sent.clear()                       # the app's own start-up lookups also go through the fake network
    net.answers = [httpx.ReadTimeout]
    with pytest.raises(VideoOutcomeUnknown):
        ask(picture, tmp_path)
    rid = next(iter(costs.video_requests("p1")))
    r = client.post(f"/api/video-requests/{rid}/resolve", json={"charged": charged})
    assert r.status_code == 200 and len(net.sent) == 1 and total() == left    # unlocking sends nothing
    assert client.post(f"/api/video-requests/{rid}/resolve", json={"charged": charged}).status_code == 409
    assert client.post("/api/video-requests/nope/resolve", json={}).status_code == 404
    ask(picture, tmp_path)
    assert len(net.sent) == 2 and total() == round(left + PRICE, 6)


def test_stills_mode_sends_nothing(net, picture, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", True)
    with pytest.raises(RuntimeError, match="switched off"):
        ask(picture, tmp_path)
    assert not net.sent and total() == 0


def test_the_project_shows_the_warning_and_keeps_its_work(studio, net, picture, tmp_path, monkeypatch):
    storage.create_project("p1", {"stage": "clips", "topic": "t", "settings": {}, "approvals": {},
                                  "job": {"name": "videos", "state": "error", "interrupted": True},
                                  "script": {"title_hi": "क", "scenes": [{"id": 1, "shots": [
                                      {"id": "1a", "scene": 1, "part": 1, "duration": 4, "motion_prompt_en": "pan",
                                       "clip": None, "clip_status": "pending", "image_status": "done"}]}]}})
    img = storage.image_file("p1", {"scene": 1, "part": 1})
    img.write_bytes(picture.read_bytes())
    net.answers = [httpx.ReadTimeout]
    with pytest.raises(VideoOutcomeUnknown):
        clips.regenerate_clip("p1", "1a")
    shot = storage.find_shot(storage.load("p1"), "1a")
    assert shot["clip_status"] == "failed" and "MAY HAVE BEEN CHARGED" in shot["error"] and img.exists()
    tips = [t for t in advisor.review(storage.load("p1")) if t["key"].startswith("video-")]
    assert len(tips) == 2 and "may have been charged" in tips[0]["title"]
    assert not revive._safe_to_redo(storage.load("p1"))       # paid video is never resumed by itself
    assert len(net.sent) == 1


class _Op:
    def __init__(self, **kw):
        self.name, self.done, self.error, self.response, self.result = "operations/abc", True, None, None, None
        self.__dict__.update(kw)


@pytest.fixture
def veo(net, monkeypatch):
    """The older Veo path: only the library's two calls are replaced."""
    calls = []

    class Models:
        def generate_videos(self, **kw):
            calls.append(1)
            return state["op"]

    class Operations:
        def get(self, op):
            raise state["poll_error"]

    fake = type("C", (), {"models": Models(), "operations": Operations()})()
    state = {"op": None, "poll_error": None}
    monkeypatch.setattr(gemini, "VEO_MODEL", "veo-test")
    monkeypatch.setattr(gemini, "video_client", lambda: fake)
    monkeypatch.setattr(gemini, "client", lambda: fake)
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    return state, calls


def test_veo_lost_status_keeps_the_operation_id(veo, picture, tmp_path):
    state, calls = veo
    state.update(op=_Op(done=False), poll_error=ValueError("gone"))
    for _ in range(2):
        with pytest.raises(VideoOutcomeUnknown):
            ask(picture, tmp_path)
    r = next(iter(costs.video_requests("p1").values()))
    assert len(calls) == 1 and r["operation_id"] == "operations/abc" and r["outcome"] == "unknown"


def test_veo_failed_operation_is_confirmed_and_not_charged(veo, picture, tmp_path):
    state, calls = veo
    state["op"] = _Op(error={"message": "safety filtered"})
    with pytest.raises(RuntimeError, match="could not make"):
        ask(picture, tmp_path)
    assert len(calls) == 1 and states() == ["confirmed_failure"] and total() == 0
    assert json.dumps(costs.video_requests("p1"))           # ledger lines are plain JSON


@pytest.mark.parametrize("stills,stage", [(True, "clips"), (True, "test_video"), (False, "images"), (False, "clips"),
                                          (False, "test_video")])
def test_autopilot_never_starts_paid_video(studio, net, monkeypatch, stills, stage):
    from app.api import autopilot
    monkeypatch.setattr(config, "STILLS_MODE", stills)
    storage.create_project("auto", {"stage": stage, "topic": "t", "settings": {"autopilot": True}, "approvals": {},
                                    "job": {"state": "done"}, "script": {"title_hi": "क", "scenes": [
                                        {"id": 1, "shots": [{"id": "1a", "scene": 1, "part": 1, "image_status": "done"}]}]}})
    autopilot.advance("auto")
    d = storage.load("auto")
    assert not d.get("queue") and "paid" in d["autopilot_note"] and not net.sent
