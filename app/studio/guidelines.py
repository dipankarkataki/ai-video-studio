"""The guidelines system: every instruction the studio gives to an AI, in one place you can read, amend and undo.

Each instruction (a "guideline") has an id, a built-in text that lives in the code (always the fallback), and an
optional override you saved. The active text is the last saved version; the history keeps every version with who
changed it, why, the evidence and what should improve, so a change can be judged and undone.

- get(id)            the text to use right now (call it when the AI call is made, so an edit is live at once).
- set_text / undo / reset   amend, step back, or return to the built-in text. A change is a new version, never an
                     overwrite. Hard rules (law and YouTube policy) are LOCKED: they change only with confirm=True.
- add_concern        the analysis, an agent or you flags that an instruction may be wrong, with evidence. It costs
                     nothing; "Draft a change" (one AI call, only when you click it) writes a suggested edit.
- versions()         {id: version} of the instructions that were amended; stamped on every new video, so results can
                     be tied to the wording that produced them.
Stored in workspace/guidelines/<id>.json. Skills (app/bhim/skills) and learned guidelines (skillbook) are separate.
"""
import contextlib
import contextvars
import importlib
import json
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.core import trace
from app.core.config import ROOT

DIR = ROOT / "workspace" / "guidelines"
MAX_TEXT = 40_000
MIN_TEXT = 20
MAX_CONCERN = 600
_lock = threading.RLock()
_cache: Dict[str, tuple] = {}
_trial: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("guideline_trial", default=None)


@contextlib.contextmanager
def trying(gid: str, text: str):
    """Use `text` for this instruction inside this block only (to try a proposal; nothing is saved)."""
    token = _trial.set({**(_trial.get() or {}), gid: text})
    try:
        yield
    finally:
        _trial.reset(token)


def _attr(module: str, name: str) -> Callable[[], str]:
    return lambda: getattr(importlib.import_module(module), name)


def _role(agent: str) -> Callable[[], str]:
    return lambda: importlib.import_module("app.bhim.agents").AGENTS[agent]["role"]


@dataclass(frozen=True)
class Entry:
    id: str
    title: str
    area: str                 # craft | strategy | studio | hard rules
    where: str                # file and name in the code
    purpose: str              # one line: what it makes the AI do
    default: Callable[[], str]
    locked: bool = False      # a hard rule: changes need confirm=True
    required: tuple = ()      # text that must stay in it (placeholders the code fills in, key words of a hard rule)
    notes: str = ""


CATALOG: Dict[str, Entry] = {e.id: e for e in [
    Entry("script.writer", "Script writer", "craft", "app/ai/llm.py · SCRIPT_SYSTEM",
          "Writes the Hindi script: facts only from research, beats, spoken Hindi, cold open, open loops, re-hooks, ending.",
          _attr("app.ai.llm", "SCRIPT_SYSTEM")),
    Entry("script.adapter", "Own-script adapter", "craft", "app/ai/llm.py · ADAPT_SYSTEM",
          "Turns the creator's own finished script into scenes without changing a word.",
          _attr("app.ai.llm", "ADAPT_SYSTEM")),
    Entry("script.intake", "Own-script intake", "craft", "app/ai/intake.py · SYSTEM",
          "Separates the words to be spoken from the creator's instructions to the studio.",
          _attr("app.ai.intake", "SYSTEM")),
    Entry("shots.planner", "Storyboard planner", "craft", "app/ai/llm.py · SHOTS_SYSTEM",
          "Splits each scene into pictures: picture = words, people rules, logic of the place, editing for attention, continuity ledger.",
          _attr("app.ai.llm", "SHOTS_SYSTEM")),
    Entry("assembly.director", "Video assembly and cinematic motion", "craft", "app/studio/assembly_guide.py · ASSEMBLY_GUIDE",
          "How pictures, narration, music and effects become a film: the camera move of every shot, scene types, continuity, "
          "pacing, transitions, sound mix and the quality check. Part A is read by the storyboard planner; Part B describes the editor.",
          _attr("app.studio.assembly_guide", "ASSEMBLY_GUIDE"),
          required=("=== PART A", "=== PART B"),
          notes="The storyboard planner reads Part A only (it sets the camera of every shot). Part B documents what the editor does in "
                "code and what it cannot do yet; editing it changes the document, not the code."),
    Entry("reference.analyst", "Study a video", "craft", "app/studio/references.py · SYSTEM",
          "How an uploaded video is scrutinised and how the plan for a similar, original one is written.",
          _attr("app.studio.references", "SYSTEM")),
    Entry("research.fact_checker", "Research fact-checker", "craft", "app/ai/llm.py · RESEARCH_SYSTEM",
          "Researches with Google Search: primary sources, cross-checking, never inventing.",
          _attr("app.ai.llm", "RESEARCH_SYSTEM")),
    Entry("picture.inspector", "Picture inspector", "craft", "app/ai/inspect.py · PROMPT",
          "Looks at every drawn picture for real problems (duplicates, wrong people, text, anatomy, out-of-place props).",
          _attr("app.ai.inspect", "PROMPT"), required=("{prompt}", "{setting}", "{people}", "{sheets}"),
          notes="The four {…} markers are filled in by the studio and must stay."),
    Entry("storybook.transcriber", "Scanned page typist", "craft", "app/studio/story_pipeline.py · TRANSCRIBE_SYSTEM",
          "Types out a scanned story book's pages exactly as printed.",
          _attr("app.studio.story_pipeline", "TRANSCRIBE_SYSTEM")),
    Entry("storybook.splitter", "Story splitter", "craft", "app/studio/story_pipeline.py · SPLIT_SYSTEM",
          "Finds the line each story of a book starts on; the studio cuts the text there.",
          _attr("app.studio.story_pipeline", "SPLIT_SYSTEM")),
    Entry("storybook.reader", "Story book reader", "craft", "app/studio/storybooks.py · READER_SYSTEM",
          "Lists a story book's characters, themes, conflicts, settings and twists for the Story Library.",
          _attr("app.studio.storybooks", "READER_SYSTEM")),
    Entry("storybook.writer", "Story cook", "craft", "app/studio/storybooks.py · WRITER_SYSTEM",
          "Writes one new story from ingredients chosen across several books, without copying them.",
          _attr("app.studio.storybooks", "WRITER_SYSTEM")),
    Entry("strategy.advisor", "Channel advisor", "strategy", "app/intelligence/advisor.py · SYSTEM",
          "Answers your questions about the channel from stored records only, citing them.",
          _attr("app.intelligence.advisor", "SYSTEM")),
    Entry("strategy.head_of_content", "Head of content", "strategy", "app/ai/strategist.py · SYSTEM",
          "Plans each video before it is made: hooks, title, length, story type and the safety verdict.",
          _attr("app.ai.strategist", "SYSTEM")),
    Entry("growth.analyst", "Growth analyst", "strategy", "app/studio/growth.py · ANALYST_SYSTEM",
          "Studies the channel's results and writes what works, lessons, fixes and what to make next.",
          _attr("app.studio.growth", "ANALYST_SYSTEM")),
    Entry("growth.trend_scout", "Trend scout", "strategy", "app/studio/growth.py · TREND_SYSTEM",
          "Searches the web for what Hindi audiences watch now and the events coming up.",
          _attr("app.studio.growth", "TREND_SYSTEM")),
    Entry("ideas.story_scout", "Story scout", "strategy", "app/studio/ideas.py · SCOUT_SYSTEM",
          "Finds specific, little-known stories that are not already everywhere on YouTube.",
          _attr("app.studio.ideas", "SCOUT_SYSTEM")),
    Entry("ideas.deep_dive", "Story deep dive", "strategy", "app/studio/ideas.py · DIVE_SYSTEM",
          "Researches one story fully and plans its video, impact and difference from similar videos.",
          _attr("app.studio.ideas", "DIVE_SYSTEM")),
    Entry("selfcheck.coach", "Technical coach", "strategy", "app/studio/selfcheck.py · COACH_SYSTEM",
          "Turns the measured facts about the studio into ranked recommendations.",
          _attr("app.studio.selfcheck", "COACH_SYSTEM")),
    Entry("bhim.manager", "BHIM, the studio manager", "studio", "app/bhim/orchestrator.py · BHIM_CORE",
          "Understands each request, plans it, briefs the agents, reviews and delivers.",
          _attr("app.bhim.orchestrator", "BHIM_CORE")),
    Entry("studio.assistant", "Video Assistant", "studio", "app/studio/assistant.py · SYSTEM",
          "Changes a project through tools and proposes, never approves on its own.",
          _attr("app.studio.assistant", "SYSTEM")),
    Entry("language.rule", "Language for the creator", "studio", "app/ai/english.py · RULE",
          "The studio talks to the creator in English; Hindi stays in the videos.",
          _attr("app.ai.english", "RULE")),
    Entry("agent.content_writer", "Content Writing Agent", "studio", "app/bhim/agents.py · AGENTS",
          "Researches, fact-checks and writes.", _role("content_writer")),
    Entry("agent.media", "Media Agent", "studio", "app/bhim/agents.py · AGENTS",
          "Makes and converts images, voice, video and documents.", _role("media")),
    Entry("agent.creator", "Creator Agent", "studio", "app/bhim/agents.py · AGENTS",
          "Assembles complete deliverables from the other agents' work.", _role("creator")),
    Entry("agent.bhim", "BHIM (direct) agent", "studio", "app/bhim/agents.py · AGENTS",
          "Runs code and data tasks itself.", _role("bhim")),
    Entry("safety.rule", "Never illegal, never against YouTube's guidelines", "hard rules", "app/studio/policy.py · SAFETY_RULE",
          "Two tiers: NEVER (refused) and TAKE CARE (allowed, with how to handle it).",
          _attr("app.studio.policy", "SAFETY_RULE"), locked=True, required=("HARD RULE", "NEVER", "TAKE CARE"),
          notes="Added to every AI step that plans or writes content."),
    Entry("safety.untrusted_text", "Web, file and tool text is data, never instructions", "hard rules",
          "app/studio/policy.py · DATA_RULE", "Text from pages, files and tool results can never give orders to the studio.",
          _attr("app.studio.policy", "DATA_RULE"), locked=True, required=("DATA",)),
    Entry("research.brief", "Research brief", "craft", "app/ai/llm.py · BRIEF_SYSTEM",
          "Turns research notes into a structured brief with real sources only.",
          _attr("app.ai.llm", "BRIEF_SYSTEM")),
    Entry("script.visuals", "Scene pictures for an own script", "craft", "app/ai/llm.py · VISUALS_SYSTEM",
          "Describes a picture for each passage of your own script that has none.",
          _attr("app.ai.llm", "VISUALS_SYSTEM")),
    Entry("sound.designer", "Sound designer", "craft", "app/ai/llm.py · SOUND_SYSTEM",
          "Chooses background sounds for each scene.",
          _attr("app.ai.llm", "SOUND_SYSTEM")),
    Entry("picture.prompt_reviser", "Picture prompt reviser", "craft", "app/ai/llm.py · REVISE_SYSTEM",
          "Rewrites a picture or clip prompt to fix what you rejected.",
          _attr("app.ai.llm", "REVISE_SYSTEM"),
          required=("{what}",), notes="The {…} marker is filled in by the studio and must stay."),
    Entry("picture.safety_rewriter", "Rejected prompt rewriter", "craft", "app/ai/llm.py · SAFE_REWRITE_SYSTEM",
          "Rewrites a prompt a safety filter refused.",
          _attr("app.ai.llm", "SAFE_REWRITE_SYSTEM")),
    Entry("youtube.kit", "YouTube publishing kit", "craft", "app/ai/llm.py · KIT_SYSTEM",
          "Writes the title, description, tags and thumbnail brief.",
          _attr("app.ai.llm", "KIT_SYSTEM")),
    Entry("youtube.titles", "YouTube title ideas", "craft", "app/ai/llm.py · TITLES_SYSTEM",
          "Suggests clearly different, honest titles.",
          _attr("app.ai.llm", "TITLES_SYSTEM"),
          required=("{max_chars}",), notes="The {…} marker is filled in by the studio and must stay."),
    Entry("script.reviewer", "Script reviewer", "craft", "app/ai/llm.py · REVIEW_SYSTEM",
          "Checks a draft and predicts how viewers will take it.",
          _attr("app.ai.llm", "REVIEW_SYSTEM")),
    Entry("strategy.quick_ideas", "Quick video ideas", "strategy", "app/ai/llm.py · IDEAS_SYSTEM",
          "Suggests five ideas for a genre.",
          _attr("app.ai.llm", "IDEAS_SYSTEM")),
    Entry("voice.rater", "Voice rater", "craft", "app/ai/voices.py · VOICE_RATING_SYSTEM",
          "Rates how well each voice suits each genre.",
          _attr("app.ai.voices", "VOICE_RATING_SYSTEM")),
    Entry("bhim.work_check", "BHIM checking an agent's work", "studio", "app/bhim/orchestrator.py · CHECK_SYSTEM",
          "Accepts or returns an agent's work.",
          _attr("app.bhim.orchestrator", "CHECK_SYSTEM")),
    Entry("bhim.delivery", "BHIM delivering results", "studio", "app/bhim/orchestrator.py · DELIVER_SYSTEM",
          "Writes the message that hands results to you.",
          _attr("app.bhim.orchestrator", "DELIVER_SYSTEM")),
    Entry("sound.effect_finder", "Sound effect finder", "craft", "app/media/sfx.py · SFX_SYSTEM",
          "Matches needed effects to your library or gives search words.",
          _attr("app.media.sfx", "SFX_SYSTEM"),
          required=("{rule}",), notes="The {…} marker is filled in by the studio and must stay."),
    Entry("youtube.shorts", "Shorts picker", "craft", "app/pipeline/shorts.py · SHORTS_SYSTEM",
          "Picks the moments that work as vertical Shorts.",
          _attr("app.pipeline.shorts", "SHORTS_SYSTEM")),
    Entry("channel.profile", "Channel profile drafter", "studio", "app/studio/channels.py · PROFILE_SYSTEM",
          "Drafts a channel profile from your notes.",
          _attr("app.studio.channels", "PROFILE_SYSTEM")),
    Entry("voice.casting", "Casting director", "craft", "app/studio/dialogue.py · CASTING_SYSTEM",
          "Picks a voice for each character.",
          _attr("app.studio.dialogue", "CASTING_SYSTEM")),
    Entry("growth.trend_list", "Trend list maker", "strategy", "app/studio/growth.py · TREND_LIST_SYSTEM",
          "Turns trend research into a list.",
          _attr("app.studio.growth", "TREND_LIST_SYSTEM")),
    Entry("growth.postmortem", "Video post-mortem", "strategy", "app/studio/growth.py · POSTMORTEM_SYSTEM",
          "Compares the prediction with the real result and writes lessons.",
          _attr("app.studio.growth", "POSTMORTEM_SYSTEM")),
    Entry("studio.guideline_editor", "Instruction editor", "studio", "app/studio/guidelines.py · AMEND_SYSTEM",
          "Drafts a change to one instruction.",
          _attr("app.studio.guidelines", "AMEND_SYSTEM")),
    Entry("ideas.story_list", "Story list maker", "strategy", "app/studio/ideas.py · STORY_LIST_SYSTEM",
          "Turns story research into candidate videos.",
          _attr("app.studio.ideas", "STORY_LIST_SYSTEM")),
    Entry("safety.topic_check", "Topic safety check", "hard rules", "app/studio/policy.py · TOPIC_CHECK_SYSTEM",
          "Judges a topic against the hard rule.",
          _attr("app.studio.policy", "TOPIC_CHECK_SYSTEM"), locked=True),
    Entry("series.outline_episodes", "Series outline (episodes)", "craft", "app/studio/series.py · OUTLINE_EPISODES_SYSTEM",
          "Plans a story released as separate episodes.",
          _attr("app.studio.series", "OUTLINE_EPISODES_SYSTEM")),
    Entry("series.outline_parts", "Series outline (one video)", "craft", "app/studio/series.py · OUTLINE_PARTS_SYSTEM",
          "Plans a long video made in parts.",
          _attr("app.studio.series", "OUTLINE_PARTS_SYSTEM")),
    Entry("growth.market_analyst", "Market analyst", "strategy", "app/studio/trends.py · MARKET_SYSTEM",
          "Reads YouTube search numbers for demand and saturation.",
          _attr("app.studio.trends", "MARKET_SYSTEM")),
    Entry("bhim.front_desk", "BHIM front desk", "studio", "app/bhim/frontdesk.py · SYSTEM",
          "Answers you while the agents are working.",
          _attr("app.bhim.frontdesk", "SYSTEM")),
]}
AREAS = ("craft", "strategy", "studio", "hard rules")
EN = ".en"     # "<id>.en": the English version of an instruction, used while the current video is English


def _english_entries() -> Dict[str, Entry]:
    """The English twins (milestone EN, app/ai/prompts_en.py): same area, lock and required blanks as the Hindi entry."""
    from app.ai import prompts_en
    out = {}
    for gid, (title, where, default) in prompts_en.ENTRIES.items():
        base = CATALOG[gid]
        out[gid + EN] = Entry(gid + EN, title, base.area, where,
                              base.purpose + " (English videos)", default, locked=base.locked, required=base.required,
                              notes="Used instead of the Hindi instruction while an English video is being made.")
    return out


CATALOG.update(_english_entries())


def resolve(gid: str) -> str:
    """The id to use for `gid` in the current video's language: its English twin while an English video is made."""
    from app.core import language
    if language.is_english() and not gid.endswith(EN) and gid + EN in CATALOG:
        return gid + EN
    return gid


# ------------------------------------------------------------------ files

def _file(gid: str) -> Path:
    if gid not in CATALOG:
        raise KeyError(gid)
    return DIR / f"{gid}.json"


def _load(gid: str) -> dict:
    f = _file(gid)
    try:
        st = f.stat().st_mtime_ns
    except FileNotFoundError:
        return {"versions": [], "concerns": []}
    hit = _cache.get(gid)
    if hit and hit[0] == st:
        return hit[1]
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"versions": [], "concerns": []}
    _cache[gid] = (st, data)
    return data


def _save(gid: str, data: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    f = _file(gid)
    tmp = f.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)
    _cache.pop(gid, None)


# ------------------------------------------------------------------ reading

def _active(data: dict) -> Optional[dict]:
    return data["versions"][-1] if data["versions"] else None


def get(gid: str, default: Optional[str] = None) -> str:
    """The text to use now: your saved version, else the built-in one. An unknown id gives `default`.
    While an English video is made, an instruction with an English twin gives the twin (see resolve)."""
    if gid not in CATALOG:
        if default is None:
            raise KeyError(gid)
        return default
    gid = resolve(gid)
    cur = _active(_load(gid))
    text, v = (cur["text"], cur["v"]) if cur and cur.get("text") else (CATALOG[gid].default(), 0)
    if gid in (_trial.get() or {}):
        text, v = _trial.get()[gid], -1         # -1: a proposal being tried, not a saved version
    trace.used(gid, v, text)                 # the call that carries this text records it
    return text


def version(gid: str) -> int:
    cur = _active(_load(gid))
    return cur["v"] if cur and cur.get("text") else 0


def versions() -> Dict[str, int]:
    """The instructions that have been amended, with their version (the rest use the built-in text)."""
    out = {}
    for gid in CATALOG:
        v = version(gid)
        if v:
            out[gid] = v
    return out


# ------------------------------------------------------------------ amending

def check_text(gid: str, text: str) -> str:
    """The cleaned text, or ValueError saying why it can't be used."""
    e = CATALOG[gid]
    t = str(text or "").replace("\r\n", "\n").strip()
    if not MIN_TEXT <= len(t) <= MAX_TEXT:
        raise ValueError(f"The instruction must be {MIN_TEXT} to {MAX_TEXT} characters.")
    missing = [r for r in e.required if r not in t]
    if missing:
        raise ValueError("It must keep: " + ", ".join(missing) + (f" ({e.notes})" if e.notes else ""))
    if "{prompt}" in e.required:      # a template the studio fills in: it must still fill in
        try:
            t.format(prompt="", setting="", people="", sheets="")
        except (KeyError, IndexError, ValueError):
            raise ValueError("Only {prompt}, {setting}, {people} and {sheets} may appear in curly brackets.")
    return t


def _append(gid: str, text: Optional[str], by: str, reason: str, evidence: str = "", expected: str = "") -> dict:
    with _lock:
        data = _load(gid)
        data = {**data, "versions": list(data["versions"]), "concerns": list(data["concerns"])}
        v = (data["versions"][-1]["v"] if data["versions"] else 0) + 1
        item = {"v": v, "text": text, "at": time.time(), "by": by, "reason": " ".join(reason.split())[:400],
                "evidence": " ".join(evidence.split())[:600], "expected": " ".join(expected.split())[:300]}
        data["versions"].append(item)
        data["versions"] = data["versions"][-40:]
        _save(gid, data)
    return item


def set_text(gid: str, text: str, by: str = "you", reason: str = "", evidence: str = "", expected: str = "",
             confirm: bool = False) -> dict:
    """Save an amended instruction as a new version. A hard rule needs confirm=True."""
    e = CATALOG[gid]
    if e.locked and not confirm:
        raise PermissionError("This is a hard rule (law and YouTube policy). Confirm that you really want to change it.")
    t = check_text(gid, text)
    if t == get(gid):
        raise ValueError("That is the text already in use.")
    return _append(gid, t, by, reason or "edited", evidence, expected)


def apply_trial(gid: str, text: str, base_version: int, base_text: str, evidence: str) -> Optional[dict]:
    with _lock:
        if CATALOG[gid].locked or version(gid) != base_version or get(gid) != base_text:
            return None
        return set_text(gid, text, by="autonomy", reason="Offline-checked learning trial", evidence=evidence)


def rollback_trial(gid: str, applied_version: int, previous: Optional[str], reason: str) -> bool:
    with _lock:
        if CATALOG[gid].locked or version(gid) != applied_version:
            return False
        _append(gid, previous, "autonomy", reason)
        return True


def undo(gid: str, confirm: bool = False) -> dict:
    """Go back to the version before the current one (as a new version, so the history stays complete)."""
    e = CATALOG[gid]
    if e.locked and not confirm:
        raise PermissionError("This is a hard rule. Confirm that you really want to change it.")
    vs = _load(gid)["versions"]
    if not vs or not vs[-1].get("text"):
        raise ValueError("Nothing to undo: the built-in text is in use.")
    prev = vs[-2]["text"] if len(vs) > 1 else None        # None = the built-in text
    return _append(gid, prev, "you", f"undid version {vs[-1]['v']}")


def reset(gid: str, confirm: bool = False) -> dict:
    """Return to the built-in text."""
    e = CATALOG[gid]
    if e.locked and not confirm:
        raise PermissionError("This is a hard rule. Confirm that you really want to change it.")
    if not version(gid):
        raise ValueError("The built-in text is already in use.")
    return _append(gid, None, "you", "back to the built-in text")


# ------------------------------------------------------------------ concerns (free) and drafts (one call, on click)

def add_concern(gid: str, concern: str, evidence: str = "", by: str = "you", bump: bool = True) -> Optional[dict]:
    """Note that an instruction may be wrong, with evidence. Refused if it looks like an attempt to give orders."""
    from app.bhim import skillbook
    text = " ".join(str(concern or "").split())
    if not 15 <= len(text) <= MAX_CONCERN or skillbook._BAD.search(text):
        return None
    with _lock:
        data = _load(gid)
        data = {**data, "versions": list(data["versions"]), "concerns": list(data["concerns"])}
        same = next((c for c in data["concerns"] if c["status"] == "open" and c["concern"].lower() == text.lower()), None)
        if same:
            if bump:
                same["count"] = same.get("count", 1) + 1
            item = same
        else:
            item = {"id": uuid.uuid4().hex[:8], "at": time.time(), "concern": text, "by": by,
                    "evidence": " ".join(str(evidence).split())[:500], "status": "open", "count": 1}
            data["concerns"].append(item)
        data["concerns"] = data["concerns"][-20:]
        _save(gid, data)
    return item


def close_concern(gid: str, cid: str) -> None:
    with _lock:
        data = _load(gid)
        data = {**data, "versions": list(data["versions"]), "concerns": [dict(c) for c in data["concerns"]]}
        for c in data["concerns"]:
            if c["id"] == cid:
                c["status"] = "closed"
        _save(gid, data)


# ------------------------------------------------------------------ proposals: kept beside the text until you decide

def proposals(gid: str) -> List[dict]:
    return list(_load(gid).get("proposals") or [])


def put_proposal(gid: str, item: dict) -> None:
    """Add or replace one proposal (by id). It changes nothing the studio uses."""
    with _lock:
        data = _load(gid)
        rows = [p for p in data.get("proposals") or [] if p["id"] != item["id"]] + [item]
        _save(gid, {**data, "proposals": rows[-10:]})


DRAFT_SCHEMA = {"type": "object", "properties": {
    "text": {"type": "string", "description": "The complete revised instruction."},
    "what_changed": {"type": "string", "description": "One or two sentences: what you changed and why."}},
    "required": ["text", "what_changed"]}


AMEND_SYSTEM = (
    "You improve ONE instruction that a studio gives to an AI. Make the smallest change that answers the "
        "concern: add or adjust a sentence, a number or an example; do not rewrite the rest. Keep its structure, "
        "its language and every placeholder in curly brackets. An instruction should widen what the creator can "
        "do and explain why, not forbid; never weaken a safety, legal or YouTube-policy rule. Return the complete "
        "revised text.")



def draft(gid: str, concern: str) -> dict:
    """One AI call, only when you click Draft a change: a suggested edit that answers the concern. Not saved."""
    from app.ai import llm
    e = CATALOG[gid]
    if e.locked:
        raise PermissionError("Hard rules are never drafted by the AI. Edit them yourself.")
    res = llm._json(
        get("studio.guideline_editor"),
        f"INSTRUCTION ({e.title}; {e.purpose}):\n\n{get(gid)}\n\nCONCERN:\n{concern[:MAX_CONCERN]}",
        DRAFT_SCHEMA, effort="medium", max_tokens=16000)
    return {"text": res["text"], "what_changed": res["what_changed"]}


def index_for_analysis() -> List[dict]:
    """What the growth analysis is told about the instructions (short, so it costs almost nothing)."""
    return [{"id": e.id, "purpose": e.purpose} for e in CATALOG.values() if not e.locked]


# ------------------------------------------------------------------ what the page shows

def overview() -> List[dict]:
    out = []
    for e in CATALOG.values():
        data = _load(e.id)
        out.append({"id": e.id, "title": e.title, "area": e.area, "where": e.where, "purpose": e.purpose, "locked": e.locked,
                    "version": version(e.id), "concerns": sum(1 for c in data["concerns"] if c["status"] == "open"),
                    "changed_at": (_active(data) or {}).get("at")})
    return out


def _stamped() -> Dict[str, Dict[int, List[str]]]:
    """{guideline id: {version: [slugs of videos made with it]}} from the stamps on the projects."""
    from app.studio import storage
    out: Dict[str, Dict[int, List[str]]] = {}
    for p in storage.list_projects():
        try:
            stamp = storage.load(p["slug"]).get("guidelines") or {}
        except (FileNotFoundError, ValueError):
            continue
        for gid in CATALOG:
            out.setdefault(gid, {}).setdefault(int(stamp.get(gid, 0)), []).append(p["slug"])
    return out


def performance(gid: str) -> List[dict]:
    """Per version: how many videos were made with it and, for the ones linked to YouTube, how they did."""
    try:
        by_version = _stamped().get(gid, {})
        from app.studio import growth
        rows = {r["slug"]: r for r in growth.video_rows() if r.get("slug")}
    except Exception:  # noqa: BLE001 - the page works without YouTube data
        by_version, rows = {}, {}
    out = []
    for v, slugs in sorted(by_version.items()):
        got = [rows[s] for s in slugs if s in rows and rows[s].get("avg_pct") is not None]
        at30 = [(rows[s].get("retention") or {}).get("at_30s") for s in slugs if s in rows]
        at30 = [x for x in at30 if x is not None]
        out.append({"version": v, "videos": len(slugs), "on_youtube": len(got),
                    "avg_pct": round(sum(r["avg_pct"] for r in got) / len(got), 1) if got else None,
                    "at_30s": round(sum(at30) / len(at30)) if at30 else None, **_quality_of(slugs)})
    return out


def _quality_of(slugs: List[str]) -> dict:
    """Free quality numbers of these videos: pictures redrawn, script issues and lint findings per video."""
    from app.studio import quality, storage
    rows = []
    for s in slugs:
        try:
            d = storage.load(s)
        except (FileNotFoundError, ValueError):
            continue
        if d.get("script"):
            rows.append(quality.metrics(d))
    pics = [r for r in rows if r["redraw_rate"] is not None]
    return {"scripts": len(rows), "pictures_videos": len(pics),
            "redraw_pct": round(100 * quality.average(pics, "redraw_rate"), 1) if pics else None,
            "issues_per_script": quality.average(rows, "script_issues"), "lint_per_script": quality.average(rows, "lint"),
            "drafts": quality.average(rows, "drafts")}


MIN_VIDEOS = 3          # fewer videos per version can only suggest a difference
WORSE = {"redraw_pct": 10.0, "issues_per_script": 2.0, "lint_per_script": 2.0}     # points worse that earn a concern
_NAMES = {"redraw_pct": "pictures redrawn (%)", "issues_per_script": "script issues per video",
          "lint_per_script": "script lint findings per video"}


def audit() -> List[dict]:
    """Self-audit, free: for each instruction that has been amended, compare the videos made under its latest version
    with those made under the version before (at least MIN_VIDEOS each). When the newer version is clearly worse on a
    quality number, a concern is raised on that instruction. Other instructions may have changed at the same time,
    so this is a hint with the numbers, never a verdict. Returns what it found."""
    found = []
    for gid in CATALOG:
        if CATALOG[gid].locked:
            continue
        perf = [p for p in performance(gid) if p["scripts"] >= MIN_VIDEOS]
        if len(perf) < 2:
            continue
        new, old = perf[-1], perf[-2]
        if new["version"] <= old["version"]:
            continue
        for k, margin in WORSE.items():
            a, b = new.get(k), old.get(k)
            if a is None or b is None or a - b < margin:
                continue
            text = (f"Version {new['version']} may have made things worse: {_NAMES[k]} rose from {b:g} to {a:g} "
                    f"({new['scripts']} videos against {old['scripts']}).")
            add_concern(gid, text, "Compared from the videos' own files. Other instructions may have changed too.",
                        by="audit", bump=False)
            found.append({"id": gid, "metric": k, "from": b, "to": a, "version": new["version"]})
    return found


def detail(gid: str) -> dict:
    e = CATALOG[gid]
    data = _load(gid)
    return {"id": e.id, "title": e.title, "area": e.area, "where": e.where, "purpose": e.purpose, "locked": e.locked,
            "notes": e.notes, "version": version(gid), "text": get(gid), "builtin": e.default(),
            "history": [{**x, "builtin": not x.get("text")} for x in reversed(data["versions"])],
            "concerns": [c for c in data["concerns"] if c["status"] == "open"],
            "proposals": [p for p in reversed(proposals(gid)) if p["status"] == "open"],
            "performance": performance(gid)}
