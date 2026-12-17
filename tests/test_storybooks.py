"""The Story Library: books are read once into ingredients, a story is cooked from a mix, and a copyrighted book gives
its ideas only. No network: the AI is a stand-in."""
import pytest

from app.ai import llm
from app.studio import storybooks

BOOK_A = ("Meera the lamp maker lived beside the river Saraswati and feared nothing but silence. " * 20).encode()
BOOK_B = ("The merchant Dhanraj buried seven pots of silver under the banyan tree before the great flood came. " * 20).encode()


@pytest.fixture(autouse=True)
def shelf(monkeypatch, tmp_path):
    monkeypatch.setattr(storybooks, "DIR", tmp_path / "storybooks")


def reading(name, abstract):
    one = [{"name": name, "detail": f"{name} in detail", "abstract": abstract}]
    return {"characters": one, "themes": one, "conflicts": one, "settings": [], "twists": []}


def read(item, got):
    """What processing leaves on a book, without the pipeline (tests/test_story_pipeline.py covers that)."""
    storybooks.patch(item, ingredients=got, summary="s", read_at=1)


def two_books(monkeypatch, rights_a="ideas", rights_b="public_domain"):
    a = storybooks.add_book("lamp.txt", BOOK_A, "Lamp", rights_a)
    b = storybooks.add_book("silver.txt", BOOK_B, "Silver", rights_b)
    read(a["id"], reading("Meera", "a craftswoman who fears quiet"))
    read(b["id"], reading("Dhanraj", "a hoarder of wealth"))
    return a, b


def recipe(a, b):
    return [{"book": a["id"], "kind": "characters", "index": 0}, {"book": b["id"], "kind": "characters", "index": 0}]


def cook(monkeypatch, a, b, text="Tara found an old map and set out at dawn."):
    seen = {}
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: seen.update(system=system, user=user) or {
        "title": "T", "logline": "L", "story": text, "characters": [], "used": []})
    return storybooks.story(storybooks.write_story(recipe(a, b), 3, "horror")), seen


def test_a_book_is_kept_once_and_needs_your_rights():
    got = storybooks.add_book("lamp.txt", BOOK_A, "", "own")
    assert got["title"] == "lamp" and storybooks.add_book("other.txt", BOOK_A, "x", "own")["id"] == got["id"]
    for name, data, rights in (("a.exe", BOOK_A, "own"), ("a.txt", b"too short", "own"), ("a.txt", BOOK_B, "")):
        with pytest.raises(ValueError):
            storybooks.add_book(name, data, "", rights)


def test_an_ideas_only_book_gives_the_writer_no_names(monkeypatch):
    a, b = two_books(monkeypatch)
    story, seen = cook(monkeypatch, a, b)
    assert "a craftswoman who fears quiet" in seen["user"] and "Meera" not in seen["user"] and "Lamp" not in seen["user"]
    assert "Dhanraj" in seen["user"] and "Silver" in seen["user"]          # public domain: names may travel
    assert "new character" in seen["system"]
    assert story["check"]["names"] == [] and story["check"]["copied"] == [] and story["recipe"][0]["ideas_only"]


def test_borrowed_names_and_copied_lines_are_reported(monkeypatch):
    a, b = two_books(monkeypatch)
    story, _ = cook(monkeypatch, a, b, "Meera walked on. The merchant Dhanraj buried seven pots of silver under the "
                                       "banyan tree before dawn.")
    assert story["check"]["names"] == ["Meera"]
    assert story["check"]["copied"] and story["check"]["copied"][0]["book"] == "Silver"


def test_a_recipe_needs_two_ingredients_that_exist(monkeypatch):
    a, b = two_books(monkeypatch)
    with pytest.raises(ValueError):
        storybooks.recipe_items(recipe(a, b)[:1])
    with pytest.raises(ValueError):
        storybooks.recipe_items([{"book": a["id"], "kind": "twists", "index": 0}, recipe(a, b)[0]])


def test_prices_are_shown_before_anything_is_sent(monkeypatch):
    a = storybooks.add_book("lamp.txt", BOOK_A, "Lamp", "own")
    sent = []
    monkeypatch.setattr(llm, "_json", lambda *x, **k: sent.append(1))
    from app.studio import story_pipeline
    assert story_pipeline.estimate(a)["usd"] > 0 and storybooks.story_estimate(5)["usd"] > 0 and not sent


def test_removing_keeps_the_files(monkeypatch):
    a, b = two_books(monkeypatch)
    storybooks.remove("books", a["id"])
    assert [x["id"] for x in storybooks.books()] == [b["id"]]
    assert list(storybooks.DIR.glob("removed/*/files-*")) and list(storybooks.DIR.glob("removed/*/text-*"))


def test_the_page_and_its_refusals(monkeypatch):
    from fastapi import HTTPException

    from app.api import storybooks_api as api
    a, b = two_books(monkeypatch)
    page = api.shelf()
    assert len(page["books"]) == 2 and page["rights"]["ideas"]
    with pytest.raises(HTTPException) as gone:
        api.one_story("0" * 16)
    assert gone.value.status_code == 404
    with pytest.raises(HTTPException) as bad:
        api.cook(api.Recipe(recipe=[api.Pick(book=a["id"], kind="twists", index=0),
                                    api.Pick(book=b["id"], kind="themes", index=0)]))
    assert bad.value.status_code == 422


def test_a_watermark_is_not_counted_as_text(monkeypatch):
    import pypdf

    class Page:
        def __init__(self, n):
            self.n = n

        def extract_text(self):
            return "A Book of Kuntal\n" + ("once upon a time " * 20 if self.n == 0 else "")

    monkeypatch.setattr(pypdf, "PdfReader", lambda f: type("R", (), {"pages": [Page(n) for n in range(10)]})())
    pages = storybooks._pdf_pages(b"x")
    assert "Kuntal" not in "".join(pages) and "once upon a time" in pages[0]
    assert storybooks._look("a.pdf", b"x")[2]                  # ten pages with almost no words: scanned


def test_a_book_added_earlier_is_looked_at_again(monkeypatch):
    monkeypatch.setattr(storybooks, "_pdf_pages", lambda data: [""] * 4)
    rec = storybooks.add_book("scan.pdf", b"%PDF-1.4 pictures of pages", "Scan", "public_domain")
    old = {k: v for k, v in rec.items() if k not in ("scanned", "pages")} | {"words": 72}
    storybooks._write_json(storybooks._path("books", rec["id"]), old)
    assert storybooks.books()[0]["scanned"] and storybooks.books()[0]["words"] == 0
