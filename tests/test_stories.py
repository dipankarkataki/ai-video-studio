"""Story scout: discover unique stories → crowding check → full research brief → approve into a video."""
import pytest

from app.ai import llm
from app.studio import growth, ideas, storage, youtube


class R:
    def __init__(self, text):
        self.text, self.candidates = text, []


CAND = {"ideas": [
    {"title_hi": "बरगी के डूबे गाँव की घंटी", "topic_en": "Bell heard from a submerged village in Bargi dam", "search_hi": "बरगी डूबा गाँव घंटी",
     "logline": "Fishermen hear a temple bell from a village drowned in 1990", "genre": "mystery", "kind": "folklore",
     "region": "Jabalpur, MP", "why_unique": "local legend, no videos", "sources": ["https://example.org/bargi"]},
    {"title_hi": "भानगढ़ का किला", "topic_en": "Bhangarh fort", "search_hi": "भानगढ़", "logline": "the famous fort",
     "genre": "horror", "kind": "folklore", "region": "Rajasthan", "why_unique": "-", "sources": []}]}
DIVE = {"story": {"summary_hi": "कहानी…", "summary_en": "Story…", "timeline": ["1990 dam filled", "2004 first report"],
                  "characters": [{"name": "Ramdin", "role": "fisherman"}], "setting": "Bargi reservoir",
                  "facts": [{"claim": "The dam submerged 162 villages", "source": "https://example.org/dam", "status": "verified"},
                            {"claim": "A bell is heard on Amavasya", "source": "villagers", "status": "legend"}],
                  "legend_vs_fact": "The dam is fact; the bell is legend"},
        "video": {"titles_hi": ["डूबे गाँव से आती घंटी"], "hook_hi": "हर अमावस…", "minutes": 25, "episodes": 1,
                  "structure": ["cold open", "history", "the legend", "payoff"], "key_scenes": ["boat at night"],
                  "look": "misty reservoir", "narration": "hushed", "thumbnail": "boat and bell"},
        "impact": {"audience": "mystery lovers", "why_click": "never heard", "why_stay": "real history + legend",
                   "potential": "high", "potential_why": "open topic", "risks": ["don't claim the legend as fact"],
                   "when_to_publish": "before Amavasya"},
        "our_angle": "the real dam history behind the legend"}


@pytest.fixture
def scout(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(growth, "DIR", tmp_path / "_growth")
    monkeypatch.setattr(youtube, "DIR", tmp_path / "_yt")
    monkeypatch.setattr(llm, "_generate", lambda *a, **k: R("notes"))
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: DIVE if "story" in schema["properties"] else CAND)


def test_discover_research_and_approve(scout, monkeypatch):
    data = ideas.discover()
    assert len(data["ideas"]) == 2 and all(i["crowding"]["level"] == "unknown" for i in data["ideas"])   # no YouTube yet

    monkeypatch.setattr(youtube, "connected", lambda: True)                       # with YouTube: crowded ones go last
    monkeypatch.setattr(ideas, "_youtube_crowding", lambda q: {"level": "crowded" if "भानगढ़" in q else "open", "similar": []})
    data = ideas.discover()
    assert data["ideas"][0]["title_hi"].startswith("बरगी") and data["ideas"][-1]["crowding"]["level"] == "crowded"

    iid = data["ideas"][0]["id"]
    d = ideas.deep_dive(iid, None)
    assert d["state"] == "done" and d["video"]["minutes"] == 15                    # capped at 15 minutes
    assert ideas.get(iid)["story"]["facts"][1]["status"] == "legend"
    slug = ideas.approve(iid)
    p = storage.load(slug)
    assert "Bargi" in p["settings"]["notes"] or "dam" in p["settings"]["notes"]
    assert p["brief"]["from_idea"] == iid and p["brief"]["hooks"][0]["first_line_hi"] == "हर अमावस…"
    assert ideas.get(iid)["made"] == slug


def test_crowding_levels(monkeypatch):
    calls = []

    def fake_get(url, **params):
        calls.append(url)
        if url.endswith("/search"):
            return {"items": [{"id": {"videoId": f"v{i}"}} for i in range(5)]}
        return {"items": [{"id": f"v{i}", "snippet": {"title": "t", "channelTitle": "c", "publishedAt": "2024-01-01T00:00:00Z"},
                           "statistics": {"viewCount": str(v)}} for i, v in enumerate([900_000, 400_000, 150_000, 2_000, 10])]}
    monkeypatch.setattr(youtube, "_get", fake_get)
    c = ideas._youtube_crowding("भानगढ़")
    assert c["level"] == "crowded" and c["similar"][0]["views"] == 900_000
