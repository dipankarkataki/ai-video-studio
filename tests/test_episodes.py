"""Episodes: a separate video that continues an earlier one (story, characters, voices, look)."""
from app.ai import llm
from app.api import approvals, projects
from app.api.schemas import NewProject
from app.studio import dialogue, episodes, storage

from conftest import IMAGE_CALLS, project_dir

N = {"i": 0}


def script(**k):
    N["i"] += 1
    ep = N["i"]
    cid = "gaurav" if ep == 1 else "gaurav_new"      # the AI may invent another id - it must be mapped back
    return {"title_hi": f"कर्णपिशाचिनी - भाग {ep}", "title_en": "Karnapishachini", "slug_en": f"karna-{ep}",
            "style_bible": f"dark folk horror, episode {ep} style", "characters": [
                {"id": cid, "name": "गौरव", "description_en": f"young villager v{ep}", "gender": "male", "age": "adult",
                 "personality": "desperate"}],
            "scenes": [{"beats": [{"kind": "line", "speaker": "narrator", "text_hi": f"भाग {ep} दृश्य {i}। रात गहरी थी।", "emotion": ""},
                                  {"kind": "line", "speaker": cid, "text_hi": "मुझे और चाहिए!", "emotion": ""}],
                        "visual_en": "village at night", "characters": [cid], "est_seconds": 4, "fact_ids": []} for i in (1, 2)]}


def test_next_episode_continues_story_characters_and_look(studio, monkeypatch):
    N["i"] = 0
    monkeypatch.setattr(llm, "generate_script", script)
    monkeypatch.setattr(dialogue, "cast", lambda script, genre, narrator, only_missing=True: {
        c["id"]: {"voice": "Charon", "why": "t"} for c in script["characters"] if not (only_missing and c.get("voice"))})

    e1 = projects.create(NewProject(topic="कर्णपिशाचिनी", duration_min=0.5, research=False, genre="horror"))["slug"]
    studio.to_review(e1)
    studio.finish(e1)
    kit = sorted(p.name for p in episodes.kit_dir(e1).iterdir())
    assert "style.png" in kit and "char-gaurav.png" in kit          # kept although the working images were deleted
    info = projects.continuity(e1)
    assert info["next_n"] == 2 and info["characters"][0]["name"] == "गौरव" and info["has_look"]

    IMAGE_CALLS.clear()
    e2 = projects.create(NewProject(topic="गौरव की तीसरी कीमत", duration_min=0.5, research=False, genre="horror",
                                    continue_from=e1))["slug"]
    d = studio.wait(e2)
    assert d["episode"]["n"] == 2 and d["episode"]["prev"] == e1 and "Episode 1" in d["episode"]["story"]
    assert "EPISODE 2" in d["settings"]["notes"] and "भाग 1 दृश्य 2" in d["settings"]["notes"]   # how it ended
    assert d["script"]["style_bible"] == "dark folk horror, episode 1 style"
    assert [c["id"] for c in d["script"]["characters"]] == ["gaurav"]                         # same character
    assert {b["speaker"] for s in d["script"]["scenes"] for b in s["beats"]} == {"narrator", "gaurav"}

    approvals.approve_script(e2)
    d = studio.wait(e2)
    assert d["script"]["characters"][0]["voice"] == "Charon"                                  # same voice
    approvals.approve_voice(e2)
    d = studio.wait(e2)
    assert d["style_ref"].startswith("images/style-ref")                                     # same look
    assert (project_dir(e2) / d["style_ref"]).exists()
    assert not any("Character design reference sheet" in c["prompt"] for c in IMAGE_CALLS)   # sheet reused, not redrawn

    e3 = projects.create(NewProject(topic="तीसरा भाग", duration_min=0.5, research=False, genre="horror", continue_from=e2))["slug"]
    d3 = storage.load(e3)
    assert d3["episode"]["n"] == 3 and d3["episode"]["series"] == e1 and "Episode 2" in d3["episode"]["story"]
