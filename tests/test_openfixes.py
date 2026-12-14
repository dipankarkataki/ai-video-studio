"""The open items before A1: removing takes by hand and seeing what they use (D4), keeping replaced intro, ending and
logo files (U4), and two writers of one YouTube data file."""
import io
import json
import threading

import pytest

from app.studio import assets, branding, channels, takes, trash, youtube
from conftest import ff
from test_pe23 import made, net, picture, read, redraw, the_takes, web  # noqa: F401 - pytest fixtures
# ruff: noqa: F811


def two_takes(studio, slug):
    """A picture with an earlier take and the one in use."""
    path = picture(slug)
    redraw(studio, slug)
    got = the_takes(slug, path)
    return path, next(t for t in got if t["current"]), next(t for t in got if not t["current"])


def post(web, slug, path, take, confirm=False):
    return web.post(f"/api/projects/{slug}/takes/delete" + ("?replace_approved=true" if confirm else ""),
                    json={"path": path, "sha256": take["sha256"]})


# ------------------------------------------------------------------ D4

def test_an_unused_take_goes_to_the_trash_and_can_come_back(studio, web, made):
    path, now, earlier = two_takes(studio, made)
    bytes_now = read(made, path)
    r = web.post(f"/api/projects/{made}/takes/reject", json={"path": path, "sha256": earlier["sha256"]})
    assert r.status_code == 200
    r = post(web, made, path, earlier)
    assert r.status_code == 200, r.text
    assert [t["sha256"] for t in the_takes(made, path)] == [now["sha256"]] and read(made, path) == bytes_now
    items = [i for i in trash.file_items() if i["origin"]["id"] == made]
    assert items and all(i["origin"]["path"].startswith(("takes/", "images/kept/")) for i in items)
    for i in items:
        trash.restore_file(i["id"])
    assert {t["sha256"] for t in the_takes(made, path)} == {now["sha256"], earlier["sha256"]}


def test_the_take_in_use_and_a_locked_picture_are_never_deleted(studio, web, made):
    path, now, earlier = two_takes(studio, made)
    r = post(web, made, path, now, confirm=True)
    assert r.status_code == 409 and "in use" in r.json()["detail"]
    web.post(f"/api/projects/{made}/takes/lock", json={"path": path})
    r = post(web, made, path, earlier, confirm=True)
    assert r.status_code == 409 and "locked" in r.json()["detail"].lower()
    assert len(the_takes(made, path)) == 2 and not trash.file_items()
    assert post(web, made, path, {"sha256": "0" * 64}, confirm=True).status_code == 409
    assert post(web, made, "project.json", earlier, confirm=True).status_code == 409


def test_an_approved_take_needs_your_yes(studio, web, made):
    path, _, earlier = two_takes(studio, made)
    web.post(f"/api/projects/{made}/takes/approve", json={"path": path, "sha256": earlier["sha256"]})
    r = post(web, made, path, earlier)
    assert r.status_code == 409 and r.json()["confirm"] == "replace_approved" and len(the_takes(made, path)) == 2
    assert post(web, made, path, earlier, confirm=True).status_code == 200
    assert len(the_takes(made, path)) == 1


def test_takes_are_counted_apart(studio, web, made):
    before = web.get(f"/api/projects/{made}/storage").json()
    big = assets.storage.project_dir(made) / "takes" / "images" / "x.png"
    big.write_bytes(b"\0" * 3_000_000)
    after = web.get(f"/api/projects/{made}/storage").json()
    assert after["takes_mb"] >= before["takes_mb"] + 2.9 and after["working_mb"] == before["working_mb"]


# ------------------------------------------------------------------ U4

def video(tmp_path, seconds=1):
    f = tmp_path / f"v{seconds}.mp4"
    ff("-f", "lavfi", "-i", f"color=c=black:s=320x180:d={seconds}", "-pix_fmt", "yuv420p", str(f))
    return f


def kept(folder):
    return sorted((folder / "previous").glob("*"))


def test_a_replaced_or_removed_default_intro_is_kept(tmp_path, monkeypatch):
    home = tmp_path / "branding"
    monkeypatch.setattr(branding, "DEFAULT_DIR", home)
    first, second, third = video(tmp_path, 1), video(tmp_path, 2), video(tmp_path, 3)
    branding.save(io.BytesIO(first.read_bytes()), "a.mp4", home, "intro")
    branding.save(io.BytesIO(second.read_bytes()), "b.mov", home, "intro")           # another extension
    branding.copy_to_default(third, "intro")
    branding.remove_default("intro")
    assert branding.default_file("intro") is None
    assert sorted(f.read_bytes() for f in kept(home)) == sorted(f.read_bytes() for f in (first, second, third))


def test_a_replaced_or_removed_channel_logo_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    from PIL import Image
    cid = channels.save({"name": "K", "genre": "educational"})["id"]
    for colour in ("red", "blue"):
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), colour).save(buf, "PNG")
        channels.save_media(cid, "logo", io.BytesIO(buf.getvalue()), "l.png")
    channels.remove_media(cid, "logo")
    folder = channels.DIR / cid
    assert channels.media_file(cid, "logo") is None and len(kept(folder)) == 2


# ------------------------------------------------------------------ youtube data files

def test_two_writers_of_one_youtube_file_never_break_it(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "DIR", tmp_path / "yt")
    errors = []

    def write(n):
        try:
            for i in range(60):
                youtube._write("videos.json", {"writer": n, "i": i, "pad": "x" * 20000})
        except Exception as e:  # noqa: BLE001 - any failure is what this looks for
            errors.append(e)
    threads = [threading.Thread(target=write, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    got = json.loads((tmp_path / "yt" / "videos.json").read_text(encoding="utf-8"))
    assert got["i"] == 59 and not list((tmp_path / "yt").glob("*.tmp"))


@pytest.mark.parametrize("private", [True, False])
def test_the_youtube_file_keeps_its_permissions(tmp_path, monkeypatch, private):
    monkeypatch.setattr(youtube, "DIR", tmp_path / "yt")
    youtube._write("token.json", {"a": 1}, private=private)
    assert (tmp_path / "yt" / "token.json").stat().st_mode & 0o777 == (0o600 if private else 0o644)



def test_the_first_take_of_the_test_picture_can_be_deleted_too(studio, web, made):
    """Its take is filed under the test picture's name, not the shot's: found by the browser check."""
    d = assets.storage.load(made)
    sh = assets.storage.find_shot(d, d["test"]["image"]["shot_id"])
    path = takes.shot_slots(sh)[0]
    from app.api import approvals
    from app.api.schemas import Rejection
    from test_pe23 import yes
    yes(lambda: approvals.reject_image(made, sh["id"], Rejection(prompt="something quite different")))
    studio.wait(made)
    earlier = [t for t in the_takes(made, path) if not t["current"]]
    assert any("image-test" in t["file"] for t in earlier)
    for t in earlier:
        r = post(web, made, path, t, confirm=True)
        assert r.status_code == 200, r.text
    assert [t["current"] for t in the_takes(made, path)] == [True]
