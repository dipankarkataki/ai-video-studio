"""Spend tracking, the voice cache, the Advisor and automatic fixes."""
from types import SimpleNamespace

from app.api import approvals, editing, projects
from app.api.schemas import NewProject
from app.core import costs
from app.studio import storage


def new(**kw):
    kw.setdefault("topic", "owls at night")
    kw.setdefault("duration_min", 0.5)
    kw.setdefault("research", False)
    return projects.create(NewProject(**kw))["slug"]


# ---------------------------------------------------------------- spend

def test_ledger_records_every_call_against_its_project(studio):
    def resp():
        return SimpleNamespace(usage_metadata=SimpleNamespace(
            prompt_token_count=1000, candidates_token_count=1120, thoughts_token_count=0,
            tool_use_prompt_token_count=0))

    class Models:
        def generate_content(self, model, contents, config=None):
            return resp()

        def generate_content_stream(self, model, contents, config=None):
            yield resp()

    client = SimpleNamespace(models=Models())
    costs.wrap_client(client)
    costs.project.set("demo")
    client.models.generate_content(model="gemini-nano-banana-2.1", contents="x")  # one 1K image
    list(client.models.generate_content_stream(model="gemini-4-carbon", contents="x"))
    s = costs.summary()
    assert s["calls"] == 2 and s["by_project"]["demo"] > 0
    assert 0.03 < s["by_kind"]["image"] < 0.04          # ≈ $0.034 per 1K image
    assert costs.summary(project_slug="demo")["calls"] == 2


# ---------------------------------------------------------------- voice cache

def test_unchanged_lines_reuse_their_recording(studio):
    slug = new()
    studio.wait(slug)
    approvals.approve_script(slug)
    studio.wait(slug)
    first = len(studio.tts_calls)
    assert first == 3                                    # one line per scene

    editing.change_scene(slug, 2, editing.SceneEdit(narration_hi="बदली हुई पंक्ति। " * 3))
    studio.wait(slug)
    assert len(studio.tts_calls) == first + 1            # only the changed line was recorded again

    approvals.rerecord_scene(slug, 1)                    # explicit re-record → a fresh take
    studio.wait(slug)
    assert len(studio.tts_calls) == first + 2


# ---------------------------------------------------------------- the Advisor

def test_advisor_suggests_and_offers_fixes(studio):
    slug = new(duration_min=10)                          # the fake script is far shorter than 10 minutes
    studio.wait(slug)
    tips = projects.get(slug)["advice"]
    keys = {t["key"]: t for t in tips}
    assert "length" in keys and keys["length"]["action"]["url"].endswith("/script/revise")
    assert any(k.startswith("ai-") for k in keys)       # the AI review of the draft is shown
    assert storage.load(slug)["review"]["issues"]


def test_mistakes_are_fixed_automatically(studio):
    slug = new(voice="NoSuchVoice", genre="not-a-genre", channel_id="gone123")
    d = studio.wait(slug)
    titles = [f["title"] for f in d["autofixes"]]
    assert any("Voice" in t for t in titles) and any("genre" in t for t in titles)
    assert any("channel" in t for t in titles)
    assert d["settings"]["voice"] != "NoSuchVoice" and d["stage"] == "script"
    assert any(t["level"] == "fixed" for t in projects.get(slug)["advice"])


def test_factual_video_without_research_is_flagged(studio):
    slug = new(genre="history", research=False)
    studio.wait(slug)
    assert "research" in {t["key"] for t in projects.get(slug)["advice"]}


# ---------------------------------------------------------------- backups and the log

def test_backup_has_the_records_but_no_media_or_keys(studio):
    import zipfile
    from app.studio import backup
    slug = new()
    studio.to_review(slug)
    b = backup.make()
    names = zipfile.ZipFile(backup._dir() / b["name"]).namelist()
    assert f"projects/{slug}/project.json" in names
    assert any(n.startswith(f"projects/{slug}/script/") for n in names)
    assert not any(n.endswith((".wav", ".png", ".mp4", ".env")) for n in names)


def test_project_log_stays_small(studio):
    slug = new()
    studio.wait(slug)
    for i in range(storage.LOG_KEEP + 20):
        storage.log(slug, f"event {i}")
    d = storage.load(slug)
    assert len(d["log"]) == storage.LOG_KEEP
    assert (storage.project_dir(slug) / "log-archive.jsonl").read_text().count("\n") >= 20
