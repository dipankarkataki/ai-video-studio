#!/usr/bin/env python3
"""A1: rehearse a whole 15-20 minute drama, with a fake Google, killing the studio on the way. Costs nothing.

    python scripts/rehearsal.py run <empty work folder> [--minutes 18] [--port 8790]

The studio runs from a copy of the code (the working tree) with its own empty projects, sandboxed: no network, no writes
to your data. The real google-genai library talks to a fake Google inside the process, so every request is counted and
every charge goes through the real ledger. The studio is killed (SIGKILL) at five points and restarted; the driver only
does what you would do: approve steps, start the next part, merge, and press Resume where the studio does not.
The report (report.json and on screen) says what was asked for twice, what the ledger holds and what was produced.
"""
import argparse
import base64
import collections
import hashlib
import json
import math
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WPM = 140


# ====================================================================== the fake Google (runs inside the studio's process)

def _fill(schema: dict, depth: int = 0):
    """The smallest answer that satisfies a response schema."""
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        return {k: _fill(v, depth + 1) for k, v in (schema.get("properties") or {}).items()}
    if kind == "array":
        return [] if depth > 1 else [_fill(schema.get("items") or {"type": "string"}, depth + 1)]
    return {"string": "ok", "integer": 1, "number": 0.5, "boolean": False}.get(kind, "ok")


TITLE = "पुराने कुएँ का रहस्य"
HINDI = "रात गहरी थी और गाँव के पुराने कुएँ के पास कोई धीरे धीरे चल रहा था जिसकी आहट किसी ने पहले कभी नहीं सुनी थी".split()
CAST = [{"id": "asha", "name": "आशा", "description_en": "a young woman with a red scarf and a long black braid", "gender": "female",
         "age": "young", "personality": "brave and curious"},
        {"id": "dadu", "name": "दादू", "description_en": "an old man with a white beard and a brown shawl", "gender": "male",
         "age": "old", "personality": "calm and watchful"}]


def _words(rng, n):
    return " ".join(rng.choice(HINDI) for _ in range(n)) + "।"


def _script(prompt: str) -> dict:
    words = int((re.search(r"roughly (\d+) Hindi words", prompt) or [0, 1260])[1])
    rng = random.Random(hashlib.sha256(prompt.encode()).hexdigest())
    n = max(3, round(words / 55))
    scenes = []
    for i in range(n):
        beats = [{"kind": "line", "speaker": "narrator", "text_hi": _words(rng, 25), "emotion": "", "sound_en": "", "volume": 0.5,
                  "pause": 0},
                 {"kind": "line", "speaker": "asha", "text_hi": _words(rng, 15), "emotion": "", "sound_en": "", "volume": 0.5,
                  "pause": 0},
                 {"kind": "line", "speaker": "dadu" if i % 3 else "asha", "text_hi": _words(rng, 15), "emotion": "",
                  "sound_en": "", "volume": 0.5, "pause": 0}]
        scenes.append({"narration_hi": " ".join(b["text_hi"] for b in beats), "visual_en": f"the village at night, moment {i + 1}",
                       "characters": ["asha", "dadu"], "est_seconds": 23, "fact_ids": [], "beats": beats, "space": "none"})
    return {"title_hi": TITLE, "title_en": "The old well", "slug_en": "the-old-well", "style_bible": "soft 3D animation",
            "characters": CAST, "scenes": scenes}


def _shots(prompt: str) -> dict:
    specs = json.loads(prompt.split("Scenes:\n", 1)[1])
    out = []
    for s in specs:
        sid = s["scene_id"]
        out.append({"scene_id": sid, "ledger": {"location": "the old well", "time_of_day": "night", "props": ["a lantern"],
                                                "wardrobe": [{"character": "asha", "outfit": "a red scarf"}]},
                    "shots": [{"image_prompt_en": f"scene {sid} picture {j + 1}: {'wide' if j % 2 else 'close-up'} view at the old well",
                               "motion_prompt_en": "slow push in", "camera": "push_in" if j % 2 else "pan_left",
                               "narration_part": "", "continuity": "", "people_in_frame": ["asha"], "extra_people": 0,
                               "setting": "the old well at night, lantern light", "shot_type": "wide" if j % 2 else "close_up",
                               "angle": "eye_level", "location": "the old well"} for j in range(s["n_shots"])]})
    return {"scenes": out}


def _answer(prompt: str, schema: dict) -> dict:
    props = schema.get("properties") or {}
    if {"title_hi", "characters", "scenes"} <= set(props):
        return _script(prompt)
    if "scenes" in props and "shots" in (props["scenes"].get("items", {}).get("properties") or {}):
        return _shots(prompt)
    if "parts" in props:
        n = int((re.search(r"exactly (\d+) parts", prompt) or [0, 2])[1])
        return {"parts": [{"title_en": f"part {k + 1}", "covers": f"the story, part {k + 1}"} for k in range(n)]}
    if {"summary", "issues", "impact"} <= set(props):
        got = _fill(schema)
        got.update(summary="The draft reads well.", issues=[], flags=[])
        return got
    if "cast" in props:
        ids = re.findall(r'"id": "(\w+)"', prompt.split("Characters to cast:", 1)[-1].split("Voice catalogue:")[0])
        voices = re.findall(r"^- (\S+?):", prompt.split("Voice catalogue:", 1)[-1], re.M)
        return {"cast": [{"id": c, "voice": voices[(i + 3) % max(1, len(voices))] if voices else "Puck", "why": "fits"}
                         for i, c in enumerate(ids)]}
    if "problems" in props and "focus" in props:
        return {"people_seen": 1, "problems": [], "focus": [{"label": "face", "x": 0.4, "y": 0.2, "w": 0.2, "h": 0.3}]}
    if "spoken_direction_clips" in props:
        return {"spoken_direction_clips": []}
    if "verdict" in props:
        got = _fill(schema)
        got.update(verdict="ok", issues=[])
        return got
    if "readable_small" in props:          # the thumbnail check: a good score, or it is rightly drawn again
        got = _fill(schema)
        got.update(score=8, readable_small=True, issues=[])
        return got
    return _fill(schema)


def _picture(seed: str) -> bytes:
    """Every picture clearly its own, so the free duplicate check never asks for a redraw."""
    import io

    from PIL import Image, ImageDraw
    rng = random.Random(seed)
    img = Image.new("RGB", (1920, 1080), tuple(rng.randint(30, 220) for _ in range(3)))
    d = ImageDraw.Draw(img)
    for _ in range(40):
        x, y = rng.randint(0, 1800), rng.randint(0, 1000)
        d.rectangle((x, y, x + rng.randint(60, 500), y + rng.randint(60, 400)), fill=tuple(rng.randint(0, 255) for _ in range(3)))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _speech(text: str) -> bytes:
    """A quiet tone as long as the line would take to say, at a pitch of its own."""
    seconds = max(1.0, len(text.split()) / WPM * 60)
    pitch = 150 + int(hashlib.sha256(text.encode()).hexdigest()[:4], 16) % 300
    one = [int(6000 * math.sin(2 * math.pi * pitch * i / 24000)) for i in range(24000)]
    whole = one * int(seconds) + one[: int((seconds % 1) * 24000)]
    return struct.pack(f"<{len(whole)}h", *whole)


def serve(port: int, log: Path) -> None:
    sys.path.insert(0, str(Path.cwd()))
    os.environ.update(GEMINI_API_KEY="test-key", DATABASE_URL="")
    import httpx2 as httpx

    from app.ai import gemini, voices

    def google(request):
        url = str(request.url)
        body = request.content
        data = json.loads(body or b"{}")
        cfg = data.get("generationConfig") or {}
        texts = [p.get("text", "") for c in data.get("contents", []) for p in c.get("parts", []) if isinstance(p, dict)]
        prompt = "\n".join(t for t in texts if t)
        usage = {"promptTokenCount": 200, "candidatesTokenCount": 300}
        kind = "audio" if "AUDIO" in cfg.get("responseModalities", []) or "tts" in url else \
            "picture" if "IMAGE" in cfg.get("responseModalities", []) else "text" if request.method == "POST" else "lookup"
        entry = {"at": time.time(), "kind": kind, "key": hashlib.sha256(url.encode() + body).hexdigest()[:24], "tail": prompt[-80:]}
        with log.open("a") as f:
            f.write(json.dumps({**entry, "event": "asked"}) + "\n")
        if kind == "lookup":
            return httpx.Response(200, json={})
        if kind == "audio":
            said = re.sub(r"^\[[^\]]*\]\s*", "", prompt.split("\n")[-1])
            part = {"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(_speech(said)).decode()}}
        elif kind == "picture":
            part = {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(_picture(entry["key"])).decode()}}
        else:
            schema = cfg.get("responseJsonSchema") or cfg.get("responseSchema") or {}
            # reading a thumbnail's title back: the words that were asked for, or the studio rightly draws it again
            said = TITLE if "reply NONE" in prompt else "ok"
            part = {"text": json.dumps(_answer(prompt, schema), ensure_ascii=False) if schema else said}
        time.sleep({"text": 4.0, "audio": 0.1, "picture": 0.25}[kind])          # slow enough to be killed in the middle
        with log.open("a") as f:
            f.write(json.dumps({**entry, "at": time.time(), "event": "answered"}) + "\n")
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
                                         "usageMetadata": usage})

    gemini._http_client = lambda: httpx.Client(transport=httpx.MockTransport(google))
    voices.refresh_in_background = lambda: None
    from app.studio import backup, doctor, revive
    backup.start_daily = lambda: None
    doctor.start_background = lambda: None
    revive.SETTLE = 3
    from app import main
    main._start_autopilot = lambda: None
    main._start_db = lambda: None
    import uvicorn
    uvicorn.run(main.app, host="127.0.0.1", port=port, log_level="warning")


# ====================================================================== the driver

class Studio:
    def __init__(self, work: Path, port: int):
        self.work, self.port, self.base = work, port, f"http://127.0.0.1:{port}"
        self.code, self.log, self.proc = work / "code", work / "requests.jsonl", None
        self.kills: list = []                       # when the studio was killed

    def make_copy(self):
        files = []
        for args in (["git", "ls-files"], ["git", "ls-files", "-o", "--exclude-standard"]):
            files += subprocess.run(args, cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
        for name in filter(None, files):
            src = ROOT / name
            if name.startswith(("app/", "static/", "assets/", "fonts/")) and src.is_file():
                (self.code / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, self.code / name)
        for folder in ("projects", "workspace", "logs", "train-data"):
            (self.code / folder).mkdir(parents=True, exist_ok=True)
        shutil.copy2(__file__, self.work / "rehearsal_server.py")

    def start(self):
        cmd = [sys.executable, "-B", str(self.work / "rehearsal_server.py"), "serve", str(self.port), str(self.log)]
        if sys.platform == "darwin":
            profile = self.work / "run.sb"
            profile.write_text('(version 1)\n(allow default)\n(deny network-outbound)\n(allow network-outbound (remote ip "localhost:*"))\n'
                               f'(deny file-write* (subpath "{ROOT}"))\n')
            cmd = ["sandbox-exec", "-f", str(profile), *cmd]
        env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "DATABASE_URL")}
        self.proc = subprocess.Popen(cmd, cwd=self.code, env=env, stdout=open(self.work / "server.log", "a"), stderr=subprocess.STDOUT,
                                     start_new_session=True)
        for _ in range(240):
            try:
                urllib.request.urlopen(self.base, timeout=2)          # noqa: S310 - this computer only
                return
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        raise RuntimeError("the studio did not start - see server.log")

    def kill(self):
        self.kills.append(time.time())
        os.killpg(self.proc.pid, signal.SIGKILL)             # the studio and whatever ffmpeg it was running
        self.proc.wait()

    def call(self, method: str, path: str, body=None):
        req = urllib.request.Request(self.base + path,      # noqa: S310 - this computer only
                                      method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Origin": self.base, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:          # noqa: S310
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()[:400]

    def project(self, slug: str) -> dict:
        return json.loads((self.code / "projects" / slug / "project.json").read_text())

    def asked(self) -> list:
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []


def _idle(d: dict) -> bool:
    return (d.get("job") or {}).get("state") != "running" and not d.get("queue")


KILLS = [("writing the script", lambda s, d: (d.get("job") or {}).get("name") == "script" and (d.get("job") or {}).get("state") == "running"),
         ("recording the voice", lambda s, d: _count(s, "audio") >= 12 and (d.get("job") or {}).get("name") == "voice"),
         ("drawing pictures", lambda s, d: _count(s, "picture") >= 25 and (d.get("job") or {}).get("name") == "images"),
         ("assembling a part", lambda s, d: (d.get("job") or {}).get("name") == "assemble" and "scene" in str((d.get("job") or {}).get("message", "")).lower()),
         ("joining the parts", lambda s, d: (d.get("job") or {}).get("name") == "complete video" and (d.get("job") or {}).get("state") == "running")]


def _count(studio: Studio, kind: str) -> int:
    return sum(1 for e in studio.asked() if e["kind"] == kind and e["event"] == "answered")


NEXT = {"script": "script/approve", "voice": "voice/approve", "test_image": "test-image/approve", "images": "images/approve",
        "review": "final/approve"}


def run(work: Path, minutes: float, port: int) -> int:
    if work.exists() and any(work.iterdir()):
        print(f"{work} is not empty")
        return 2
    work.mkdir(parents=True, exist_ok=True)
    s = Studio(work, port)
    s.make_copy()
    s.start()
    events, started, todo = [], time.time(), list(KILLS)

    def note(text):
        line = f"[{time.time() - started:7.0f}s] {text}"
        events.append(line)
        print(line, flush=True)

    code, got = s.call("POST", "/api/projects", {"topic": "पुराने कुएँ का रहस्य - a village mystery", "genre": "horror",
                                                 "duration_min": minutes, "research": False, "parts_mode": "one",
                                                 "disclaimer": False})
    assert code == 200, got
    main = got["slug"]
    note(f"created {main} ({minutes:g} min)")
    last_state, stuck_since, resumed = None, time.time(), collections.Counter()
    try:
        while True:
            time.sleep(0.4)
            m = s.project(main)
            parts = [p.get("slug") for p in (m.get("series") or {}).get("parts", [])]
            slugs = [x for x in parts if x] + [main]
            docs = {x: s.project(x) for x in slugs}
            state = json.dumps([(x, d.get("stage"), (d.get("job") or {}).get("state"), (d.get("job") or {}).get("name"),
                                 (d.get("job") or {}).get("message")) for x, d in docs.items()]) + str(len(s.asked()))
            if state != last_state:
                last_state, stuck_since = state, time.time()
            if todo:
                found = next(((n, x) for n, when in todo for x, d in docs.items() if when(s, d)), None)
                if found:
                    name, hit = found
                    s.kill()
                    todo[:] = [(n, w) for n, w in todo if n != name]
                    note(f"KILLED while {name} ({hit})")
                    time.sleep(1)
                    s.start()
                    note("restarted")
                    time.sleep(8)                                 # the studio's own resume has its chance first
                    continue
            if m.get("stage") == "done" or (m.get("final") or {}).get("video"):
                if _idle(m):
                    break
            if any(not _idle(d) for d in docs.values()):
                if time.time() - stuck_since > 1800:
                    raise RuntimeError("nothing changed for 30 minutes")
                continue
            acted = False
            for x, d in docs.items():
                job = d.get("job") or {}
                if job.get("state") in ("error", "paused", "stopped"):
                    time.sleep(10)
                    if not _idle(s.project(x)) or (s.project(x).get("job") or {}).get("state") not in ("error", "paused", "stopped"):
                        acted = True
                        break
                    note(f"pressed Resume on {x}: {job.get('message', '')[:120]}")
                    resumed[x, job.get("name")] += 1
                    if resumed[x, job.get("name")] > 3:
                        raise RuntimeError(f"Resume does not get {x} past {job.get('name')}: {job.get('message')}")
                    code, got = s.call("POST", f"/api/projects/{x}/resume")
                    assert code == 200, got
                    acted = True
                    break
                if x == main:
                    continue
                stage = d.get("stage")
                if stage in NEXT:
                    code, got = s.call("POST", f"/api/projects/{x}/{NEXT[stage]}?replace_approved=true")
                    if code == 200:
                        note(f"approved {stage} of {x}")
                        acted = True
                        break
                    note(f"{x} {stage}: {code} {got}")
                elif stage in ("test_video", "clips"):
                    code, got = s.call("POST", f"/api/projects/{x}/use-stills")
                    acted = code == 200
                    break
            if acted:
                continue
            for k, p in enumerate((m.get("series") or {}).get("parts", []), 1):
                if not p.get("slug") and k > 1 and (s.project(parts[k - 2]).get("approvals") or {}).get("script"):
                    code, got = s.call("POST", f"/api/projects/{main}/parts/{k}/start")
                    note(f"started part {k}: {code}")
                    acted = code == 200
                    break
            if not acted and parts and all(parts) and all(docs[x].get("stage") == "done" for x in parts) and not (m.get("final") or {}).get("video"):
                code, got = s.call("POST", f"/api/projects/{main}/parts/merge")
                note(f"merge the parts: {code}")
            if time.time() - stuck_since > 600:
                raise RuntimeError(f"stuck: {state[:600]}")
        report = verify(s, main, events, started, todo)
    finally:
        if s.proc and s.proc.poll() is None:
            s.kill()
    (work / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "events"}, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


def verify(s: Studio, main: str, events: list, started: float, kills_left: list) -> dict:
    m = s.project(main)
    parts = [p["slug"] for p in (m.get("series") or {}).get("parts", [])]
    video = s.code / "projects" / main / str((m.get("final") or {}).get("video", "")).split("?")[0]
    probe = json.loads(subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of",
                                       "json", str(video)], capture_output=True, text=True).stdout or "{}")
    stream = next((x for x in probe.get("streams", []) if x["codec_type"] == "video"), {})
    length = float((probe.get("format") or {}).get("duration") or 0)
    asked = [e for e in s.asked() if e["event"] == "asked" and e["kind"] != "lookup"]
    answered = collections.Counter(e["key"] for e in s.asked() if e["event"] == "answered" and e["kind"] != "lookup")
    twice, lost = collections.Counter(), collections.Counter()
    for key, n in answered.items():
        if n > 1:
            got = [e for e in s.asked() if e["key"] == key and e["event"] == "answered"]
            # an answer that arrived as the studio was killed never reached it: asking again is unavoidable
            at_kill = sum(1 for e in got[:-1] if any(0 <= k - e["at"] < 2.0 for k in s.kills))
            lost[got[0]["kind"]] += at_kill
            if n - 1 > at_kill:
                twice[got[0]["kind"]] += n - 1 - at_kill
    ledger = []
    for f in sorted((s.code / "workspace").rglob("*.jsonl")):
        if f.parent.name == "costs":
            ledger += [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
    holds = collections.defaultdict(list)
    for e in ledger:
        holds[e.get("hold_id") or id(e)].append(e)
    outcomes = collections.Counter((rows[-1].get("outcome") or "recorded") for rows in holds.values())
    docs = {x: s.project(x) for x in [*parts, main]}
    checks = {x: [c["name"] for c in (d.get("final") or {}).get("checks", []) if not c["ok"]] for x, d in docs.items() if x != main}
    missing = [f"{x}:{sh['id']}" for x in parts for sc in docs[x]["script"]["scenes"] for sh in sc.get("shots", [])
               if sh.get("image_status") != "done"]
    missing += [f"{x}:scene {sc['id']} voice" for x in parts for sc in docs[x]["script"]["scenes"] if not sc.get("audio")]
    report = {
        "minutes_of_video": round(length / 60, 2), "size": f"{stream.get('width')}x{stream.get('height')}",
        "video": str(video), "took_minutes": round((time.time() - started) / 60, 1), "parts": len(parts),
        "kills_done": len(KILLS) - len(kills_left), "kills_not_reached": [n for n, _ in kills_left],
        "requests": dict(collections.Counter(e["kind"] for e in asked)), "paid_twice_unexplained": dict(twice),
        "asked_again_because_killed_with_the_answer": dict(+lost),
        "cut_off_by_a_kill": len(asked) - sum(answered.values()),
        "ledger_entries": len(holds), "ledger_outcomes": dict(outcomes),
        "ledger_usd": round(sum(e.get("usd", 0) for e in ledger), 4),
        "shots": sum(len(sc.get("shots", [])) for x in parts for sc in docs[x]["script"]["scenes"]),
        "missing": missing, "failed_checks": checks, "events": events,
    }
    report["passed"] = bool(15 <= report["minutes_of_video"] <= 20 and report["size"] == "1920x1080" and not kills_left
                            and not missing and not twice and len(holds) == len(asked)
                            and outcomes.get("reserved", 0) == report["cut_off_by_a_kill"] + sum(lost.values()))
    return report


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        serve(int(sys.argv[2]), Path(sys.argv[3]))
        sys.exit(0)
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("command", choices=["run"])
    a.add_argument("work")
    a.add_argument("--minutes", type=float, default=18)
    a.add_argument("--port", type=int, default=8790)
    args = a.parse_args()
    sys.exit(run(Path(args.work).resolve(), args.minutes, args.port))
