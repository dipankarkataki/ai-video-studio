"""Upload to YouTube: the right channel, resumable chunks, resume after an interruption, thumbnail, schedule, labels."""
import json

import pytest
from fastapi import HTTPException

from app.api import grow, projects
from app.api.schemas import NewProject
from app.studio import channels, storage, uploader, youtube


class Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body or {}, headers or {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class FakeYouTube:
    """Accepts a resumable upload; can drop the connection once to test resuming."""
    def __init__(self, fail_after_chunks=None, thumb_status=200):
        self.meta, self.got, self.fail_after, self.chunks, self.thumb = None, b"", fail_after_chunks, 0, thumb_status

    def post(self, url, params=None, json=None, data=None, headers=None, timeout=0):
        if "thumbnails" in url:
            return Resp(self.thumb)
        self.meta = json
        return Resp(200, headers={"Location": "https://upload.example/session1"})

    def put(self, url, data=None, headers=None, timeout=0):
        rng = headers["Content-Range"]
        total = int(rng.split("/")[1])
        if rng.startswith("bytes */"):                        # "how much do you have?"
            return Resp(308, headers={"Range": f"bytes=0-{len(self.got) - 1}"} if self.got else {})
        if self.fail_after is not None and self.chunks >= self.fail_after:
            self.fail_after = None
            raise uploader.requests.ConnectionError("network dropped")
        start = int(rng.split(" ")[1].split("-")[0])
        assert start == len(self.got)                         # chunks arrive in order, nothing re-sent
        self.got += data
        self.chunks += 1
        if len(self.got) < total:
            return Resp(308, headers={"Range": f"bytes=0-{len(self.got) - 1}"})
        return Resp(200, {"id": "yt123", "status": {"privacyStatus": self.meta["status"]["privacyStatus"]}})


@pytest.fixture
def ready(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(youtube, "DIR", tmp_path / "_yt")
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    channels.DIR.mkdir()
    monkeypatch.setattr(uploader, "CHUNK", 64 * 1024)
    monkeypatch.setattr(youtube, "_access", lambda cid=None: "tok")
    monkeypatch.setattr(youtube, "accounts", lambda: [{"id": "UC1", "title": "Gyan Hi Moksh", "can_upload": True, "primary": True}])
    slug = projects.create(NewProject(topic="उल्लू", duration_min=0.5, research=False))["slug"]
    studio.to_review(slug)
    studio.finish(slug)
    monkeypatch.setattr(uploader.time, "sleep", lambda s: None)   # (time is the shared module: patch it last)
    return slug


def test_upload_scheduled_with_labels_and_thumbnail(ready, monkeypatch):
    yt = FakeYouTube(thumb_status=403)
    monkeypatch.setattr(uploader.requests, "post", yt.post)
    monkeypatch.setattr(uploader.requests, "put", yt.put)
    out = uploader.upload(ready, "public", publish_at="2099-01-05T18:30:00+05:30")
    d = storage.load(ready)
    video = storage.project_dir(ready) / d["final"]["video"].split("?")[0]
    assert yt.got == video.read_bytes()                                   # every byte, in order
    st = yt.meta["status"]
    assert st["privacyStatus"] == "private" and st["publishAt"] == "2099-01-05T13:00:00.000Z"   # scheduled
    assert st["containsSyntheticMedia"] is True and yt.meta["snippet"]["defaultAudioLanguage"] == "hi"
    assert out["video_id"] == "yt123" and "verify your channel" in out["thumbnail"]
    assert d["uploads"]["video"]["url"] == "https://youtu.be/yt123" and d["youtube_id"] == "yt123"   # analytics link


def test_upload_resumes_after_a_dropped_connection(ready, monkeypatch):
    yt = FakeYouTube(fail_after_chunks=2)
    monkeypatch.setattr(uploader.requests, "post", yt.post)
    monkeypatch.setattr(uploader.requests, "put", yt.put)
    real_put = yt.put
    drops = {"n": 0}

    def flaky(url, data=None, headers=None, timeout=0):       # the network stays down for this whole attempt
        if yt.fail_after is None and drops["n"] < 5 and not headers["Content-Range"].startswith("bytes */"):
            drops["n"] += 1
            raise uploader.requests.ConnectionError("down")
        return real_put(url, data=data, headers=headers, timeout=timeout)
    monkeypatch.setattr(uploader.requests, "put", flaky)
    with pytest.raises(RuntimeError, match="continue where it stopped"):
        uploader.upload(ready, "private")
    sent = len(yt.got)
    assert 0 < sent and storage.load(ready)["uploads"]["video"]["session"]
    monkeypatch.setattr(uploader.requests, "put", real_put)
    out = uploader.upload(ready, "private")                          # click Upload again → continues
    assert out["video_id"] == "yt123" and yt.chunks > 2
    d = storage.load(ready)
    assert yt.got == (storage.project_dir(ready) / d["final"]["video"].split("?")[0]).read_bytes()


def test_upload_needs_a_destination_and_approval(ready, monkeypatch):
    monkeypatch.setattr(youtube, "accounts", lambda: [{"id": "UC1", "title": "A", "can_upload": True, "primary": True},
                                                      {"id": "UC2", "title": "B", "can_upload": True, "primary": False}])
    with pytest.raises(HTTPException, match="Choose which YouTube channel"):
        grow.upload(ready, grow.UploadBody())
    ch = channels.save({"name": "Gyan"})
    channels.set_youtube(ch["id"], "UC2")
    projects.update_settings(ready, projects.Settings(channel_id=ch["id"]))
    assert uploader.destination(storage.load(ready))["title"] == "B"
    assert channels.save({"name": "Gyan 2"}, ch["id"])["youtube_channel_id"] == "UC2"   # editing keeps the link
    with pytest.raises(RuntimeError, match="in the past"):
        uploader.upload(ready, "private", publish_at="2001-01-01T10:00:00+00:00")


def test_publish_page_lists_ready_then_published(ready):
    from app.api import publish_page
    p = publish_page.publish_list()
    row = next(x for x in p["ready"] if x["slug"] == ready)
    assert row["status"]["state"] == "ready" and row["destination"] == "Gyan Hi Moksh" and row["can_upload"]
    storage.update(ready, lambda x: x.setdefault("uploads", {}).__setitem__(
        "video", {"video_id": "v1", "url": "https://youtu.be/v1", "privacy": "private", "publish_at": "2099-01-01T00:00:00.000Z"}))
    p = publish_page.publish_list()
    assert not any(x["slug"] == ready for x in p["ready"])
    assert next(x for x in p["done"] if x["slug"] == ready)["status"]["state"] == "scheduled"


def test_attached_files_and_youtube_uploads_no_longer_share_one_key(studio):
    """The assistant's attached files and the YouTube upload records both lived in project['uploads'] (a list and a dict): a
    video that was uploaded broke the assistant and its page, and one with attached files broke the upload."""
    from app.studio import assistant, storage
    storage.create_project("old", {"stage": "review", "topic": "t", "settings": {},
                                   "uploads": [{"id": "a1", "name": "x.png", "mime": "image/png", "path": "uploads/a1.png"}]})
    d = storage.load("old")                                    # a project written before the fix is converted when it is read
    assert d["attachments"][0]["id"] == "a1" and d["uploads"] == {}
    storage.update("old", lambda x: x["uploads"].__setitem__("video", {"video_id": "abc", "url": "https://youtu.be/abc"}))
    d = storage.load("old")
    assert d["uploads"]["video"]["video_id"] == "abc" and d["attachments"][0]["id"] == "a1"
    import base64
    item = assistant.save_upload("old", "n.txt", "text/plain", base64.b64encode(b"hello").decode())   # attaching after an upload works
    d = storage.load("old")
    assert [a["id"] for a in d["attachments"]] == ["a1", item["id"]] and d["uploads"]["video"]["video_id"] == "abc"
    assert assistant._upload(d, item["id"])["name"] == "n.txt"


# 20 tags YouTube refused ("invalid video keywords"): 461 letters, but 520 the way it counts them
def test_tags_are_counted_as_youtube_counts_them_and_the_upload_fits(ready, monkeypatch):
    assert uploader.tags_size(["Foo", "Foo Baz"]) == 3 + 1 + 7 + 2
    long = [f"tag number {i:02} about this story" for i in range(25)]
    assert sum(map(len, long[:16])) <= 500 < uploader.tags_size(long[:16])     # fine by letters, refused by YouTube
    storage.update(ready, lambda x: x["final"]["youtube"].update(tags=["<bad>, tag", "Owl", "owl", *long]))
    yt = FakeYouTube()
    monkeypatch.setattr(uploader.requests, "post", yt.post)
    monkeypatch.setattr(uploader.requests, "put", yt.put)
    uploader.upload(ready, "private")
    sent = yt.meta["snippet"]["tags"]
    assert uploader.tags_size(sent) <= 500 and sent[:2] == ["bad tag", "Owl"] and len(sent) > 10
    assert not any(c in t for t in sent for c in '<>,"')
