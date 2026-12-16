"""The context builder (T10): what an AI step is told about the channel and video, from one place.

It reuses the existing sources, keeps them within a size budget, says which were used (they go on the call's execution
record) and only ever reads the video's own channel. With nothing new to add the text is what the pipeline always sent.
"""
from typing import List, Optional, Tuple

from app.media import frame
from app.ai import strategist
from app.core import trace
from app.studio import channels, growth, lessons, playbook, policy, prefs, storage, youtube

BUDGET = 12_000                 # characters; about 3,000 tokens
RECENT = 3
# what is given up first when it doesn't fit; the channel, the video's plan and the content rule are never dropped
DROP_ORDER = ("performance", "attention", "lessons", "playbook")


def attention_line(d: dict) -> str:
    g = (d.get("settings") or {}).get("genre")
    if not g or not prefs.value("USE_ATTENTION_MODEL"):
        return ""
    try:
        from app.studio import attention
        return attention.for_prompt(g, (d.get("settings") or {}).get("channel_id") or "", frame.of(d))
    except Exception:  # noqa: BLE001 - timing advice never blocks a video
        return ""


def _performance(cid: Optional[str], shape: str) -> str:
    """How this channel's last published videos did. Only videos made here for this very channel are read."""
    if not cid:
        return ""
    try:
        mine = {}
        for row in storage.list_projects():
            d = storage.load(row["slug"])
            if d.get("youtube_id") and (d.get("settings") or {}).get("channel_id") == cid:
                mine[d["youtube_id"]] = d
        if not mine:
            return ""
        with growth.scope(cid):
            videos = [v for v in youtube.data().get("videos", []) if v.get("id") in mine and (v.get("a") or {}).get("avg_pct")
                      and frame.of_upload(v, mine[v["id"]]) == shape]          # like with like
    except Exception:  # noqa: BLE001 - past results never block a video
        return ""
    videos.sort(key=lambda v: str(v.get("published") or ""), reverse=True)
    lines = [f"- {str(v.get('title') or '')[:80]}: {v['a']['avg_pct']:.0f}% watched on average, {v['a'].get('views', 0)} views"
             for v in videos[:RECENT]]
    return "HOW THIS CHANNEL'S RECENT VIDEOS DID (learn from it; a few videos are not proof):\n" + "\n".join(lines) if lines else ""


def _sources(d: dict, purpose: str) -> list:
    """[(name, text)] of everything that has something to say, in the order it is told: what stays the same between
    videos first, this video's plan last (the AI bills a repeated start of a prompt at a quarter of the price)."""
    cid = (d.get("settings") or {}).get("channel_id")
    parts = [("channel", channels.brief(channels.get(cid))), ("playbook", playbook.for_prompt(cid, frame.of(d))),
             ("attention", attention_line(d)), ("content rule", policy.script_rule(d) if d.get("settings") else ""),
             ("performance", _performance(cid, frame.of(d))), ("lessons", lessons.for_prompt(purpose) if purpose else ""),
             ("plan", strategist.for_prompt(d.get("brief")))]
    return [(name, text) for name, text in parts if text]


def build(d: dict, purpose: str = "", budget: int = BUDGET) -> Tuple[str, List[str]]:
    """(text, names of the sources in it). purpose: "script" or "pictures" adds the lessons for that work."""
    parts = _sources(d, purpose)
    for victim in DROP_ORDER:                     # whole sources only: a half rule is worse than none
        if sum(len(t) + 2 for _, t in parts) <= budget:
            break
        parts = [(name, text) for name, text in parts if name != victim]
    return "\n\n".join(t for _, t in parts), [n for n, _ in parts]


def for_step(d: dict, purpose: str = "") -> str:
    """The context for the next AI call, noting its sources on that call's record."""
    text, names = build(d, purpose)
    trace.sources(names)
    return text


# ------------------------------------------------------------------ for BHIM's agents (T11)

AGENT_BUDGET = 3_000            # about 750 tokens on top of a task
NEEDS = {"content_writer": ("script", ("channel", "playbook", "content rule", "lessons", "performance")),
         "media": ("pictures", ("channel", "content rule", "lessons")),
         "creator": ("script", ("channel", "playbook", "plan", "content rule", "lessons"))}
BASIC = ("channel", "content rule")           # any other agent: who it is for and the rule


def for_agent(project: Optional[str], agent: str) -> Tuple[str, List[str]]:
    """The slice of the context that fits an agent's work, for the channel of the chat's video. Without a linked video
    there is no channel to be sure of, so nothing is added."""
    if not project:
        return "", []
    try:
        d = storage.load(project)
    except (OSError, ValueError):
        return "", []
    purpose, wanted = NEEDS.get(agent, ("", BASIC))
    chosen = [(n, x) for n, x in _sources(d, purpose) if n in wanted]
    for victim in DROP_ORDER:
        if sum(len(x) + 2 for _, x in chosen) <= AGENT_BUDGET:
            break
        chosen = [(n, x) for n, x in chosen if n != victim]
    return "\n\n".join(x for _, x in chosen)[:AGENT_BUDGET], [n for n, _ in chosen]

