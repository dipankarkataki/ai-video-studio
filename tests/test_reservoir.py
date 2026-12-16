"""The knowledge library: what is kept, what is left alone, and research looking there first. No network."""
import urllib.error

import pytest

from app.ai import llm
from app.studio import reservoir
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

PAGE = ("<html><head><title>Rudraksha</title></head><body><nav>menu</nav><p>" + "rudraksha bead japa mala shiva purana "
        * 20 + "</p><script>var x = 'secret';</script></body></html>")
REAL_RESEARCH = llm.research


@pytest.fixture(autouse=True)
def shelf(monkeypatch, tmp_path):
    monkeypatch.setattr(reservoir, "DIR", tmp_path / "reservoir")      # an empty library for every test


def site(monkeypatch, pages: dict, robots: str = ""):
    def fake(url):
        if url.endswith("/robots.txt"):
            return url, "text/plain", "utf-8", robots.encode()
        got = pages[url]
        if isinstance(got, int):
            raise urllib.error.HTTPError(url, got, "no", {}, None)
        return url, "text/html", "utf-8", got.encode()
    monkeypatch.setattr(reservoir, "_open", fake)
    monkeypatch.setattr(reservoir, "_public", lambda url: True)


def test_an_open_page_is_saved_without_its_menus_and_scripts(studio, monkeypatch):
    site(monkeypatch, {"https://a.example/r": PAGE})
    got = reservoir.capture("https://a.example/r")
    words = reservoir.text(got["id"])
    assert got["status"] == "saved" and got["title"] == "Rudraksha" and "shiva purana" in words
    assert "menu" not in words and "secret" not in words
    assert reservoir.capture("https://a.example/r#top")["id"] == got["id"] and len(reservoir.listing()) == 1


@pytest.mark.parametrize("page, robots", [
    (PAGE, "User-agent: *\nDisallow: /"), (402, ""), (403, ""),
    (PAGE.replace("<head>", '<head><meta name="robots" content="noarchive">'), ""),
    (PAGE + '<script type="application/ld+json">{"isAccessibleForFree": false}</script>', "")])
def test_what_a_site_holds_back_stays_a_link(studio, monkeypatch, page, robots):
    site(monkeypatch, {"https://a.example/r": page}, robots)
    got = reservoir.capture("https://a.example/r")
    assert got["status"] == "link only" and got["reason"] and not reservoir.text(got["id"])


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/api", "http://10.77.0.1/", "http://192.168.1.1/", "file:///etc/hosts"])
def test_this_computer_and_the_home_network_are_never_read(url):
    assert not reservoir._public(url)


def two_books():
    reservoir.add_file("shiva.txt", ("rudraksha beads japa mala shiva purana. " * 30).encode())
    reservoir.add_file("garuda.txt", ("rudraksha gemstones planets remedy. " * 30).encode())


def test_search_finds_your_books_and_a_research_note_proves_nothing(studio):
    reservoir.add_note("my notes", "rudraksha beads japa gemstones planets", "research brief")
    assert reservoir.search("rudraksha japa") and not reservoir.search("rudraksha japa", evidence_only=True)
    two_books()
    have = reservoir.for_research("rudraksha japa gemstones planets")
    assert have["covered"] and len(have["sources"]) == 2 and have["sources"][0]["url"].startswith("library:")
    assert not reservoir.for_research("black holes event horizon")["covered"]


def research(monkeypatch, topic: str) -> dict:
    sent = {}
    brief = {"summary_md": "s", "facts": [], "sources": [], "sufficient": True}

    class Answer:
        text, candidates = "notes", []

    def generate(user, system, effort, **kw):
        sent.update(user=user, web="tools" in kw)
        return Answer()

    monkeypatch.setattr(llm, "_generate", generate)
    monkeypatch.setattr(llm, "_json", lambda *a, **k: dict(brief))
    sent["brief"] = REAL_RESEARCH(topic, 3, "")
    return sent


def test_research_uses_the_library_and_skips_the_web_when_it_is_enough(studio, monkeypatch):
    two_books()
    got = research(monkeypatch, "rudraksha japa gemstones planets")
    assert not got["web"] and "SAVED MATERIAL" in got["user"] and got["brief"]["from_library"] == 2


def test_research_goes_to_the_web_when_the_library_is_not_enough(studio, monkeypatch):
    two_books()
    with pytest.raises(RuntimeError, match="no sources"):       # the fake web finds nothing and nothing saved fits
        research(monkeypatch, "black holes event horizon")


def test_the_page_adds_and_searches(studio, web):
    assert web.post("/api/reservoir/upload", files={"file": ("a.txt", b"the lamp at the gate burns all night")}).status_code == 200
    assert web.post("/api/reservoir/upload", files={"file": ("a.exe", b"x")}).status_code == 422
    assert web.post("/api/reservoir/link", json={"url": "ftp://x.example/a"}).status_code == 422
    assert web.get("/api/reservoir?q=lamp").json()["hits"][0]["title"] == "a.txt"
    assert web.get("/api/reservoir/0000000000000000").status_code == 404
