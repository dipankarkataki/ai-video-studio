"""From the platform review: web links only, a media backup, smaller research results, and checks on AI output."""
import shutil
import subprocess
from pathlib import Path

import pytest

from app.core import config
from app.studio import media_backup, storage, story_pipeline, storybooks

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_link_in_a_reply_can_only_open_a_web_page():
    script = r'''
const fs = require("fs"); const read = (f) => fs.readFileSync(f, "utf8");
const core = read("static/js/core.js"), bhim = read("static/bhim.js");
const cut = (s, from, to) => s.slice(s.indexOf(from), s.indexOf(to, s.indexOf(from)));
// eval keeps `const` to itself, so the two helpers are declared with `var`
for (const line of core.split("\n")) if (/^const (safeUrl|esc) =/.test(line)) eval(line.replace("const", "var"));
eval(cut(bhim, "function mdLite", "const bfile"));
const bad = ["javascript:alert%281%29", "JaVaScRiPt:alert", "data:text/html,x", "vbscript:x", "//evil.example"];
const good = ["https://example.com/a", "#p/slug", "/#chat/1"];
console.log(JSON.stringify([bad.map((u) => mdLite(`[x](${u})`)), good.map((u) => mdLite(`[x](${u})`))]));
'''
    import json
    out = subprocess.run([shutil.which("node"), "-e", script], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    bad, good = json.loads(out)
    assert all('href="#"' in x for x in bad)
    assert ['href="https://example.com/a"' in good[0], 'href="#p/slug"' in good[1], 'href="/#chat/1"' in good[2]] == [True] * 3


def test_media_is_copied_once_and_secrets_and_scratch_files_are_not(studio, monkeypatch, tmp_path):
    root = tmp_path / "studio"
    monkeypatch.setattr(config, "ROOT", root)
    monkeypatch.setattr(storage, "PROJECTS_DIR", root / "projects")
    for rel in ("projects/a/video/final.mp4", "projects/a/work/tmp.mp4", "projects/a/.env",
                "workspace/youtube/tokens/token.json", "workspace/reservoir/index.db", "workspace/storybooks/text/b.txt"):
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 10)
    dest = tmp_path / "drive"
    dest.mkdir()
    assert media_backup.run(str(dest)).startswith("2 file(s)")
    assert sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()) == [
        "projects/a/video/final.mp4", media_backup.NOTE, "workspace/storybooks/text/b.txt"]
    assert media_backup.run(str(dest)).startswith("0 file(s)")                 # nothing changed: nothing copied
    (root / "projects/a/video/final.mp4").write_bytes(b"y" * 20)
    assert media_backup.run(str(dest)).startswith("1 file(s)") and media_backup.last()["copied"] == 1


def test_the_backup_folder_must_be_outside_the_studio(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ROOT", tmp_path / "studio")
    (tmp_path / "studio" / "projects").mkdir(parents=True)
    for bad in ("", "relative/path", str(tmp_path / "nowhere"), str(tmp_path / "studio" / "projects"), str(tmp_path)):
        with pytest.raises(ValueError):
            media_backup.target(bad)


def test_agents_get_only_the_sources_their_facts_cite():
    from app.bhim import tools
    brief = {"facts": [{"claim": "c", "sources": ["S2"]}], "conflicts": [], "summary_md": "see S3",
             "sources": [{"id": f"S{n}", "title": "t", "url": "https://x", "supports": "long note", "date": ""}
                         for n in range(1, 30)]}
    assert [s["id"] for s in tools._cited(brief)] == ["S2", "S3"]
    assert set(tools._cited(brief)[0]) == {"id", "title", "url"}


def test_finding_story_starts_sends_only_the_start_of_each_line():
    lines = ["The Silver Pots", "word " * 100]
    chunk = next(story_pipeline._chunks(lines))
    assert chunk.startswith("0| The Silver Pots\n1| word") and len(chunk) < 130 and chunk.endswith("…")


def test_a_story_of_the_wrong_length_or_language_is_flagged():
    assert storybooks.output_problems("कहानी " * 450, 3, "horror") == []
    short = storybooks.output_problems("कहानी " * 20, 5, "horror")
    assert len(short) == 1 and "were asked for" in short[0]
    assert any("not in Hindi" in p for p in storybooks.output_problems("a story " * 200, 3, "horror"))
    assert storybooks.output_problems("a story " * 200, 3, "horror", "English") == []


def test_your_title_wishes_reach_the_writer_and_outrank_lessons(monkeypatch):
    from app.ai import llm
    seen = {}
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: seen.update(user=user) or {"titles": [
        {"title_hi": "काला तालाब", "title_hinglish": "kala talab", "why": "w"}]})
    script = {"title_hi": "क", "title_en": "k", "scenes": [{"narration_hi": f"scene {n} " + "x " * 50} for n in range(7)]}
    assert llm.title_ideas(script, wish="about the statue")[0]["title_hi"] == "काला तालाब"
    assert "no question titles" in seen["user"] and "follow this first): about the statue" in seen["user"]
    assert "scene 6" in seen["user"]                                      # the whole story, not only its opening
