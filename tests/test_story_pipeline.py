"""Upload -> text -> separate stories -> scrutiny -> ingredients -> store. No network: the AI is a stand-in, and every
piece already done is never asked for again."""
import re

import pytest

from app.studio import story_db, story_pipeline as pipe, storybooks

LINES = (["Contents of this book"] + ["The Lamp Maker"] + [f"Meera trimmed the wick on night {n} beside the river." for n in range(40)]
         + ["The Silver Pots"] + [f"Dhanraj counted pot {n} under the old banyan tree again." for n in range(40)])
BOOK = "\n".join(LINES).encode()


@pytest.fixture(autouse=True)
def shelf(monkeypatch, tmp_path):
    monkeypatch.setattr(storybooks, "DIR", tmp_path / "storybooks")


def starts(lines):
    return [{"line": lines.index(t), "title": t, "kind": "story"} for t in ("The Lamp Maker", "The Silver Pots")]


def one(name):
    return [{"name": name, "detail": f"{name} in detail", "abstract": f"an idea about {name[0]}"}]


def fake(monkeypatch, calls, fail_on=None):
    def call(prompt_id, user, schema):
        kind = "split" if "starts" in schema["properties"] else "pages" if "pages" in schema["properties"] else "analyse"
        calls.append(kind)
        if kind == fail_on:
            raise RuntimeError("the line dropped")
        if kind == "split":
            return {"starts": starts(LINES)}
        if kind == "analyse":
            asked = [(int(n), title) for n, title in re.findall(r'<story n="(\d+)" title="([^"]*)">', user)]
            return {"stories": [{"n": n, "language": "English", "summary": f"story {n}",
                                 "characters": one("Dhanraj" if "Silver" in title else "Meera"),
                                 "themes": one("light"), "conflicts": [], "settings": [], "twists": []}
                                for n, title in asked]}
        first, last = int(user[1].split()[3]), int(user[1].split()[5])
        return {"pages": [{"page": p, "text": "\n".join(LINES)} if p == 1 else {"page": p, "text": f"more {p}"}
                          for p in range(first, last + 1)]}
    monkeypatch.setattr(pipe, "_call", call)


def test_the_pieces_cover_every_line_once_and_are_checked():
    pieces = pipe.cut(LINES, starts(LINES) + [{"line": 999, "title": "nowhere"}, {"line": 1, "title": "twice"}])
    assert [(p["title"], p["kind"]) for p in pieces] == [("Before the first story", "other"), ("The Lamp Maker", "story"),
                                                        ("The Silver Pots", "story")]
    assert "\n".join(p["text"] for p in pieces).split() == " ".join(LINES).split()      # nothing lost or repeated


def test_a_book_with_no_marks_is_one_story_and_pages_are_followed():
    pieces = pipe.cut(["[[page 1]]", "a " * 200, "[[page 2]]", "b " * 200], [])
    assert len(pieces) == 1 and (pieces[0]["first_page"], pieces[0]["last_page"]) == (1, 2)
    assert "[[page" not in pieces[0]["text"]


def test_an_upload_becomes_separate_stories_with_their_ingredients(monkeypatch):
    calls = []
    fake(monkeypatch, calls)
    rec = storybooks.add_book("two.txt", BOOK, "Two", "own")
    assert pipe.process(rec["id"]) == "2 stories found" and calls == ["split", "analyse"]
    got = storybooks.book(rec["id"])
    assert [s["title"] for s in got["stories"] if s["kind"] == "story"] == ["The Lamp Maker", "The Silver Pots"]
    assert {(x["name"], x["story"]) for x in got["ingredients"]["characters"]} == {("Meera", "The Lamp Maker"),
                                                                                ("Dhanraj", "The Silver Pots")}
    assert got["pipeline"]["stage"] == "done" and "Meera trimmed" in story_db.body(rec["id"], 2)
    assert [r["title"] for r in story_db.find("banyan")] == ["The Silver Pots"]       # no database here: the files answer


def test_after_a_failure_only_the_missing_piece_is_asked_for(monkeypatch):
    calls = []
    fake(monkeypatch, calls, fail_on="analyse")
    rec = storybooks.add_book("two.txt", BOOK, "Two", "own")
    with pytest.raises(RuntimeError):
        pipe.process(rec["id"])
    assert storybooks.book(rec["id"])["pipeline"]["stage"] == "failed"
    calls.clear()
    fake(monkeypatch, calls)
    pipe.process(rec["id"])
    assert calls == ["analyse"]                                                       # the split was not paid again


def scanned(monkeypatch):
    monkeypatch.setattr(storybooks, "_pdf_pages", lambda data: [""] * 10)
    monkeypatch.setattr(pipe, "_pdf_slice", lambda path, first, last: b"%PDF pages")
    return storybooks.add_book("scan.pdf", b"%PDF-1.4 pictures", "Scan", "public_domain")


def test_a_scanned_book_is_typed_out_a_few_pages_at_a_time(monkeypatch):
    calls = []
    fake(monkeypatch, calls)
    rec = scanned(monkeypatch)
    pipe.process(rec["id"])
    got = storybooks.book(rec["id"])
    assert calls == ["pages", "pages", "split", "analyse"] and got["transcribed"] and got["words"] > 500
    assert got["stories"][1]["first_page"] == 1
    calls.clear()
    pipe.process(rec["id"])
    assert calls == []                                                                # nothing is paid for twice


def test_pages_the_model_will_not_type_are_read_without_typing(monkeypatch):
    seen = []

    def call(prompt_id, user, schema):
        if "pages" in schema["properties"]:
            raise RuntimeError("Gemini returned no answer (FinishReason.RECITATION)")
        seen.append(user[0].inline_data.mime_type)
        return {"stories": [{"n": 1, "title": "The Night", "first_page": 1, "last_page": 10, "language": "Bengali",
                             "summary": "s", "characters": one("Tara"), "themes": [], "conflicts": [], "settings": [],
                             "twists": []}]}
    monkeypatch.setattr(pipe, "_call", call)
    rec = scanned(monkeypatch)
    assert pipe.process(rec["id"]) == "1 story found" and seen == ["application/pdf"]
    got = storybooks.book(rec["id"])
    assert got["stories"][0]["flags"] == ["text not typed out"] and got["notes"] == ["10 page(s) could not be typed out"]


def test_only_a_cheap_book_is_processed_by_itself(monkeypatch):
    from app.api import storybooks_api as api
    started = []
    monkeypatch.setattr(api, "_start", lambda item, title: started.append(item))

    class Upload:
        def __init__(self, data):
            import io
            self.file, self.filename = io.BytesIO(data), "b.txt"
    cheap = api.upload(Upload(BOOK), rights="own", title="cheap")
    assert cheap["estimate"]["auto"] and started == [cheap["id"]]
    monkeypatch.setattr(pipe, "AUTO_USD", 0.0)
    dear = api.upload(Upload(BOOK + b"\nmore"), rights="own", title="dear")
    assert not dear["estimate"]["auto"] and started == [cheap["id"]]


def test_a_run_cut_off_by_a_restart_waits_for_you(monkeypatch):
    from app.api import storybooks_api as api
    rec = storybooks.add_book("two.txt", BOOK, "Two", "own")
    storybooks.patch(rec["id"], pipeline={"stage": "splitting", "done": 0, "total": 1, "error": ""})
    assert api.shelf()["books"][0]["pipeline"]["stage"] == "stopped"


def test_removing_a_book_takes_its_stories_along(monkeypatch):
    fake(monkeypatch, [])
    rec = storybooks.add_book("two.txt", BOOK, "Two", "own")
    pipe.process(rec["id"])
    storybooks.remove("books", rec["id"])
    assert story_db.find("banyan") == [] and not (storybooks.DIR / "parts" / rec["id"]).exists()


def test_a_refused_page_does_not_lose_the_book(monkeypatch):
    calls, answered = [], []
    fake(monkeypatch, calls)
    usual = pipe._call

    def call(prompt_id, user, schema):
        if "pages" in schema["properties"]:
            first, last = int(user[1].split()[3]), int(user[1].split()[5])
            answered.append((first, last))
            if first <= 10 <= last:                                    # page 10 is one the model won't type
                raise RuntimeError("Gemini returned no answer (FinishReason.SAFETY)")
        return usual(prompt_id, user, schema)
    monkeypatch.setattr(pipe, "_call", call)
    rec = scanned(monkeypatch)
    pipe.process(rec["id"])
    got = storybooks.book(rec["id"])
    assert answered == [(1, 8), (9, 10), (9, 9), (10, 10)] and got["notes"] == ["1 page(s) could not be typed out"]
    assert got["pipeline"]["stage"] == "done" and "more 9" in storybooks.text(rec["id"])


def test_a_refused_story_does_not_stop_the_others(monkeypatch):
    calls = []
    fake(monkeypatch, calls)
    usual = pipe._call

    def call(prompt_id, user, schema):
        if "stories" in schema["properties"] and "Silver" in user:
            raise RuntimeError("Gemini returned no answer (FinishReason.SAFETY)")
        return usual(prompt_id, user, schema)
    monkeypatch.setattr(pipe, "_call", call)
    rec = storybooks.add_book("two.txt", BOOK, "Two", "own")
    pipe.process(rec["id"])
    told = [s for s in storybooks.book(rec["id"])["stories"] if s["kind"] == "story"]
    assert told[0]["ingredients"]["characters"] and told[1]["flags"] == ["the AI would not read this story"]
