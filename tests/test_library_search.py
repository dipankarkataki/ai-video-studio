"""The library's word index: kept in step with the texts, whole Hindi words, and never needed for an answer."""
import pytest

from app.studio import library_index, library_search, reservoir


@pytest.fixture(autouse=True)
def shelf(monkeypatch, tmp_path):
    monkeypatch.setattr(reservoir, "DIR", tmp_path / "reservoir")


def add(title, words):
    return reservoir._save(reservoir._id(title), {"title": title, "kind": "page", "url": "", "source": "",
                                                  "project": "", "status": "saved", "reason": ""}, words)


def titles(question, **kw):
    return [h["title"] for h in reservoir.search(question, 8, **kw)]


def sync():
    return library_search.sync(reservoir.listing(), reservoir._passages, reservoir.text, library_index._terms)


def test_only_what_changed_is_indexed_again():
    add("A", "the lake is frozen in winter " * 30)
    b = add("B", "the serpent guards the gem " * 30)
    assert sync() == 2 and sync() == 0
    (reservoir.DIR / "text" / f"{b['id']}.txt").write_text("a comet crosses the sky tonight " * 30, encoding="utf-8")
    assert sync() == 1
    assert set(titles("comet")) == {"B"} and titles("serpent") == []


def test_a_removed_item_is_gone_and_a_new_one_is_found_at_once():
    a = add("A", "the lake is frozen in winter " * 30)
    assert set(titles("frozen lake")) == {"A"}
    (reservoir.DIR / "items" / f"{a['id']}.json").unlink()
    add("C", "a frozen waterfall above the lake " * 30)
    assert set(titles("frozen lake")) == {"C"}


def test_hindi_words_stay_whole_and_accents_do_not_matter():
    add("रत्न", "नागमणि का रहस्य आज भी बना हुआ है " * 30)
    add("Smriti", "Yājñavalkya speaks on dharma and conduct " * 30)
    assert set(titles("नागमणि")) == {"रत्न"} and titles("न") == []       # a letter is not a word of the text
    assert set(titles("yajnavalkya")) == {"Smriti"}


def test_a_search_never_depends_on_the_index(monkeypatch):
    add("A", "the lake is frozen in winter " * 30)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(library_search, "sync", broken)
    assert set(titles("frozen lake")) == {"A"}


def test_a_deleted_index_is_built_again():
    add("A", "the lake is frozen in winter " * 30)
    assert set(titles("lake")) == {"A"}
    for f in reservoir.DIR.glob("index.db*"):
        f.unlink()
    assert set(titles("lake")) == {"A"} and library_search.path().exists()
