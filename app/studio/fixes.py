"""One gate for every "apply this fix" suggestion, so no suggestion can send you round a loop. Plain code, no AI.

A fix is a paid rewrite. Four things used to bring the same one back again and again, each now stopped here:
  - the studio itself writes some things (an episode's title, the closing "next part" line), so a rewrite cannot change
    them: the checker is told so, and a point about them is left out;
  - a rewrite that changes nothing is not saved as a new draft and not checked again (see pipeline.script);
  - one paid attempt per point: a point that was already asked for and is back gets no button;
  - a point about a scene you have changed since the check gets no button until the draft is checked again.
"""
import hashlib
import json
import re
from typing import List, Optional, Tuple

from app.core import language
from app.studio import part_labels

TRIED = "Already asked once and it came back, so another paid rewrite is not offered. Change it by hand if you still want it."
STALE = "You changed this scene since the check. Check the draft again before acting on this."
_MARK = re.compile(r"(?:Scene\s+(\d+)|Whole script)\s*:\s*")
_QUOTED = re.compile(r"(?<![A-Za-z])['‘\"“«](.{6,200}?)['’\"”»](?![A-Za-z])")
_CLOSING = re.compile(r"आगे की कहानी देखिए भाग \S+ में।")
_CLOSING_EN = re.compile(r"The story continues in part \S+\.")      # EN: the line part_labels adds to an English part
_TITLE = re.compile(r"\b(?:re)?titles?\b|शीर्षक", re.I)
_PROTECTED = ("safety", "youtube_policy", "facts")


def scene_hash(sc: dict) -> str:
    """A fingerprint of what a scene says and shows: it changes when the scene is rewritten or edited."""
    return hashlib.sha1(json.dumps([sc.get("beats") or sc.get("narration_hi"), sc.get("visual_en")],
                                   ensure_ascii=False, sort_keys=True).encode(), usedforsecurity=False).hexdigest()[:16]


def fingerprint(script: dict) -> str:
    """The whole draft as a viewer would get it: title, look, characters and every scene. Spacing is not a change."""
    def tidy(x):
        if isinstance(x, str):
            return " ".join(x.split())
        if isinstance(x, dict):
            return {k: tidy(v) for k, v in x.items()}
        return [tidy(v) for v in x] if isinstance(x, list) else x

    return json.dumps(tidy([script.get("title_hi"), script.get("style_bible"),
                            [(c.get("id"), c.get("name"), c.get("description_en")) for c in script.get("characters") or []],
                            [[sc.get("beats") or sc.get("narration_hi"), sc.get("visual_en")]
                             for sc in script.get("scenes") or []]]), ensure_ascii=False, sort_keys=True)


# ---------------------------------------------------------------- what was already asked
def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\wऀ-ॣॱ-ॿ]+", " ", text or "").lower().split())


def quoted(text: str) -> set:
    return {n for n in (_norm(q) for q in _QUOTED.findall(text or "")) if len(n) >= 8}


def points(feedback: str) -> List[Tuple[Optional[int], str]]:
    """A revision request as (scene, what was asked) pairs; scene None = about the script as a whole."""
    marks = list(_MARK.finditer(feedback or ""))
    if not marks:
        return [(None, (feedback or "").strip())]
    ends = [m.start() for m in marks[1:]] + [len(feedback)]
    return [(int(m.group(1)) if m.group(1) else None, feedback[m.end():end].strip().rstrip("-|; \n"))
            for m, end in zip(marks, ends, strict=True)]


def _problem(asked: str) -> str:
    return re.split(r"->|→", asked)[0].strip()


def tried(revisions: list, scene_id: Optional[int], problem: str, line: str = "") -> bool:
    """Was this point already sent to the writer? Same scene, and the same words or the same quoted text. The wording
    of a check changes every time; the line it quotes does not."""
    head, names, spoken = _norm(problem)[:60], quoted(problem), _norm(line)
    for r in revisions or []:
        for sid, asked in points(r.get("feedback", "")):
            if sid != scene_id:
                continue
            if (head and head == _norm(_problem(asked))[:60]) or names & quoted(_problem(asked)):
                return True
            if spoken and spoken in quoted(asked):
                return True
    return False


# ---------------------------------------------------------------- what the studio writes itself
def fixed_by_studio(d: dict) -> dict:
    """{"title": ..., "closing": ...} for what a rewrite cannot change in this video."""
    script = d.get("script") or {}
    out = {}
    if part_labels.named(d, script.get("title_hi", "")):
        out["title"] = script.get("title_hi", "")
    scenes = script.get("scenes") or []
    closing = _CLOSING_EN if language.of_settings(d.get("settings")) == language.ENGLISH else _CLOSING
    found = closing.search(scenes[-1].get("narration_hi", "")) if scenes and part_labels.info(d) else None
    if found:
        out["closing"] = found.group(0)
    return out


def locked_note(d: dict) -> str:
    """Told to the checker, so it does not ask for what no rewrite can do."""
    fixed = fixed_by_studio(d)
    if not fixed:
        return ""
    named = {"title": "the title", "closing": "the closing line"}
    return ("\n\nSET BY THE STUDIO, not by the writer - never raise a point about these, a rewrite cannot change them: "
            + "; ".join(f"{named[k]} «{v}»" for k, v in fixed.items()) + ".")


def locked(fixed: dict, item: dict) -> bool:
    """Is this suggestion or drop risk about something the studio writes?"""
    if item.get("category") in _PROTECTED:
        return False
    text = " ".join(str(item.get(k) or "") for k in ("problem", "suggestion", "why", "fix", "line_hi"))
    if fixed.get("title") and not item.get("scene_id") and _TITLE.search(text):
        return True
    return bool(fixed.get("closing")) and _norm(fixed["closing"]) in _norm(text)


# ---------------------------------------------------------------- the check as it stands now
def stamp(script: dict, items: list) -> list:
    """Remember which version of its scene each point was about."""
    hashes = {sc.get("id"): scene_hash(sc) for sc in (script or {}).get("scenes") or []}
    return [{**x, "seen": hashes[x["scene_id"]]} if x.get("scene_id") in hashes else x for x in items]


def review(d: dict) -> dict:
    """The stored check with each point marked as it stands today: `tried`, `stale` or `locked`. Nothing is saved.
    Drop risks keep their places in the list (a click refers to one by its number)."""
    got = d.get("review") or {}
    if not got:
        return got
    scenes = {sc.get("id"): sc for sc in (d.get("script") or {}).get("scenes") or []}
    hashes = {scene_hash(sc) for sc in scenes.values()}
    fixed, revisions = fixed_by_studio(d), d.get("revisions") or []
    impact = got.get("impact") or {}
    risks = impact.get("drop_risks") or []

    def gone(x: dict) -> bool:          # a line quoted by the check that the scene no longer has
        sc = scenes.get(x.get("scene_id"))
        line = _norm(x.get("line_hi") or "")
        return bool(line) and (not sc or line not in _norm(sc.get("narration_hi", "")))

    changed = {r.get("scene_id") for r in risks if not r.get("seen") and gone(r)}      # checks made before stamping

    def mark(x: dict, problem: str) -> dict:
        stale = (x["seen"] not in hashes) if x.get("seen") else x.get("scene_id") in changed
        return {**x, "locked": locked(fixed, x), "stale": stale,
                "tried": tried(revisions, x.get("scene_id"), problem, x.get("line_hi") or "")}

    out = {**got, "issues": [m for m in (mark(x, x.get("problem", "")) for x in got.get("issues") or []) if not m["locked"]]}
    if impact:
        out["impact"] = {**impact, "drop_risks": [mark(r, r.get("why", "")) for r in risks]}
    return out
