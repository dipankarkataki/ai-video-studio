"""No "apply this fix" suggestion may send you round a loop: a paid rewrite is offered once per point."""
from app.ai import llm
from app.api import approvals, projects
from app.api.schemas import Feedback, NewProject
from app.studio import advisor, fixes, part_labels, storage

# the wording of the four real checks that looped: different every time, the quoted line the same
FIRST = ("Apply these fixes from the script check, and keep everything else as it is:\n- Scene 2: Opening Scene 2 with "
         "'Yeh is kahani ka bhaag do hai' breaks immersive storytelling. -> Cut 'यह इस कहानी का भाग दो है।' entirely.")
AGAIN = ("Scene 2 still starts with 'Yeh is kahani ka bhaag do hai.' despite previous editorial feedback; announcing the "
         "part number snaps the viewer out.")


def _scene(i, text):
    return {"id": i, "narration_hi": text, "visual_en": f"picture {i}", "characters": [],
            "beats": [{"kind": "line", "speaker": "narrator", "text_hi": text, "emotion": ""}]}


def _issue(sid, problem, category="hook", suggestion="Change it."):
    return {"scene_id": sid, "severity": "important", "category": category, "problem": problem, "suggestion": suggestion}


def _draft(issues, risks=(), revisions=(), title="t"):
    return {"slug": "v", "stage": "script", "settings": {"genre": "horror", "duration_min": 0}, "script_version": 2,
            "script": {"title_hi": title, "characters": [], "scenes": [_scene(1, "पहली बात।"), _scene(2, "दूसरी बात।")]},
            "revisions": list(revisions),
            "review": {"version": 2, "issues": list(issues), "impact": {"overall": 70, "drop_risks": list(risks)}}}


def _buttons(d):
    return {t["key"]: t for t in advisor.review(d) if t["action"] and t["action"]["url"].endswith("/script/revise")}


def test_a_point_already_asked_for_is_recognised_however_it_is_worded():
    asked = [{"feedback": FIRST}]
    assert fixes.tried(asked, 2, AGAIN)
    assert fixes.tried(asked, 2, "Meta lines lose viewers.", line="यह इस कहानी का भाग दो है।")      # a drop risk's line
    assert not fixes.tried(asked, 1, AGAIN)                                                        # another scene
    assert not fixes.tried(asked, 2, "Scene 2 explains three Sanskrit terms at once.")             # another point
    from_risk_card = [{"feedback": "Improve viewer retention. Scene 10: Dense comparison of hymns loses viewers → "
                                   "Say it with energy. | Scene 11: Too many names → Keep one."}]
    assert fixes.tried(from_risk_card, 10, "Dense comparison of hymns loses viewers")
    assert fixes.tried(from_risk_card, 11, "Too many names") and not fixes.tried(from_risk_card, 10, "Too many names")


def test_a_point_that_came_back_is_shown_but_offers_no_paid_button(studio):
    d = _draft([_issue(2, AGAIN), _issue(1, "The opening has no hook.")], revisions=[{"feedback": FIRST}])
    buttons = _buttons(d)
    assert "ai-0" not in buttons and "ai-1" in buttons and "ai-all" not in buttons
    tip = next(t for t in advisor.review(d) if t["key"] == "ai-0")
    assert fixes.TRIED in tip["detail"]                                        # still shown, with the reason
    assert all("kahani ka bhaag" not in b["action"]["body"]["feedback"] for b in buttons.values())


def test_a_rule_check_button_is_also_offered_only_once(studio):
    d = _draft([])
    d["settings"]["duration_min"] = 5
    before = _buttons(d)["length"]["action"]["body"]["feedback"]
    d["revisions"] = [{"feedback": before}]
    assert "length" not in _buttons(d)


def test_a_suggestion_about_a_scene_you_changed_since_offers_no_button(studio):
    d = _draft([])
    d["review"]["issues"] = fixes.stamp(d["script"], [_issue(2, "Too slow here."), _issue(1, "No hook.")])
    assert set(_buttons(d)) >= {"ai-0", "ai-1", "ai-all"}
    d["script"]["scenes"][1] = _scene(2, "मैंने इसे खुद बदल दिया।")
    buttons = _buttons(d)
    assert "ai-0" not in buttons and "ai-1" in buttons
    assert any(t["key"] == "recheck" for t in advisor.review(d))


def test_an_older_check_whose_quoted_line_is_gone_is_stale_and_keeps_its_places(studio):
    d = _draft([_issue(2, AGAIN)], risks=[{"scene_id": 1, "why": "a", "fix": "b", "line_hi": "पहली बात।"},
                                          {"scene_id": 2, "why": "c", "fix": "d", "line_hi": "यह इस कहानी का भाग दो है।"}])
    got = fixes.review(d)
    assert got["issues"][0]["stale"]
    assert [r["stale"] for r in got["impact"]["drop_risks"]] == [False, True]      # same order: a click names a number
    assert "stale" not in d["review"]["issues"][0]                                 # nothing stored is changed


def test_what_the_studio_writes_is_never_asked_of_the_writer(monkeypatch):
    monkeypatch.setattr(storage, "load", lambda slug: {"series": {"publish_as": "episodes"}})
    d = _draft([], title="चंद्रताल | एपिसोड 2: झील का आईना • भाग 1")
    d.update(topic="चंद्रताल - Episode 2: झील का आईना", part_of={"id": "main", "k": 1, "n": 2})
    part_labels.apply(d, d["script"], 140)
    fixed = fixes.fixed_by_studio(d)
    assert set(fixed) == {"title", "closing"} and all(v in fixes.locked_note(d) for v in fixed.values())
    assert fixes.locked(fixed, _issue(None, "The title breaks the channel's title rule.", suggestion="Retitle it."))
    assert fixes.locked(fixed, _issue(2, "Ends on an announcement.", suggestion=f"Delete '{fixed['closing']}'"))
    assert not fixes.locked(fixed, _issue(None, "The title promises a cure.", category="safety"))     # never hidden
    assert not fixes.locked(fixed, _issue(2, "Too slow here."))
    assert not fixes.locked(fixes.fixed_by_studio(_draft([])), _issue(None, "Weak title."))            # your own title: fair


def test_a_rewrite_that_changes_nothing_is_not_saved_or_checked_again(studio, monkeypatch):
    slug = projects.create(NewProject(topic="an owl story", duration_min=0.5, research=False))["slug"]
    before = studio.wait(slug)
    checks = []
    monkeypatch.setattr(llm, "review_script", lambda *a, **k: checks.append(1) or {"summary": "", "issues": []})

    approvals.revise_script(slug, Feedback(feedback="- Scene 2: Cut 'the line that will not go' -> cut it", scenes=[2]))
    d = studio.wait(slug)

    assert d["script_version"] == before["script_version"] and d["script"] == before["script"]      # left as it was
    assert not checks, "no second paid check for a draft that did not change"
    assert d["revisions"][-1]["unchanged"] and "changed nothing" in d["job"]["warnings"]
    assert d["review"] == before["review"]
    assert fixes.tried(d["revisions"], 2, "'the line that will not go' is still there")


def test_the_checker_is_told_and_its_points_about_studio_lines_are_dropped(studio, monkeypatch):
    slug = projects.create(NewProject(topic="an owl story", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    monkeypatch.setattr(fixes, "fixed_by_studio", lambda d: {"closing": "आगे की कहानी देखिए भाग दो में।"})
    told = {}

    def check(script, genre, settings, research, channel_brief="", **k):
        told["brief"] = channel_brief
        return {"summary": "", "issues": [_issue(1, "Delete 'आगे की कहानी देखिए भाग दो में।'"), _issue(2, "Too slow.")],
                "impact": {"overall": 60, "drop_risks": [{"scene_id": 2, "why": "slow", "fix": "trim"}]}}

    monkeypatch.setattr(llm, "review_script", check)
    storage.update(slug, lambda x: x.__setitem__("passed_scenes", []))     # as for a draft no check has passed yet
    projects.review_script_now(slug)
    d = studio.wait(slug)

    assert "SET BY THE STUDIO" in told["brief"]
    assert [x["scene_id"] for x in d["review"]["issues"]] == [2]
    assert d["review"]["issues"][0]["seen"] == d["review"]["impact"]["drop_risks"][0]["seen"]
    shown = projects.get(slug)["review"]["issues"][0]
    assert shown["stale"] is False and shown["tried"] is False
