"""Listing projects while files come and go in the projects folder: something that vanishes between being found and
being read is skipped; every other filesystem error still comes through."""
import os
import shutil
from pathlib import Path

import pytest

from app.studio import storage


def three_projects():
    """Oldest first; the listing shows the newest first."""
    for n, slug in enumerate(("first", "second", "third")):
        storage.create_project(slug, {"topic": slug})
        os.utime(storage.project_dir(slug), (1000 + n, 1000 + n))


def listed():
    return [p["slug"] for p in storage.list_projects()]


def vanishes_after_discovery(monkeypatch, path: Path):
    """`path` is in the folder's listing and gone by the time anything looks at it."""
    real = Path.iterdir

    def iterdir(self):
        found = list(real(self))
        if self == storage.PROJECTS_DIR and path in found:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        return iter(found)
    monkeypatch.setattr(Path, "iterdir", iterdir)


def test_a_temporary_file_that_vanishes_is_skipped(studio, monkeypatch):
    three_projects()
    temp = storage.PROJECTS_DIR / "_agent_tasks.abc123.tmp"
    temp.write_text("half saved")
    vanishes_after_discovery(monkeypatch, temp)
    assert listed() == ["third", "second", "first"] and not temp.exists()


def test_a_project_removed_meanwhile_is_skipped_and_the_others_stay(studio, monkeypatch):
    three_projects()
    vanishes_after_discovery(monkeypatch, storage.project_dir("second"))
    assert listed() == ["third", "first"]


@pytest.mark.parametrize("error", [PermissionError, OSError, NotADirectoryError])
def test_other_errors_while_looking_at_an_entry_still_come_through(studio, monkeypatch, error):
    three_projects()
    real = Path.stat

    def stat(self, *a, **k):
        if self == storage.project_dir("second"):
            raise error("not a vanished file")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "stat", stat)
    with pytest.raises(error):
        storage.list_projects()


def test_an_unreadable_projects_folder_still_comes_through(studio, monkeypatch):
    def iterdir(self):
        raise PermissionError("no access")
    monkeypatch.setattr(Path, "iterdir", iterdir)
    with pytest.raises(PermissionError):
        storage.list_projects()
