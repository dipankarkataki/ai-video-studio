"""The library's shelves: every item is filed for free, a search looks on the fitting shelves first, and a narrow search
never hides an answer. No network, no AI."""
import pytest

from app.studio import library_index as li
from app.studio import reservoir

SCRIPTURE = ("atharvaveda samhita hymn sukta charm for the amulet. the rishi sings this verse of the veda. " * 12)
TRAVEL = ("spiti valley road trip over kunzum pass to chandratal lake. camp near the lake in snow. " * 12)
FOLK = ("naga naag mani legend. the serpent guards the gem in village folklore and tale. " * 12)
GARBLED = ('Mk0 fcfiu ;ks"kK \\fo"k; y[kuÅ [;ksfr"k] ;k ;kSfxdA T;ksfr"k xzgks"k "k;" ' * 40)


@pytest.fixture(autouse=True)
def shelf(monkeypatch, tmp_path):
    monkeypatch.setattr(reservoir, "DIR", tmp_path / "reservoir")


def add(title, words, url="", source=""):
    return reservoir._save(reservoir._id(title), {"title": title, "kind": "page", "url": url, "source": source,
                                                  "project": "", "status": "saved", "reason": ""}, words)


def test_an_item_is_filed_when_it_is_saved():
    got = add("Atharvaveda 19.45", SCRIPTURE)
    assert got["category"] == "Scriptures & Sanskrit texts" and got["subcategory"] == "Vedas" and got["filed_by"] == "rules"
    assert got["topics"] and got["summary"] and got["bullets"] is not None


def test_a_site_files_an_item_whose_words_are_missing():
    got = reservoir._save("a" * 16, {"title": "Chapter 4", "kind": "page", "url": "https://vedabase.io/en/x",
                                      "source": "vedabase.io", "project": "", "status": "link only", "reason": "x"})
    assert got["category"] == "Scriptures & Sanskrit texts" and got["summary"] == ""


def test_accents_do_not_stop_a_match():
    assert li.classify("Yājñavalkya Smṛti", "", "", "")["category"] == "Scriptures & Sanskrit texts"


def test_nothing_that_fits_goes_to_other():
    assert li.classify("Quarterly budget", "", "", "invoices and totals")["category"] == li.OTHER


def test_text_in_an_old_hindi_font_is_not_summarised():
    got = add("Old font page", GARBLED)
    assert got["summary"] == "" and got["topics"] == [] and "old Hindi font" in got["note"]
    assert not li.garbled(SCRIPTURE) and not li.garbled("शिव मंदिर की चौखट " * 80)


def test_a_search_looks_on_the_fitting_shelf_first():
    add("Veda page", SCRIPTURE)
    add("Spiti page", TRAVEL)
    add("Naga page", FOLK)
    found = reservoir.find("kunzum pass chandratal road trip", 5)
    assert found["searched"] == ["Himalayan places & travel"]
    assert found["hits"] and {h["category"] for h in found["hits"]} == {"Himalayan places & travel"}


def test_a_chosen_shelf_is_never_widened():
    add("Veda page", SCRIPTURE)
    add("Spiti page", TRAVEL)
    found = reservoir.find("atharvaveda hymn", 5, category="Himalayan places & travel")
    assert found["hits"] == [] and found["searched"] == ["Himalayan places & travel"] and not found["widened"]


def test_a_thin_shelf_is_topped_up_from_the_rest_of_the_library():
    add("Naga page", FOLK)
    add("Veda page", SCRIPTURE + " the naga serpent in the veda.")
    found = reservoir.find("naga serpent legend", 8, per_item=1)
    assert {h["title"] for h in found["hits"]} == {"Naga page", "Veda page"} and found["widened"]


def test_a_question_that_points_nowhere_searches_everything():
    add("Veda page", SCRIPTURE)
    found = reservoir.find("hymn amulet", 3, category=None)
    assert found["hits"] and reservoir.search("hymn amulet", 3)


def test_the_same_answers_as_searching_everything():
    for i in range(6):
        add(f"Spiti {i}", TRAVEL + f" unique{i}")
        add(f"Veda {i}", SCRIPTURE + f" unique{i}")
    narrow = {h["id"] for h in reservoir.find("kunzum chandratal trip", 8)["hits"]}
    docs = [{**m, "text": p} for m in reservoir.listing() for p in reservoir._passages(reservoir.text(m["id"]))]
    from app.intelligence import retrieval
    everything = {docs[i]["id"] for _, i in retrieval._in_code(reservoir._query("kunzum chandratal trip"), docs)[:16]}
    assert narrow <= everything


def test_you_can_move_an_item_and_it_stays_there():
    got = add("Spiti page", TRAVEL)
    li.move(got["id"], "Folklore & legends", "Local legends")
    li.organize(everything=True)
    kept = reservoir.get(got["id"])
    assert kept["category"] == "Folklore & legends" and kept["filed_by"] == "you"
    with pytest.raises(ValueError):
        li.move(got["id"], "No such shelf")
    with pytest.raises(ValueError):
        li.move(got["id"], "Folklore & legends", "No such sub-shelf")


def test_an_old_record_without_a_card_is_filed_on_first_search():
    item = reservoir._id("old")
    (reservoir.DIR / "items").mkdir(parents=True)
    (reservoir.DIR / "text").mkdir()
    (reservoir.DIR / "text" / f"{item}.txt").write_text(TRAVEL, encoding="utf-8")
    reservoir.write_meta({"id": item, "title": "Old", "kind": "page", "url": "", "source": "", "project": "",
                          "status": "saved", "reason": "", "added_at": 1.0, "words": 150})
    assert reservoir.find("kunzum chandratal", 3)["hits"] and reservoir.get(item)["category"] == "Himalayan places & travel"


def test_the_shelves_list_counts_and_topics():
    add("Spiti page", TRAVEL)
    shelf = {s["name"]: s for s in li.shelves()}["Himalayan places & travel"]
    assert shelf["count"] == 1 and shelf["topics"] and any(s["name"] == "Spiti & Lahaul" for s in shelf["subs"])


def test_the_page_lists_shelves_and_filters_by_one():
    from fastapi import HTTPException

    from app.api import reservoir_api as api
    add("Spiti page", TRAVEL)
    add("Veda page", SCRIPTURE)
    got = api.library(category="Folklore & legends")
    assert got["shown"] == 0 and any(s["count"] for s in got["shelves"])
    travel = api.library(q="kunzum chandratal", category="Himalayan places & travel")
    assert travel["hits"] and travel["shown"] == 1 and travel["searched"] == ["Himalayan places & travel"]
    with pytest.raises(HTTPException) as bad:
        api.library(category="Nonsense")
    assert bad.value.status_code == 422
    moved = api.put_on_shelf(travel["items"][0]["id"], api.Shelf(category="Folklore & legends"))
    assert moved["filed_by"] == "you"
    with pytest.raises(HTTPException) as gone:
        api.put_on_shelf("0123456789abcdef", api.Shelf(category="Other"))
    assert gone.value.status_code == 404


def test_the_chat_tool_takes_a_shelf():
    from app.bhim import tools
    add("Spiti page", TRAVEL)
    ctx = type("Ctx", (), {"log": lambda self, m: None})()
    fn = getattr(tools.search_library, "__wrapped__", None) or getattr(tools.search_library, "fn", tools.search_library)
    got = fn(ctx, "kunzum chandratal trip")
    assert got["ok"] and got["searched"] == ["Himalayan places & travel"] and got["result"]
    assert fn(ctx, "kunzum chandratal trip", "Folklore & legends")["result"] == "Nothing saved on this yet."
