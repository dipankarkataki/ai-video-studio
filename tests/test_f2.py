"""F2: what the screens say matches what the studio does - file retention on the Storage card, and why Economy is off.

The layout itself (column widths with the BHIM panel open and closed) is measured in a browser, not here."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.pipeline import jobs
from app.studio import prefs, storage, trash

JS = Path(__file__).resolve().parents[1] / "static" / "js"


def said(text: str):
    for part in ("Economy is switched off", "billing protections (F1)", "accepted", "waits for your authorization",
                 "Autopilot does not use it", "the Doctor does not suggest it"):
        assert part in text, (part, text)
    assert "until a billing fault" not in text and "awaits acceptance" not in text


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setattr(config, "ECONOMY_BATCHES", False)


@pytest.fixture
def web(studio):
    from app import main
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def project():
    slug = storage.create_project(storage.unique_slug("f"), {"topic": "f"})["slug"]
    storage.update(slug, lambda d: d.update(stage="test_image", settings={"duration_min": 1, "genre": "educational"}, job={"state": "idle"},
                                            test={"image": {"shot_id": "1a", "n": 1, "status": "ready", "file": "images/t.png"}}))
    return slug


def test_refusing_economy_says_why_and_changes_nothing(web, off):
    slug = project()
    before = storage.load(slug)
    for r in (web.post(f"/api/projects/{slug}/test-image/approve", json={"economy": True}),
              web.patch(f"/api/projects/{slug}/settings", json={"image_mode": "economy"})):
        assert r.status_code == 409
        said(r.json()["detail"])
    assert storage.load(slug) == before and config.ECONOMY_BATCHES is False and not jobs.busy(slug)


def test_no_setting_can_switch_economy_on(web, off):
    assert not [k for k in prefs.BY_KEY if "ECONOMY" in k]
    web.put("/api/settings", json={"changes": {"ECONOMY_BATCHES": True}})
    assert config.ECONOMY_BATCHES is False and web.get("/api/system").json()["economy_batches"] is False


def test_the_settings_help_says_the_same():
    """Built when the studio starts, with the shipped switch (off)."""
    said(prefs.BY_KEY["IMAGE_MODE_DEFAULT"]["help"])


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_storage_card_says_what_happens_to_files():
    src = (JS / "tabs.js").read_text(encoding="utf-8")
    card = re.search(r"^function storageCard\(.*?^}", src, re.M | re.S).group(0)
    html = subprocess.run(["node", "-e", card + "\nconsole.log(JSON.stringify(storageCard()));"], capture_output=True,
                          text=True, check=True).stdout
    text = " ".join(re.sub(r"<[^>]+>", " ", json.loads(html)).split())
    assert "removed automatically" not in text
    assert "Approving the final video deletes nothing" in text and "keep the earlier files too" in text
    assert "you can remove takes on the Takes tab" in text and f"restored for {trash.TRASH_DAYS} days" in text


def test_the_card_is_right_about_rejected_files(studio):
    slug = project()
    picture, clip = storage.project_dir(slug) / "images" / "p.png", storage.project_dir(slug) / "video" / "c.mp4"
    picture.write_bytes(b"picture")
    clip.write_bytes(b"clip")
    jobs.delete_rejected(slug, "images/p.png", "picture")
    kept = jobs.delete_rejected(slug, "video/c.mp4", "clip")
    assert not picture.exists() and (storage.project_dir(slug) / kept).read_bytes() == b"clip"
    assert [p.read_bytes() for p in (storage.project_dir(slug) / "takes" / "images").glob("p-*.png")] == [b"picture"]
