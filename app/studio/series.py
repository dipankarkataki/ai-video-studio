"""Videos longer than one project's limit (30 min): made in PARTS, one after another, then joined into ONE video.

A *series* is a main project (kind "series") that holds the settings for the whole video (intro, ending, title
card, channel, genre…), the plan of the parts and, at the end, the complete video with its YouTube kit.
Each part is a normal project (settings.part_of) that goes through every approval step. Part k+1 is created
when part k's script is approved, and inherits the narrator, settings, pronunciation fixes, characters (with their
voices, looks and reference images) and the approved style reference, so the whole video stays consistent.
When the last part is approved, the parts are joined: intro once, title once (part 1), ending once, merged
subtitles, then the YouTube kit and thumbnails for the whole video. The part projects are then deleted (their
scripts are copied into the main project).
"""
import math
import re
import shutil
import time
from pathlib import Path
from typing import List, Optional

from app.core import language
from app.core import costs
from app.core.errors import BudgetStop
from app.studio import cinema
from app.studio import branding, guidelines
from app.studio import genres
from app.ai import llm
from app.media import ffmpeg as media
from app.media import frame
from app.studio import assets, characters, episodes, storage, structure, world
from app.core.config import MAX_VIDEO_MIN, STILLS_MODE, VIDEO_TARGET_MIN

PART_TARGET_MIN = VIDEO_TARGET_MIN       # every part ≤ 15 min (split at natural breaks), never over MAX_VIDEO_MIN
PUBLISH_MODES = ("episodes", "one")      # each part its own video (default) | joined into one long video
MAX_TOTAL_MIN = 120                      # longest complete video made from parts


# ================================================================ planning

def parts_needed(minutes: float) -> int:
    return max(2, math.ceil(minutes / PART_TARGET_MIN))


def split_text(text: str, n: int) -> List[str]:
    """Split the creator's script into n parts of similar length at paragraph breaks (words unchanged)."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    if len(paras) < n:  # few/huge paragraphs → use sentences as the units
        paras = [s for s in re.split(r"(?<=[।?!.])\s+", text.strip()) if s.strip()]
    total = sum(len(p.split()) for p in paras)
    parts, cur, done = [], [], 0
    for i, p in enumerate(paras):
        cur.append(p)
        done += len(p.split())
        left = len(paras) - i - 1
        if len(parts) < n - 1 and done >= total * (len(parts) + 1) / n and left >= n - 1 - len(parts):
            parts.append("\n\n".join(cur))
            cur = []
    if cur:
        parts.append("\n\n".join(cur))
    return parts


OUTLINE_SCHEMA = {"type": "object", "properties": {"parts": {"type": "array", "items": {"type": "object", "properties": {
    "title_en": {"type": "string"}, "covers": {"type": "string", "description": "what this part covers, 2-4 sentences"}},
    "required": ["title_en", "covers"]}}}, "required": ["parts"]}


OUTLINE_EPISODES_SYSTEM = (
    "You plan a Hindi YouTube story released as a SERIES OF EPISODES, each its own video of similar length. "
         "Every episode needs its own mini-arc and a satisfying moment, opens with a hook, and ends on a cliffhanger "
         "that makes people click the next one; the whole series still has one strong arc to a climax in the last "
         "episode. Split at natural turning points.")



OUTLINE_PARTS_SYSTEM = (
    "You plan a long Hindi YouTube video that is produced in consecutive parts and joined into ONE continuous "
         "video. Divide the story/topic into parts of similar length with a strong arc: the hook and set-up in part 1, "
         "rising development, the climax near the end, the conclusion in the last part.")



def outline(topic: str, minutes: float, n: int, genre: str, notes: str, channel_brief: str,
            episodes: bool = False) -> List[dict]:
    g = genres.get(genre)
    res = llm._json(
        (guidelines.get("series.outline_episodes" if episodes else "series.outline_parts")),
        (channel_brief + "\n\n" if channel_brief else "") + f"Genre: {g['label']} ({g['script'][:200]})\n"
        f"Topic: {topic}\nTotal length: {minutes} minutes in exactly {n} parts of about {minutes / n:.1f} minutes.\n"
        + (f"Creator's notes: {notes}\n" if notes else ""), OUTLINE_SCHEMA, effort="medium", max_tokens=8000)
    parts = res.get("parts", [])[:n]
    while len(parts) < n:
        parts.append({"title_en": f"Part {len(parts) + 1}", "covers": "continue the story/topic"})
    return parts


# ================================================================ creating

def is_episodes(s: Optional[dict]) -> bool:
    """Each part is published as its own self-contained video (own intro, ending, title, recap and teaser)."""
    return (s or {}).get("publish_as", "one") == "episodes"


def create(base: dict, minutes: float, own_text: Optional[str], do_research: bool, publish_as: str = "episodes",
           approve_usd: Optional[float] = None, cast: Optional[list] = None) -> str:
    """Create the main project and start part 1. `base` = the normal project settings and topic."""
    n = parts_needed(minutes)
    topic = base["topic"]
    slug = storage.unique_slug(topic)
    series = {"n": n, "mode": "script" if own_text else "topic", "research": do_research,
              "publish_as": publish_as if publish_as in PUBLISH_MODES else "episodes",
              "parts": [{"k": k, "slug": None, "status": "waiting"} for k in range(1, n + 1)]}
    if own_text:
        series["texts"] = split_text(own_text, n)
        series["n"] = n = len(series["texts"])
        series["parts"] = series["parts"][:n]
    storage.create_project(slug, {"topic": topic, "kind": "series", "stage": "parts",
                                  "settings": {**base["settings"], "duration_min": round(minutes, 1)},
                                  "series": series, "approvals": {}, "job": {"state": "idle"},
                                  **({"episode": base["episode"]} if base.get("episode") else {})})
    characters.place(slug, cast or [])
    world.place(slug, base["settings"].get("channel_id"))
    if approve_usd is not None:                  # before the first paid call, the outline
        from app.studio import spend_approval
        spend_approval.approve(slug, approve_usd, confirm=True)
    if own_text:
        (storage.project_dir(slug) / "script" / "source-script.md").write_text(own_text, encoding="utf-8")
    else:
        from app.pipeline import _channel_brief
        billed = costs.project.set(slug)         # the outline belongs to this video
        try:
            whole = structure.brief(structure.plan(minutes, base["settings"].get("genre", "")))   # acts across the parts
            series["outline"] = outline(topic, minutes, n, base["settings"].get("genre", ""),
                                        "\n".join(x for x in (base["settings"].get("notes", ""), whole) if x),
                                        _channel_brief({"settings": base["settings"]}),
                                        episodes=is_episodes(series))
        except BudgetStop:
            shutil.rmtree(storage.project_dir(slug), ignore_errors=True)    # created a moment ago, nothing in it yet
            raise
        finally:
            costs.project.reset(billed)
        storage.update(slug, lambda x: x["series"].__setitem__("outline", series["outline"]))
    storage.log(slug, f"Long video ({minutes:.0f} min) - made in {n} parts of ≤ {PART_TARGET_MIN:.0f} min, "
                      + ("each published as its own episode" if is_episodes(series) else "then joined into one video")
                      + (" (your script split at paragraph breaks, words unchanged)" if own_text else ""))
    start_part(slug, 1)
    return slug


def _part_notes(s: dict, k: int, prev_tail: str) -> str:
    n = s["n"]
    if is_episodes(s):
        out = [f"THIS IS EPISODE {k} OF {n}, published as its OWN video on YouTube - many viewers start here."]
        if s.get("outline"):
            out.append("The series: " + " | ".join(f"{i + 1}. {p['title_en']}: {p['covers']}" for i, p in enumerate(s["outline"])))
            out.append(f"THIS EPISODE covers: {s['outline'][k - 1]['covers']}")
        out.append("Open inside the most gripping moment or question: no greeting and no introduction." if k == 1 else
                   f"Open inside a gripping moment from where episode {k - 1} ended: «{prev_tail}». Never start with "
                   + language.pick("'पिछले भाग में'", "'Previously' or 'In the last part'")
                   + "; after the hook, tell a new viewer what they need in ONE short sentence.")
        out.append("End with the series' satisfying conclusion, then a light like/subscribe line." if k == n else
                   "End on a strong cliffhanger, then one line teasing the next episode ("
                   + language.pick("'अगले भाग में…'", "'In the next part…'") + "), then a light like/subscribe line.")
        return "\n".join(out)
    out = [f"THIS IS PART {k} OF {n} of ONE continuous video (the parts are joined; viewers watch one film)."]
    if s.get("outline"):
        out.append("Whole video: " + " | ".join(f"{i + 1}. {p['title_en']}: {p['covers']}" for i, p in enumerate(s["outline"])))
        out.append(f"THIS PART covers only: {s['outline'][k - 1]['covers']}")
    out.append("Start inside the most gripping moment or question: no greeting and no introduction." if k == 1 else
               f"Continue directly from where part {k - 1} ended: «{prev_tail}». No new introduction or greeting.")
    out.append("End the video properly: conclusion, then a light like/subscribe line." if k == n else
               "Do NOT conclude and do NOT add a like/subscribe line - end on a transition into the next part.")
    return "\n".join(out)


def start_part(series_slug: str, k: int) -> Optional[str]:
    """Create part k (inheriting from part k-1 / the main project) and start its research or script."""
    from app import pipeline
    m = storage.load(series_slug)
    s = m["series"]
    if k > s["n"] or s["parts"][k - 1]["slug"]:
        return None
    prev = storage.load(s["parts"][k - 2]["slug"]) if k > 1 and s["parts"][k - 2]["slug"] else None
    settings = dict((prev or m)["settings"])  # the previous part's current voice, pronunciations, levels…
    if is_episodes(s):                          # its own video: the channel's intro/ending and its own title card
        for key in ("intro_mode", "outro_mode"):
            settings[key] = m["settings"].get(key, "default")
        settings["title_card"] = bool(m["settings"].get("title_card", True))
        settings["title_card_text"] = ""     # the episode's own title (… भाग k)
    else:
        settings["disclaimer"] = False       # shown once, on the complete video
        for key in ("intro_mode", "outro_mode"):
            settings[key] = "none"           # added once to the complete video
        settings["title_card"] = bool(m["settings"].get("title_card", True)) and k == 1
        settings["title_card_text"] = m["settings"].get("title_card_text", "")
    tail = ""
    if prev and prev.get("script"):
        tail = " ".join(sc["narration_hi"] for sc in prev["script"]["scenes"][-2:])[-300:]
    notes = (m["settings"].get("notes", "") + "\n\n" + _part_notes(s, k, tail)).strip()
    if prev and prev.get("script"):
        sc = prev["script"]
        notes += ("\n\nKEEP CONSISTENT WITH THE EARLIER PARTS - visual style (use exactly): " + sc.get("style_bible", "")
                  + "\nExisting characters (reuse these exact ids, names and descriptions when they appear): "
                  + "; ".join(f"{c['id']} = {c['name']}: {c['description_en']}" for c in sc.get("characters", [])))
    own = s.get("texts")
    minutes = (len(own[k - 1].split()) / genres.get(settings.get("genre"))["wpm"] if own
               else m["settings"]["duration_min"] / s["n"])
    title = m["topic"]
    slug = storage.unique_slug(f"{series_slug} part {k}")   # named after the main project: grouped with it, readable for any language
    storage.create_project(slug, {
        "topic": f"{title} - {'Part' if language.of_settings(settings) == language.ENGLISH else 'भाग'} {k}", "stage": "research",
        "settings": {**settings, "notes": notes, "duration_min": round(max(0.5, min(MAX_VIDEO_MIN, minutes)), 1),
                     **({"own_script": True} if own else {})},
        "part_of": {"id": series_slug, "k": k, "n": s["n"]}, "approvals": {}, "job": {"state": "idle"}})
    characters.hand_down(series_slug, slug)
    world.hand_down(series_slug, slug)
    if own:
        (storage.project_dir(slug) / "script" / "source-script.md").write_text(own[k - 1], encoding="utf-8")

    def fn(x):
        x["series"]["parts"][k - 1].update(slug=slug, status="making")
    storage.update(series_slug, fn)
    storage.log(series_slug, f"Part {k}/{s['n']} started: projects/{slug}/")
    storage.log(slug, f"Part {k} of {s['n']} of '{title}' (main project: {series_slug})"
                      + (" - inherits voices, characters and look from the earlier parts" if prev else ""))
    if s.get("research") and not own:
        pipeline.submit(slug, "research", pipeline.Call("run_research", slug))
    else:
        storage.update(slug, lambda x: x.update(research={"skipped": True, "reason": "part of a long video"}))
        pipeline.submit(slug, "script", pipeline.Call("write_script", slug))
    return slug


# ================================================================ consistency between parts

def _main(d: dict) -> Optional[dict]:
    p = d.get("part_of")
    if not p:
        return None
    try:
        return storage.load(p["id"])
    except FileNotFoundError:
        return None


def _assets(d: dict) -> Optional[Path]:
    p = d.get("part_of")
    if not p:
        return None
    a = storage.project_dir(p["id"]) / "assets"
    a.mkdir(exist_ok=True)
    return a


def save_asset(d: dict, name: str, src: Path) -> None:
    """Keep a part's style reference / character sheet in the main project for the later parts."""
    a = _assets(d)
    if a and src.exists():
        assets.put(src, a / f"{name}{src.suffix.lower()}")


def _episode_src(d: dict) -> Optional[dict]:
    """The project that says which earlier episode this one continues (itself, or its long video's main)."""
    if d.get("episode"):
        return d
    m = _main(d)
    return m if m and m.get("episode") else None


def asset(d: dict, name: str) -> Optional[Path]:
    a = _assets(d)
    hit = next(iter(sorted(a.glob(f"{name}.*"))), None) if a else None
    if not hit and _episode_src(d):          # a new episode: the previous episode's look and characters
        hit = episodes.asset(_episode_src(d), name)
    return hit


def known_voices(d: dict) -> dict:
    voices = {}
    src = _episode_src(d)
    prev = episodes.previous(src) if src else None
    if prev:
        voices.update({c["id"]: c["voice"] for c in (prev.get("script") or {}).get("characters", []) if c.get("voice")})
    m = _main(d)
    voices.update((m or {}).get("series", {}).get("voices", {}))
    return voices


def remember_voices(d: dict, voices: dict) -> None:
    if d.get("part_of") and voices:
        storage.update(d["part_of"]["id"], lambda x: x["series"].setdefault("voices", {}).update(voices))


def inherit_script(d: dict, script: dict) -> dict:
    """After a later part's script is written: same visual style; known characters keep their look and voice."""
    m = _main(d)
    prev = None
    if m and d["part_of"]["k"] > 1:          # a later part of a long video: the part before it
        for p in reversed(m["series"]["parts"][:d["part_of"]["k"] - 1]):
            try:
                prev = storage.load(p["slug"])["script"]
                break
            except (FileNotFoundError, KeyError, TypeError):
                continue
    if not prev and _episode_src(d):         # a new episode (or its first part): the previous episode
        prev = (episodes.previous(_episode_src(d)) or {}).get("script")
    if not prev:
        return script
    script["style_bible"] = prev.get("style_bible", script.get("style_bible"))
    known = {c["id"]: c for c in prev.get("characters", [])}
    by_name = {c["name"].strip(): c for c in prev.get("characters", [])}
    remap = {}
    for c in script.get("characters", []):
        old = known.get(c["id"]) or by_name.get(c["name"].strip())
        if old:
            remap[c["id"]] = old["id"]
            for k in ("id", "name", "description_en", "gender", "age", "personality", "voice", "voice_why", "avoid"):
                if old.get(k):
                    c[k] = old[k]
    if remap:
        for sc in script.get("scenes", []):
            sc["characters"] = [remap.get(x, x) for x in sc.get("characters", [])]
            for b in sc.get("beats", []):
                if b.get("speaker") in remap:
                    b["speaker"] = remap[b["speaker"]]
    return script


# ================================================================ progress of the parts

def can_start(m: dict, k: int) -> Optional[str]:
    """None if part k can be started now, else the reason it can't."""
    s = m["series"]
    if not 1 <= k <= s["n"]:
        return f"There is no part {k}."
    if s["parts"][k - 1]["slug"]:
        return f"Part {k} has already been started."
    if k > 1:
        prev = s["parts"][k - 2]
        if not prev["slug"]:
            return f"Start part {k - 1} first."
        if prev["status"] != "done":
            try:
                pd = storage.load(prev["slug"])
            except FileNotFoundError:
                return f"Part {k - 1} is missing."
            if (pd.get("approvals") or {}).get("script", {}).get("status") != "approved":
                return (f"Approve part {k - 1}'s script first - part {k} continues from where it ends and reuses "
                        "its characters.")
    return None


def set_publish_as(series_slug: str, mode: str) -> None:
    """Switch between separate episodes and one long video, while no part is approved yet."""
    if mode not in PUBLISH_MODES:
        raise ValueError("Unknown mode")
    m = storage.load(series_slug)
    if any(p["status"] in ("done", "joined") for p in m["series"]["parts"]):
        raise ValueError("A part is already approved - re-open it first, or keep the current way of publishing")

    def fm(x):
        x["series"]["publish_as"] = mode
    storage.update(series_slug, fm)
    m = storage.load(series_slug)
    for p in m["series"]["parts"]:
        if not p.get("slug") or not storage.project_dir(p["slug"]).exists():
            continue

        def fp(x, k=p["k"]):
            st = x["settings"]
            if mode == "episodes":
                st["intro_mode"] = m["settings"].get("intro_mode", "default")
                st["outro_mode"] = m["settings"].get("outro_mode", "default")
                st["title_card"], st["title_card_text"] = bool(m["settings"].get("title_card", True)), ""
            else:
                st["intro_mode"] = st["outro_mode"] = "none"
                st["title_card"] = bool(m["settings"].get("title_card", True)) and k == 1
            if x.get("final"):
                x["final"]["stale"] = True
        storage.update(p["slug"], fp)
    storage.log(series_slug, "Publishing: " + ("each part as its own episode (own intro, ending, title, recap and "
                                                "teaser - rewrite a part's script to add its recap/teaser)" if mode == "episodes"
                                                else "parts joined into one long video"))


def _waiting(m: dict) -> Optional[str]:
    left = [str(p["k"]) for p in m["series"]["parts"] if p["status"] not in ("done", "joined")]
    return "Not all parts are approved yet (waiting for part " + ", ".join(left) + ")." if left else None


def full_video_skipped(m: dict) -> bool:
    """You said this long video needs no joined full video: it is complete with its parts."""
    return (m.get("series") or {}).get("full_video") == "skipped"


def can_merge(m: dict) -> Optional[str]:
    if _waiting(m):
        return _waiting(m)
    if m.get("stage") == "done" and not full_video_skipped(m):
        return "The complete video has already been made."
    return None


def skip_full_video(series_slug: str) -> None:
    """No full video needed: the long video counts as complete. Nothing is made, spent or deleted, and it can be
    brought back. ValueError when it can't be."""
    m = storage.load(series_slug)
    if _waiting(m):
        raise ValueError(_waiting(m))
    if m.get("stage") == "done":
        raise ValueError("This long video is already complete.")

    def fn(x):
        x["series"]["full_video"] = "skipped"
        x["stage"] = "done"
    storage.update(series_slug, fn)
    storage.log(series_slug, "No full video needed (your choice) - completed with its parts. Nothing was made or deleted.")


def want_full_video(series_slug: str) -> None:
    """Undo "no full video needed"."""
    if not full_video_skipped(storage.load(series_slug)):
        raise ValueError("This long video was not marked that way.")

    def fn(x):
        x["series"].pop("full_video", None)
        x["stage"] = "parts"
    storage.update(series_slug, fn)
    storage.log(series_slug, "Back in progress: the full video can be made after all.")


def merge_action(d: dict, label: str, question: str) -> dict:
    """The Merge button. With a complete video already there it says it will be replaced, and only then asks for that."""
    from app.pipeline.assemble import finished_video
    url = f"/api/projects/{d['slug']}/parts/merge"
    if finished_video(d):
        url += "?replace=true"
        question = "This replaces your finished complete video. A copy of the old one is kept in publish/previous. Continue?"
    return {"label": label, "method": "POST", "url": url, "confirm": question}


def without_repeats(part: dict, first: bool, last: bool, seconds: float) -> tuple:
    """What to keep of a part inside the full video: the intro only from the first part, the ending only from the last.
    Returns (ranges or None when the whole part stays, where the cut-out intro began, its length)."""
    f = part["final"]
    intro = 0.0 if first else float(f.get("intro_seconds") or 0)
    outro = 0.0 if last else float(f.get("outro_seconds") or 0)
    if not intro and not outro:
        return None, 0.0, 0.0
    cold, end = float(f.get("cold_open_seconds") or 0), seconds - outro
    ranges = [(0.0, cold), (cold + intro, end)] if intro else [(0.0, end)]
    return [(a, b) for a, b in ranges if b - a > 0.05], cold, intro


def full_title(part_title: str) -> str:
    """The first part's title without its part number."""
    return re.sub(r"\s*[-–:|(•·]?\s*(भाग|part)\s*\d+\)?\s*$", "", part_title, flags=re.I)


def on_script_approved(slug: str) -> None:
    """The next part is started by the creator (Start part N on the main project) - nothing automatic."""
    d = storage.load(slug)
    p = d.get("part_of")
    if p and p["k"] < p["n"]:
        storage.log(p["id"], f"Part {p['k']}'s script approved - part {p['k'] + 1} can be started now")


def on_part_done(slug: str) -> None:
    d = storage.load(slug)
    p = d["part_of"]

    def fn(x):
        x["series"]["parts"][p["k"] - 1]["status"] = "done"
    m = storage.update(p["id"], fn)
    storage.log(p["id"], f"Part {p['k']}/{p['n']} approved"
                + (" - all parts are ready: you can now create the full video" if can_merge(m) is None else ""))


def _read_srt(path: Path, offset: float) -> List[tuple]:
    def secs(t):
        h, mi, rest = t.split(":")
        s, ms = rest.split(",")
        return int(h) * 3600 + int(mi) * 60 + int(s) + int(ms) / 1000
    cues = []
    for block in path.read_text(encoding="utf-8").strip().split("\n\n"):
        lines = block.strip().splitlines()
        if len(lines) >= 3 and "-->" in lines[1]:
            a, b = [x.strip() for x in lines[1].split("-->")]
            cues.append((secs(a) + offset, secs(b) + offset, "\n".join(lines[2:])))
    return cues


def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def build_complete(series_slug: str, replace: bool = False) -> None:
    """Join the approved parts into one video, then make the YouTube kit and thumbnails for it.
    A complete video that already exists is only replaced with replace=True (the creator's confirmation)."""
    from app import pipeline
    from app.pipeline.assemble import KEPT_MESSAGE, finished_video, keep_previous
    m = storage.load(series_slug)
    if not replace and finished_video(m):
        pipeline._set_job(series_slug, warnings=KEPT_MESSAGE)
        storage.log(series_slug, KEPT_MESSAGE)
        return
    mdir = storage.project_dir(series_slug)
    work = mdir / "work"
    work.mkdir(exist_ok=True)
    parts = [storage.load(p["slug"]) for p in m["series"]["parts"]]
    videos = [storage.project_dir(p["slug"]) / p["final"]["video"].split("?")[0] for p in parts]
    srts = [storage.project_dir(p["slug"]) / p["final"]["srt"].split("?")[0] for p in parts]
    for v in videos:
        if not v.exists():
            raise RuntimeError(f"A part's video is missing: {v.name}")

    pipeline._progress(series_slug, 0, 3, f"Joining {len(videos)} parts into one video…")
    cuts = []                                                    # (where an intro was taken out, its length) per part
    for i, p in enumerate(parts):
        ranges, at, gone = without_repeats(p, i == 0, i == len(parts) - 1, media.duration(videos[i]))
        cuts.append((at, gone))
        if ranges:
            trimmed = work / f"part-{i + 1}-for-full.mp4"
            media.keep_ranges(videos[i], ranges, trimmed)
            videos[i] = trimmed
    joined = work / "joined-parts.mp4"
    media.concat_scenes(videos, joined)
    head, tail = parts[0]["final"], parts[-1]["final"]       # separate episodes already carry their intro and ending
    own_intro, own_outro = float(head.get("intro_seconds") or 0), float(tail.get("outro_seconds") or 0)
    from app.pipeline.assemble import bumpers
    with frame.use(frame.of(m)):
        intro, outro, _ = (None, None, "") if own_outro else bumpers(m)   # parts that carry an ending carry the intro too
    if branding.same_clip(intro, outro):
        outro = None
    intro_s = 0.0
    outro_s = round(sum(media.duration(p) for p in (intro, outro) if p), 3)
    first = parts[0]["script"]
    name = (first.get("slug_en") or series_slug).rsplit("-part", 1)[0]
    final = mdir / "publish" / f"{name}.mp4"
    building = work / "complete-new.mp4"      # swapped in at the end: an interruption keeps the old video whole
    disc = None
    if m["settings"].get("disclaimer") and not own_intro:                     # the first part may carry it already
        from app.media import disclaimer
        from app.studio import prefs
        try:
            with frame.use(frame.of(m)):
                disc = disclaimer.make({**parts[0], "settings": {**parts[0]["settings"], **m["settings"]}}, work,
                                       voice_on=bool(prefs.value("DISCLAIMER_VOICE")) and not cinema.no_narrator(m))
        except Exception:  # noqa: BLE001
            disc = None
    if intro or outro or disc:
        pipeline._progress(series_slug, 1, 3, "Adding the disclaimer, intro and ending…")
        with frame.use(frame.of(m)):
            media.join_with_bumpers([disc], joined, [intro, outro], building)
        intro_s = round(media.duration(disc), 3) if disc else 0.0
    else:
        shutil.copyfile(joined, building)

    # subtitles: every part's cues, shifted to where the part starts in the complete video
    cues, t = [], intro_s
    for v, s, (at, gone) in zip(videos, srts, cuts, strict=True):
        if s.exists():
            for a, b, text in _read_srt(s, 0):
                shift = t - (gone if gone and a >= at + gone - 0.01 else 0.0)
                cues.append((a + shift, b + shift, text))
        t += media.duration(v)
    srt = mdir / "publish" / f"{name}{language.srt_suffix()}"
    keep_previous(list(dict.fromkeys(p for p in (finished_video(m), final, srt) if p)))
    building.replace(final)
    srt.write_text("\n".join(f"{i}\n{_ts(a)} --> {_ts(b)}\n{txt}\n" for i, (a, b, txt) in enumerate(cues, 1)),
                   encoding="utf-8")

    # one script for the whole video (for chapters, description and thumbnails)
    scenes, chars, sid = [], {}, 0
    for k, p in enumerate(parts, 1):
        for c in p["script"].get("characters", []):
            chars.setdefault(c["id"], c)
        for sc in p["script"]["scenes"]:
            sid += 1
            scenes.append({**{x: y for x, y in sc.items() if x not in ("shots", "audio", "sfx_audio")}, "id": sid, "part": k})
    title_hi = full_title(first["title_hi"])
    script = {**{x: first.get(x) for x in ("title_en", "slug_en", "style_bible")}, "title_hi": title_hi,
              "characters": list(chars.values()), "scenes": scenes}
    research = None
    srcs = []
    for p in parts:
        r = p.get("research") or {}
        if not r.get("skipped"):
            research = research or r
            srcs += [s for s in r.get("sources", []) if s.get("url") not in {x.get("url") for x in srcs}]
    if research:
        research = {**research, "sources": srcs}

    for k, p in enumerate(parts, 1):  # keep every part's scripts and research with the main project
        for sub in ("script", "research"):
            src = storage.project_dir(p["slug"]) / sub
            if src.exists():
                shutil.copytree(src, mdir / sub / f"part-{k}", dirs_exist_ok=True)

    cold_s, intro_name, outro_name = 0.0, intro.name if intro else None, outro.name if outro else None
    if own_intro:
        intro_s, cold_s, intro_name = own_intro, float(head.get("cold_open_seconds") or 0), head.get("intro")
    if own_outro:
        outro_s, outro_name = own_outro, tail.get("outro")

    pipeline._progress(series_slug, 2, 3, "Checking the complete video…")
    total = media.duration(final)
    with frame.use(frame.of(m)):
        checks = media.quality_check(final, total, m["settings"]["duration_min"] * 60 + intro_s + outro_s,
                                     stills=STILLS_MODE)
    checks.insert(0, {"name": "All parts joined, in order", "ok": True,
                      "detail": f"{len(parts)} parts, {len(scenes)} scenes"})

    def fn(x):
        x["script"] = script
        x["research"] = research or {"skipped": True}
        x["final"] = {"video": storage.rel(final, series_slug), "srt": storage.rel(srt, series_slug, bust=False),
                      "duration": round(total, 1), "subtitles_burned": bool(parts[0]["final"].get("subtitles_burned")),
                      "intro": intro_name, "intro_seconds": intro_s, "cold_open_seconds": cold_s,
                      "outro": outro_name, "outro_seconds": outro_s, "checks": checks,
                      "music": parts[0]["final"].get("music")}
        x["stage"] = "review"
        x["series"].pop("full_video", None)        # a full video was made after all
        x.setdefault("approvals", {})["final"] = {"status": "approved", "at": time.time(),
                                                  "note": "every part was approved"}
    storage.update(series_slug, fn)
    storage.log(series_slug, f"Complete video built: publish/{final.name} ({total / 60:.1f} min)")
    pipeline.finalize(series_slug)  # YouTube kit + thumbnails for the whole video

    def joined(x):
        for q in x["series"]["parts"]:
            q["status"] = "joined"
    storage.update(series_slug, joined)
    storage.log(series_slug, "Complete video made - the parts are kept: re-open a part to edit it, then merge again")
