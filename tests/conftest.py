"""Shared test setup: every AI call is faked (no network, no cost); FFmpeg and the files are real.

Each test gets its own empty projects folder. `studio` gives helpers to wait for background jobs and to walk a
project through the approval steps.
"""
import json
import os
import random
import sys
import subprocess
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

import tempfile

# tests never read or write the studio's real settings (set before app.core.config is imported)
os.environ["STUDIO_SETTINGS_FILE"] = str(Path(tempfile.mkdtemp(prefix="studio-test-settings-")) / "settings.json")
# ... nor the real projects: a background job that outlives its test must still land in a temporary folder
os.environ["PROJECTS_DIR"] = tempfile.mkdtemp(prefix="studio-test-projects-")

from app.core import config, costs, logs
from app.ai import gemini, llm, voices
from app.pipeline import jobs
from app.studio import dialogue, storage
from app.media import sfx
from app.pipeline import voice as pipeline_voice

logs.LOG_DIR = Path(tempfile.mkdtemp(prefix="studio-test-logs-"))   # tests never write into the studio's real log


def _never_the_real_workspace() -> None:
    """Every folder the studio writes to is moved to a temporary one for the whole test session. A per-test patch is
    undone when its test ends; this one is not, so even a job still running then cannot touch your real data."""
    import importlib
    root = Path(tempfile.mkdtemp(prefix="studio-test-workspace-"))
    for name, attr, leaf in (
            ("app.core.costs", "DIR", "costs"), ("app.core.metrics", "FILE", "metrics.json"),
            ("app.core.provider_health", "FILE", "provider-health.json"),
            ("app.core.tasks", "FILE", "agent-tasks.json"), ("app.core.remote", "DIR", "remote"),
            ("app.bhim.store", "SESSIONS", "bhim-sessions"), ("app.bhim.skillbook", "FILE", "skillbook.json"),
            ("app.ai.picture_memory", "DIR", "picture-memory"), ("app.pipeline.voice", "SHARED_LINES", "voice-memory"),
            ("app.studio.channels", "DIR", "channels"), ("app.studio.youtube", "DIR", "youtube"),
            ("app.studio.growth", "DIR", "growth"), ("app.studio.playbook", "DIR", "playbook"),
            ("app.studio.guidelines", "DIR", "guidelines"), ("app.studio.lessons", "DIR", "train-data"),
            ("app.studio.references", "DIR", "references"), ("app.studio.calibration", "FILE", "calibration.json"),
            ("app.studio.doctor", "FILE", "doctor.json"), ("app.studio.tracking", "SPOOL", "spool.jsonl"),
            ("app.studio.quality", "FAILURES", "script-failures.jsonl"), ("app.media.disclaimer", "CACHE", "disclaimers"), ("app.studio.reservoir", "DIR", "reservoir"), ("app.media.score", "DIR", "studio-music")):
        module = importlib.import_module(name)
        assert hasattr(module, attr), f"{name}.{attr}"
        path = root / leaf
        if "." not in leaf:
            path.mkdir(parents=True, exist_ok=True)
        setattr(module, attr, path)


def _own_voice_cache(folder: Path) -> Path:
    """A voice list of the tests' own, with the classic voices and dated now: nothing has to be fetched, and the
    real workspace/voices.json is neither read nor written."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "voices.json"
    path.write_text(json.dumps({"at": time.time(), "voices": [
        {"id": v, "name": v, "gender": "neutral", "hindi": False, "fit": {}, "trait": "", "age": None, "dialect": "",
         "lang": "en-US"} for v in config.GEMINI_VOICES]}), encoding="utf-8")
    return path


_never_the_real_workspace()
voices.CACHE = _own_voice_cache(Path(tempfile.mkdtemp(prefix="studio-test-voices-")))   # also for late threads


# A video's queue is gone only when its worker has finished everything, hooks included. Tests wait for exactly that.
_finished = threading.Condition()
_drain = jobs.QUEUE._drain


def _drain_then_tell(key: str) -> None:
    try:
        _drain(key)
    finally:
        with _finished:
            _finished.notify_all()


jobs.QUEUE._drain = _drain_then_tell

TTS_CALLS: list = []
IMAGE_CALLS: list = []


def ff(*a):
    subprocess.run([config.FFMPEG, "-y", "-loglevel", "error", *a], check=True)


def fake_tts(text, voice, out):
    TTS_CALLS.append((voice, text))
    out.parent.mkdir(parents=True, exist_ok=True)
    secs = 1 + len(text) / 40
    ff("-f", "lavfi", "-i", f"sine=frequency={200 + hash(voice) % 400}:duration={secs:.2f}", "-ar", "24000", "-ac", "1",
       str(out))


def fake_image(prompt, out, refs=None, aspect="16:9", edit=None, fresh=False, size=""):
    IMAGE_CALLS.append({"prompt": prompt, "refs": [str(r) for r in (refs or [])], "fresh": fresh})
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1920, 1080), tuple(random.randint(40, 220) for _ in range(3))).save(out)


def fake_research(*a, **k):
    return {"summary_md": "brief", "facts": [{"id": "F1", "claim": "x", "status": "verified_multiple_sources",
                                              "source_ids": ["S1"]}],
            "sources": [{"id": "S1", "title": "t", "publisher": "p", "date": "", "url": "https://example.org",
                         "supports": "x", "seen_in_search": True}],
            "caveats": [], "conflicts": [], "unverified": [], "sufficient": True, "note_to_user": "ok",
            "search_result_count": 3}


def fake_script(**k):
    return {"title_hi": "उल्लू की कहानी", "title_en": "Owls", "slug_en": "owls", "style_bible": "Pixar-like 3D",
            "characters": [],
            "scenes": [{"narration_hi": f"दृश्य {i} की बात। " * 3, "visual_en": f"visual {i}", "characters": [],
                        "est_seconds": 5, "fact_ids": []} for i in (1, 2, 3)]}


def fake_revise_scenes(script, ids, feedback, **k):
    """A section rewrite that keeps each scene's words (so it joins cleanly), as the real one must."""
    import copy
    from app.ai import llm as _llm
    by = {sc["id"]: sc for sc in script["scenes"]}
    return [{"first": b[0], "last": b[-1], "scenes": [copy.deepcopy(by[i]) for i in range(b[0], b[-1] + 1)]} for b in _llm.scene_blocks(ids)]


def fake_plan_shots(script, specs, genre="", channel_brief=""):
    return {s["scene_id"]: [{"image_prompt_en": f"img {s['scene_id']}-{j}", "motion_prompt_en": "push in",
                             "narration_part": "x", "continuity": ""} for j in range(s["n_shots"])] for s in specs}


def fake_plan(topic, duration_min=None, genre="", notes="", channel_brief="", own_script="", auto_genre=False):
    return {"promise": f"the truth about {topic}", "viewer_intent": "curiosity", "angle": "a fresh angle",
            "audience": "general", "genre": genre or "mystery", "genre_mix": [], "genre_id": genre or "mystery",
            "genre_why": "fits", "minutes": duration_min or 3, "minutes_why": "enough", "research": False,
            "hooks": [{"type": "question", "idea": "a question", "first_line_hi": "क्या आप जानते हैं?"}],
            "best_hook": 0, "structure": [{"at_percent": 0, "beat": "hook", "purpose": "stay"}], "open_loops": [],
            "titles": [{"title_hi": "रहस्य", "why": "curiosity"}], "thumbnail": "a face", "narration": "calm",
            "visual_rules": "", "avoid": [], "next_video": "part two"}


def fake_youtube(*a, **k):
    starts = a[1] if len(a) > 1 else []
    return {"title_options": ["उल्लू"], "title": "उल्लू", "description": "desc",
            "chapters": [{"time": s, "title": f"c{i}"} for i, s in enumerate(starts[:3])], "tags": ["x"],
            "hashtags": ["#x"], "category": "Film", "pinned_comment": "hi", "thumbnail_prompt_en": "x",
            "thumbnail_text_hi": "उल्लू"}


def fake_cast(script, genre, narrator, only_missing=True):
    return {c["id"]: {"voice": "Puck", "why": "test"} for c in script.get("characters", [])
            if not (only_missing and c.get("voice"))}


@pytest.fixture
def studio(tmp_path, monkeypatch):
    TTS_CALLS.clear()
    IMAGE_CALLS.clear()
    monkeypatch.setattr(storage, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(gemini, "tts", fake_tts)
    monkeypatch.setattr(gemini, "image", fake_image)
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: "उल्लू")
    from app import db                       # never touch the real database or workspace from tests
    from app.studio import growth as _growth, youtube as _youtube
    monkeypatch.setenv("DATABASE_URL", "")
    db.reset()
    monkeypatch.setattr(_growth, "DIR", tmp_path / "_growth_ws")
    monkeypatch.setattr(_youtube, "DIR", tmp_path / "_youtube_ws")
    from app.ai import inspect, strategist
    from app.studio import playbook
    monkeypatch.setattr(playbook, "DIR", tmp_path / "_playbook")
    monkeypatch.setattr(strategist, "plan", fake_plan)
    monkeypatch.setattr(inspect, "thumbnail_check", lambda img, titles, promise="": {
        "score": 8, "readable_small": True, "issues": [], "fix_prompt": "", "best_title": titles[0] if titles else "",
        "titles": [{"i": 0, "score": 8, "why": "", "title": titles[0]}] if titles else []})
    monkeypatch.setattr(inspect, "check", lambda *a, **k: {"ok": True, "problems": [], "fix": "",
                                                            "focus": [{"label": "face", "x": 0.4, "y": 0.2, "w": 0.2, "h": 0.3}]})
    monkeypatch.setattr(llm, "research", fake_research)
    monkeypatch.setattr(llm, "generate_script", fake_script)
    monkeypatch.setattr(llm, "revise_scenes", fake_revise_scenes)
    monkeypatch.setattr(llm, "plan_shots", fake_plan_shots)
    monkeypatch.setattr(llm, "design_sound", lambda script, genre, catalog: {
        s["id"]: {"layers": [], "mood": "calm"} for s in script["scenes"]})
    monkeypatch.setattr(llm, "youtube_metadata", fake_youtube)
    monkeypatch.setattr(dialogue, "cast", fake_cast)
    monkeypatch.setattr(sfx, "resolve_many", lambda descs, log=print: {d: None for d in descs})
    monkeypatch.setattr(pipeline_voice, "_spoken_tags", lambda slug, items: [])
    monkeypatch.setattr(llm, "review_script", lambda *a, **k: {"summary": "fine", "issues": [
        {"scene_id": 1, "severity": "warn", "category": "pronunciation", "problem": "'NASA' may be misread",
         "suggestion": "Write नासा"}]})
    from app.ai import intake
    monkeypatch.setattr(intake, "_ai_labels", lambda lines: {})   # tests never call the real AI
    monkeypatch.setattr(costs, "DIR", tmp_path / "_costs")
    from app.ai import picture_memory
    monkeypatch.setattr(picture_memory, "DIR", tmp_path / "_picture_memory")
    from app.studio import doctor
    monkeypatch.setattr(doctor, "FILE", tmp_path / "_doctor.json")
    monkeypatch.setattr(doctor, "start_background", lambda: None)
    import app.main as _main               # no background autopilot/backup loops from the app's start-up in tests
    monkeypatch.setattr(_main, "_start_autopilot", lambda: None)
    monkeypatch.setattr(_main, "_start_revive", lambda: None)
    from app.studio import prefs as _prefs    # settings applied at once, without the start-up thread that could redo it
    monkeypatch.setattr(_main, "_start_db", lambda: _prefs.apply())     # over what a test had set, at any later moment
    from app.studio import backup as _backup
    monkeypatch.setattr(_backup, "start_daily", lambda: None)
    monkeypatch.setattr(config, "BACKUP_DIR", str(tmp_path / "_backups"))
    from app.studio import prefs
    monkeypatch.setattr(prefs, "FILE", tmp_path / "_settings.json")
    from app.bhim import store as bstore
    (tmp_path / "_bhim").mkdir(exist_ok=True)
    monkeypatch.setattr(bstore, "SESSIONS", tmp_path / "_bhim")
    return Studio()


class Studio:
    tts_calls = TTS_CALLS
    image_calls = IMAGE_CALLS

    @staticmethod
    def wait(slug: str, timeout: float = 300) -> dict:
        """Until the video's worker has let go (not only until the saved record says the step is over)."""
        with _finished:
            if not _finished.wait_for(lambda: not jobs.busy(slug), timeout):
                raise TimeoutError(slug)
        try:
            d = storage.load(slug)
        except FileNotFoundError:
            return {}
        assert not d.get("queue") and (d.get("job") or {}).get("state") in ("done", "idle", None), d.get("job")
        return d

    def to_review(self, slug: str) -> dict:
        """Approve every step from the script up to the review of the final video."""
        from app.api import approvals as a
        d = self.wait(slug)
        if d["stage"] == "research":
            a.approve_research(slug)
            d = self.wait(slug)
        a.approve_script(slug)
        self.wait(slug)
        a.approve_voice(slug)
        self.wait(slug)
        a.approve_test_image(slug)
        self.wait(slug)
        a.approve_images(slug)
        d = self.wait(slug)
        if d["stage"] != "review":
            a.use_stills(slug)
            d = self.wait(slug)
        assert d["stage"] == "review", d["stage"]
        return d

    def finish(self, slug: str) -> dict:
        from app.api import approvals as a
        a.approve_final(slug)
        return self.wait(slug)


def project_dir(slug: str) -> Path:
    return storage.project_dir(slug)


class _NoRealAI:
    """Stands in for the Google client: a call a test forgot to fake fails here instead of being sent and billed."""

    def __getattr__(self, name):
        raise RuntimeError("tests never call the real AI")


# Rendering 1080p video is what makes the slow tests slow, and most of them don't care about the picture's size. So
# tests render small and fast; a test about the picture itself is marked `fullsize` and renders as the studio does.
SMALL = (640, 360)


@pytest.fixture(autouse=True)
def _small_renders(request, monkeypatch):
    if request.node.get_closest_marker("fullsize"):
        return
    from app.media import ffmpeg as media
    fast = list(media.V_ENC)
    fast[fast.index("-preset") + 1] = "ultrafast"
    for name, mod in list(sys.modules.items()):
        if not (name == "app" or name.startswith("app.")) or mod is None:
            continue
        if getattr(mod, "WIDTH", None) == 1920:
            monkeypatch.setattr(mod, "WIDTH", SMALL[0])
            monkeypatch.setattr(mod, "HEIGHT", SMALL[1])
        if hasattr(mod, "V_ENC"):
            monkeypatch.setattr(mod, "V_ENC", fast)
        if hasattr(mod, "V_ENC_WORK"):
            monkeypatch.setattr(mod, "V_ENC_WORK", fast)


@pytest.fixture(autouse=True)
def _no_real_ai(monkeypatch):
    monkeypatch.setattr(gemini, "_client", _NoRealAI())


@pytest.fixture(autouse=True)
def _isolated_settings_and_db(tmp_path, monkeypatch):
    """No test may touch the real studio database or the real settings file."""
    from app import db
    from app.studio import prefs
    monkeypatch.setenv("DATABASE_URL", "")
    db.reset()
    monkeypatch.setattr(prefs, "FILE", tmp_path / "_settings.json")
    monkeypatch.setattr(voices, "CACHE", _own_voice_cache(tmp_path / "_voices"))
    monkeypatch.setattr(voices, "_data", None)                  # nothing remembered from an earlier test
    monkeypatch.setattr(config, "ECONOMY_BATCHES", True)        # shipped off; tests exercise the batch code itself
    from app.core import provider_health as _health
    monkeypatch.setattr(_health, "FILE", tmp_path / "_provider-health.json")    # no cooldown carried between tests
    from app.pipeline import voice as _voice
    from app.studio import quality as _quality
    monkeypatch.setattr(_voice, "SHARED_LINES", tmp_path / "_voice_memory")      # test audio must never reach the real voice memory
    monkeypatch.setattr(_quality, "FAILURES", tmp_path / "_evals" / "script-failures.jsonl")   # nor test scripts the real examples
    from app.studio import tracking as _tracking
    monkeypatch.setattr(_tracking, "SPOOL", tmp_path / "_tracking" / "spool.jsonl")    # test runs must never reach the real tracking spool
    from app.studio import lessons as _lessons
    monkeypatch.setattr(_lessons, "DIR", tmp_path / "_train_data")       # nor the real learned mistakes
    from app.studio import calibration as _calibration
    monkeypatch.setattr(_calibration, "FILE", tmp_path / "_calibration.json")          # nor the real length history
    from app.core import remote
    monkeypatch.setattr(remote, "DIR", tmp_path / "_remote")          # never the real devices or audit log
    monkeypatch.setattr(remote, "_REMOTE_PORT", None)
    for store in (remote._nonces, remote._fails):
        store.clear()
    remote._pair.update(hash=None, expires=0.0, tries=0, locked_until=0.0)
    monkeypatch.setattr(remote, "STARTED", time.time() - 5)
    from app.core import tasks
    monkeypatch.setattr(tasks, "FILE", tmp_path / "_agent_tasks.json")
    from app.core import metrics
    monkeypatch.setattr(metrics, "FILE", tmp_path / "_metrics.json")
    metrics.reset()
    from app.bhim import factory, skillbook, tools as btools
    from app.studio import guidelines
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "_guidelines")
    guidelines._cache.clear()
    monkeypatch.setattr(skillbook, "FILE", tmp_path / "_skillbook.json")
    monkeypatch.setattr(factory, "HISTORY", tmp_path / "_agent_history.jsonl")
    monkeypatch.setattr(factory, "CUSTOM_DIR", tmp_path / "_custom_agents")
    monkeypatch.setattr(btools, "TOOLS_DIR", tmp_path / "_tools")
    (tmp_path / "_tools").mkdir(exist_ok=True)
    from app.media import disclaimer
    monkeypatch.setattr(disclaimer, "CACHE", tmp_path / "_disclaimers")
    yield
    db.reset()


@pytest.fixture
def confirms():
    """This test stands for you saying yes when the page asks before replacing approved work (PE2.3)."""
    from app.studio import takes
    tok = takes.CONFIRMED.set(True)
    yield
    takes.CONFIRMED.reset(tok)
