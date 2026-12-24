"""Micro-drama: a vertical show of about a minute an episode, spoken by its characters, ending on a cliffhanger.

settings["format"] == "micro_drama". The format reuses what the studio already has (vertical frame, no narrator, film
look, character sheets, talking shots, episodes) and adds what a daily show needs:
- the writer's rules: one action and one line a shot, 4-6 seconds each, a hook first and a cliffhanger last;
- five story rules, reported beat by beat by the review call that already runs (no call of its own). A failed rule
  stops an unattended release; with you at the desk it advises;
- show notes (what happened, who knows what, who holds which prop), written by that same call and handed to the next
  episode;
- a storyboard: every shot's picture with its camera, action and line on one page, approved before any video is bought;
- the seven-field shot prompt (LOOK, CAST, WHERE, ACTION, DIALOGUE, CAMERA, SOUND) for talking clips.
Nothing here calls an AI or spends money.
"""
import hashlib
from typing import Dict, List, Optional

from app.core import language
from app.studio import dialogue, framing, storage

FORMAT = "micro_drama"
EPISODE_MIN = 1.0                     # minutes, when none is given
MAX_MIN = 1.5
SHOT_S = (4, 6)
MAX_CAST, MAX_PLACES = 4, 2

RULES = (("question_first", "Question first", "Open on a moment that makes the viewer ask why; hold the answer back."),
         ("make_us_care", "Make us care", "Early on, the lead does something kind or fair and is treated badly for it."),
         ("viewer_knows_more", "The viewer knows more", "Show the viewer one danger or secret the lead cannot see."),
         ("every_beat_turns", "Every beat turns", "Each beat flips good to bad or bad to good; beats link with 'but' or "
          "'therefore', never 'and then'."),
         ("payoff_then_reopen", "Pay off, then reopen", "Give the hoped-for win, then open a bigger question and stop."))

WRITER_NOTE = f"""THIS IS ONE EPISODE OF A MICRO-DRAMA: a vertical show watched on a phone, about {{seconds}} seconds long.
- Write it as {SHOT_S[0]}-{SHOT_S[1]} second moments. Each moment has ONE action and at most ONE short spoken line.
  Never put two story moments in one moment's visual_en.
- The first 3 seconds are the hook: a moment that makes the viewer ask why. No greeting, no set-up, no recap longer
  than one line.
- The last moment is a cliffhanger: pay off what the episode promised, then open a bigger question and stop there.
- At most {MAX_CAST} characters and {MAX_PLACES} places, so faces and rooms stay the same in every shot. Give each
  character one signature detail that never changes (a red ribbon, a gold key necklace) and name it in their description.
- Lines are what people say out loud in that moment: short, exact, playable. No narration.
- Follow these five story rules:
""" + "\n".join(f"  {i}. {name.upper()} - {what}" for i, (_, name, what) in enumerate(RULES, 1))

REVIEW_BRIEF = ("MICRO-DRAMA STORY CHECK. Report in 'micro':\n- 'beats': one row per story beat in order (time, what "
                "happens, the open question, who we hope for, what the viewer knows that the lead does not, the turn as "
                "'before -> after', and whether it links to the previous beat with 'but' or 'therefore').\n- 'rules': "
                "each of the five rules below, passed or not, with one line of why and the scene to fix.\n- 'notes': the "
                "show notes after this episode: what happened in two sentences, who now knows which secret, who holds "
                "which important prop, the questions left open, and the moment the next episode should open on.\n"
                + "\n".join(f"{key}: {what}" for key, _, what in RULES))

_S = {"type": "string"}
REVIEW_SCHEMA = {"type": "object", "description": "The micro-drama story check and the show notes.", "properties": {
    "beats": {"type": "array", "items": {"type": "object", "properties": {
        "time": _S, "what_happens": _S, "open_question": _S, "hope_for": _S, "viewer_knows": _S, "turn": _S,
        "link": {"type": "string", "enum": ["but", "therefore", "and then", "first"]}},
        "required": ["time", "what_happens", "open_question", "hope_for", "viewer_knows", "turn", "link"]}},
    "rules": {"type": "array", "items": {"type": "object", "properties": {
        "rule": {"type": "string", "enum": [k for k, _, _ in RULES]}, "passed": {"type": "boolean"}, "why": _S,
        "scene_id": {"type": "integer", "description": "The scene to fix; 0 if the rule passed"}},
        "required": ["rule", "passed", "why", "scene_id"]}},
    "notes": {"type": "object", "properties": {
        "happened": _S,
        "knows": {"type": "array", "items": {"type": "object", "properties": {"who": _S, "what": _S},
                                             "required": ["who", "what"]}},
        "props": {"type": "array", "items": {"type": "object", "properties": {"prop": _S, "holder": _S},
                                             "required": ["prop", "holder"]}},
        "open_questions": {"type": "array", "items": _S}, "next_opens_on": _S},
        "required": ["happened", "knows", "props", "open_questions", "next_opens_on"]}},
    "required": ["beats", "rules", "notes"]}


def is_on(d: Optional[dict]) -> bool:
    return ((d or {}).get("settings") or {}).get("format") == FORMAT


def defaults() -> dict:
    """What a new micro-drama is created with, unless you chose otherwise."""
    return {"orientation": "vertical", "voices": "characters", "look": "cinematic", "duration_min": EPISODE_MIN}


def writer_note(d: dict) -> str:
    """Added to what every AI step is told about this video ('' for any other video)."""
    if not is_on(d):
        return ""
    minutes = float((d.get("settings") or {}).get("duration_min") or EPISODE_MIN)
    return WRITER_NOTE.format(seconds=int(round(minutes * 60)))


def review_brief(d: dict) -> str:
    return REVIEW_BRIEF if is_on(d) else ""


# ---------------------------------------------------------------- the story check

def _current(d: dict) -> Optional[dict]:
    review = d.get("review") or {}
    return review.get("micro") if review.get("version") == d.get("script_version") else None


def failed_rules(d: dict) -> Optional[List[dict]]:
    """The rules the current draft fails, each with its name. None while the draft has no current check."""
    found = _current(d)
    if found is None:
        return None
    names = {k: n for k, n, _ in RULES}
    rows = {r.get("rule"): r for r in found.get("rules") or []}
    out = []
    for key, name in names.items():
        r = rows.get(key)
        if not r or not r.get("passed"):
            out.append({"rule": key, "name": name, "why": (r or {}).get("why") or "The check did not report this rule",
                        "scene_id": (r or {}).get("scene_id") or 0})
    return out


def counted(d: dict) -> List[str]:
    """What can be counted on the draft without asking anyone."""
    script = d.get("script") or {}
    notes: List[str] = []
    cast = script.get("characters") or []
    if len(cast) > MAX_CAST:
        notes.append(f"{len(cast)} characters; faces stay steadier with {MAX_CAST} or fewer")
    told = sum(1 for sc in script.get("scenes", []) for b in dialogue.lines(sc) if b.get("speaker") == dialogue.NARRATOR)
    if told:
        notes.append(f"A narrator speaks {told} line(s); a micro-drama is carried by its characters")
    shots = storage.all_shots(d)
    places = {framing.place(s) for s in shots if framing.place(s)}
    if len(places) > MAX_PLACES:
        notes.append(f"{len(places)} places; rooms stay steadier with {MAX_PLACES} or fewer")
    long = [s["id"] for s in shots if float(s.get("duration") or 0) > SHOT_S[1] + 2]
    if long:
        notes.append(f"{len(long)} shot(s) run over {SHOT_S[1] + 2} seconds ({', '.join(long[:5])}): one action a shot")
    total = sum(float(sc.get("scene_duration") or 0) for sc in script.get("scenes", []))
    if total > MAX_MIN * 60:
        notes.append(f"The episode runs {total:.0f} seconds; over {MAX_MIN * 60:.0f} it stops feeling like a micro-drama")
    return notes


def gate(d: dict) -> Optional[str]:
    """Why an unattended release must wait, or None. Always None for any other kind of video."""
    if not is_on(d):
        return None
    failed = failed_rules(d)
    if failed is None:
        return "The micro-drama story check has not run on the current draft."
    if failed:
        return "The micro-drama story check fails: " + ", ".join(f["name"] for f in failed) + "."
    return None


def view(d: dict) -> dict:
    if not is_on(d):
        return {"applies": False}
    found = _current(d)
    return {"applies": True, "rules": [{"rule": k, "name": n, "what": w} for k, n, w in RULES],
            "checked": found is not None, "beats": (found or {}).get("beats") or [], "failed": failed_rules(d) or [],
            "notes": counted(d), "show_notes": show_notes(d), "storyboard": {"approved": board_approved(d.get("slug", ""), d)}}


# ---------------------------------------------------------------- show notes

def show_notes(d: dict) -> Optional[dict]:
    """The notes the last check wrote for this episode (kept even after the script changes, until the next check)."""
    return ((d.get("review") or {}).get("micro") or {}).get("notes") or (d.get("episode") or {}).get("show_notes")


def notes_text(notes: Optional[dict]) -> str:
    """The show notes as the next episode's writer reads them. '' when there are none."""
    if not notes:
        return ""
    rows = ["SHOW NOTES (the state of the story after the last episode - keep to them exactly):"]
    if notes.get("happened"):
        rows.append("What happened: " + notes["happened"])
    for k in notes.get("knows") or []:
        rows.append(f"- {k.get('who')} knows: {k.get('what')}")
    for p in notes.get("props") or []:
        rows.append(f"- {p.get('prop')} is with {p.get('holder')}")
    if notes.get("open_questions"):
        rows.append("Still open: " + "; ".join(notes["open_questions"]))
    if notes.get("next_opens_on"):
        rows.append("Open this episode on: " + notes["next_opens_on"])
    return "\n".join(rows)


def carry(prev: dict) -> dict:
    """What the episode after `prev` starts with: {'settings': …, 'notes': …, 'record': …} ({} if prev is no micro-drama)."""
    if not is_on(prev):
        return {}
    notes = show_notes(prev)
    return {"settings": {"format": FORMAT}, "notes": "\n\n".join(x for x in (notes_text(notes),) if x),
            "record": {"show_notes": notes} if notes else {}}


# ---------------------------------------------------------------- reference sheets

def sheets_needed(d: dict) -> List[dict]:
    """A place or prop that shows up in two or more shots and has no saved entry: 'if it shows up twice, it gets a sheet'."""
    seen: Dict[tuple, List[str]] = {}
    for sc in (d.get("script") or {}).get("scenes", []):
        for sh in sc.get("shots", []):
            ledger = sh.get("ledger") or {}
            things = [("prop", p.split(":")[0]) for p in ledger.get("props") or [] if isinstance(p, str)]
            place = framing.place(sh).split(":")[0]
            for kind, name in [*things, *([("place", place)] if place else [])]:
                seen.setdefault((kind, name.strip().lower()), []).append(sh["id"])
    saved = {str(e.get("name", "")).strip().lower() for e in d.get("library_world") or []}
    return [{"kind": kind, "name": name, "shots": ids} for (kind, name), ids in seen.items()
            if len(ids) >= 2 and name and name not in saved]


# ---------------------------------------------------------------- the storyboard

def _line(sc: dict, shot: dict, names: dict) -> str:
    for b in dialogue.lines(sc):
        who = b.get("speaker")
        if who in (shot.get("people_in_frame") or sc.get("characters") or []) and b.get("text_hi"):
            return f"{names.get(who, who)}: {b['text_hi']}"
    return ""


def board(slug: str, d: dict) -> dict:
    """Every shot on one page: picture, camera, action and line, and whether this exact board was approved."""
    from app.studio import talking
    names = {c["id"]: c.get("name", c["id"]) for c in (d.get("script") or {}).get("characters", [])}
    rows, marks, used = [], [], set()
    for sc in (d.get("script") or {}).get("scenes", []):
        for sh in sc.get("shots", []):
            mark = talking.image_mark(slug, sh)
            line = _line(sc, sh, names)
            line = "" if (sc.get("id"), line) in used else line        # a line is shown on the first shot that carries it
            used.add((sc.get("id"), line))
            rows.append({"id": sh["id"], "scene": sc.get("id"), "picture": f"/files/{slug}/images/{storage.shot_stem(sh)}.png"
                         if mark else None, "seconds": round(float(sh.get("duration") or 0), 1),
                         "camera": framing.describe(sh), "action": sh.get("motion_prompt_en") or sh.get("image_prompt_en", ""),
                         "line": line, "people": [names.get(p, p) for p in sh.get("people_in_frame") or []],
                         "problems": (sh.get("qa") or {}).get("problems") or []})
            marks.append(f"{sh['id']}:{mark}")
    mark = hashlib.sha256("|".join(marks).encode()).hexdigest()[:16]
    missing = [r["id"] for r in rows if not r["picture"]]
    return {"shots": rows, "mark": mark, "missing": missing, "seconds": round(sum(r["seconds"] for r in rows), 1),
            "approved": bool(rows) and not missing and (d.get("storyboard") or {}).get("mark") == mark,
            "sheets_needed": sheets_needed(d)}


def board_approved(slug: str, d: dict) -> bool:
    return bool(slug) and board(slug, d)["approved"]


def approve_board(slug: str, mark: str) -> dict:
    """Approve the board you were shown. A picture redrawn since then is a different board and needs a new look."""
    b = board(slug, storage.load(slug))
    if b["missing"]:
        raise ValueError(f"{len(b['missing'])} shot(s) have no picture yet: {', '.join(b['missing'][:6])}")
    if mark != b["mark"]:
        raise ValueError("The storyboard changed since you opened it. Look at it again, then approve.")
    import time
    storage.update(slug, lambda x: x.__setitem__("storyboard", {"mark": mark, "at": time.time()}))
    return board(slug, storage.load(slug))


def video_block(slug: str, d: dict) -> Optional[str]:
    """Why no video may be bought for this micro-drama yet, or None. Always None for any other kind of video."""
    if is_on(d) and not board_approved(slug, d):
        return "Approve the storyboard first: a picture costs cents to fix, a video costs dollars."
    return None


# ---------------------------------------------------------------- the shot prompt

def shot_prompt(d: dict, sc: dict, shot: dict, option: dict) -> str:
    """The seven fields a talking clip is asked for, in one fixed order."""
    script = d.get("script") or {}
    names = {c["id"]: c.get("name", c["id"]) for c in script.get("characters", [])}
    cast = [names.get(p, p) for p in shot.get("people_in_frame") or [option["speaker"]]]
    beats = sc.get("beats") or []
    feeling = (beats[option["beat"]].get("emotion") or "") if option["beat"] < len(beats) else ""
    where = framing.place(shot) or "as in the image"
    return "\n".join((
        f"LOOK: {script.get('style_bible', '')} Vertical 9:16. One continuous shot, no cuts.",
        f"CAST: {', '.join(cast)}, and nobody else.",
        f"WHERE: {where}.",
        f"ACTION: {shot.get('motion_prompt_en', '')} One action only, {option['seconds']} seconds.",
        f"DIALOGUE: {option['name']}" + (f" ({feeling})" if feeling else "") + f": \"{option['words']}\" - spoken in "
        f"{language.name()}, exactly as written, once. Nobody else's mouth moves.",
        "CAMERA: static, the framing of the image. No zoom, no push-in.",
        "SOUND: this voice and room sound only, no music. No text or subtitles on screen."))


# ---------------------------------------------------------------- name cards and the end card

def name_cards(d: dict, spans: List[List[float]]) -> List[dict]:
    """[{"name", "at"}]: each character's name at the start of the first shot they are seen in.
    spans: per scene, how long each of its shots is on screen."""
    script = d.get("script") or {}
    names = {c["id"]: c.get("name", c["id"]) for c in script.get("characters", [])}
    out, seen, t = [], set(), 0.0
    for sc, lengths in zip(script.get("scenes", []), spans, strict=False):
        at = t
        for sh, length in zip(sc.get("shots", []), lengths, strict=False):
            for k, who in enumerate(p for p in sh.get("people_in_frame") or [] if p in names and p not in seen):
                seen.add(who)
                out.append({"name": names[who], "at": round(at + 0.3 + k * 0.1, 2)})
            at += length
        t += float(sc.get("scene_duration") or sum(lengths))
    return out



def end_card(d: dict) -> Optional[dict]:
    """The words on the black-and-white freeze that closes an episode, or None for any other kind of video."""
    if not is_on(d):
        return None
    ep = d.get("episode") or {}
    title = ep.get("series_title") or (d.get("script") or {}).get("title_hi") or d.get("topic") or ""
    return {"title": title, "episode": f"Episode {int(ep.get('n') or 1)}", "seconds": 2.0}
