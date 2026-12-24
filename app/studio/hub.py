"""The studio's agent hub: one definition per studio agent, one way to start it.

The Grow page, BHIM (run_studio_agent), the autopilot and the Studio Doctor's schedule all start studio agents here,
so each agent is defined once: what it does, which data it touches (locks - agents on the same data take turns)
and which running work already covers it (joins - asking for an analysis while a sync, which ends with one, is
running joins the sync instead of paying twice). Everything runs on the task runner (app/core/tasks.py).
"""
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from app.core import language
from app.core import logs, tasks

log = logs.get("hub")


@dataclass(frozen=True)
class StudioAgent:
    kind: str
    name: str                     # shown on Runs & queue
    title: str                    # what it is doing, while it runs
    run: Callable[[Callable[[str], None]], Optional[str]]
    locks: List[str] = field(default_factory=list)       # "{p}" = the channel profile, "{lang}" = its language (EN)
    joins: List[str] = field(default_factory=list)
    per_channel: bool = True      # False: one studio-wide run (e.g. the Doctor)
    needs_youtube: bool = False
    link: str = "#grow"


# ------------------------------------------------------------------ what each agent does

def _learn(say=None) -> None:
    """Warehouse + attention model for the profile in scope (never fails the run it is part of)."""
    from app.studio import attention, warehouse
    try:
        warehouse.sync_all()
        attention.model(save=True)
    except Exception as e:  # noqa: BLE001
        log.warning("learning step skipped: %s", e)


def _sync_and_analyze(say) -> None:
    from app.studio import growth, youtube
    youtube.sync(say)
    say("Saving the history and updating the attention model…")
    _learn()
    say("BHIM is studying your channel: what works, what to make next…")
    growth.analyze()


def _analyze(say) -> None:
    from app.studio import growth
    growth.analyze()


def _stories(say) -> None:
    from app.studio import ideas
    ideas.discover(say)


def _demand(say) -> None:
    from app.studio import trends
    trends.scan(say)


def _selfcheck(say) -> None:
    from app.studio import selfcheck
    selfcheck.coach()


def _doctor(say) -> Optional[str]:
    from app.studio import doctor
    return doctor.scan()


AGENTS: Dict[str, StudioAgent] = {a.kind: a for a in (
    StudioAgent("sync", "YouTube sync", "Pulling your channel's data, then analysing…", _sync_and_analyze,
                locks=["yt:{p}"], needs_youtube=True),
    StudioAgent("analyze", "Growth analysis", "Studying trends and your channel…", _analyze,
                locks=["yt:{p}"], joins=["sync:{p}"]),
    StudioAgent("stories", "Story scout", "Searching the web for little-known stories…", _stories,
                locks=["stories:{p}"]),
    StudioAgent("demand", "Demand map", "Reading YouTube: what your viewers watch right now…", _demand,
                locks=["demand"], joins=["demand:{lang}"]),        # one map per language: Hindi/India, English/US
    StudioAgent("selfcheck", "Self-check", "Checking how the studio can get smarter…", _selfcheck),
    StudioAgent("attention", "Attention model", "Updating the attention model from your data…", _learn,
                locks=["yt:{p}"], joins=["sync:{p}"]),
    StudioAgent("doctor", "Studio Doctor", "Auditing the studio…", _doctor, per_channel=False, link="#doctor"),
)}


class NotConnected(Exception):
    pass


def start(kind: str, profile: Optional[str] = None, title: str = "", quiet: bool = False) -> dict:
    """Start (or join) a studio agent for a channel profile. Returns its task."""
    from app.studio import growth, youtube
    a = AGENTS.get(kind)
    if not a:
        raise KeyError(kind)
    scope = profile if a.per_channel else None
    if a.needs_youtube:
        with growth.scope(scope):
            if not youtube.connected():
                raise NotConnected("Connect this channel's YouTube first (or link the profile to a connected channel)")
    p = scope or "all"
    from app.studio import channels
    lang = language.of_channel(channels.get(scope)) if scope else language.current()

    def work(say):
        with growth.scope(scope):
            return a.run(say)

    return tasks.submit(kind, title or a.title, work, scope=scope, link=a.link, quiet=quiet,
                        locks=[x.format(p=p, lang=lang) for x in a.locks], joins=[x.format(p=p, lang=lang) for x in a.joins],
                        retry={"type": "agent", "kind": kind, "profile": scope})


def status(profile: Optional[str] = "*") -> List[dict]:
    """Studio agent tasks (running first), for BHIM and the pages."""
    return [t for t in tasks.listing(profile) if t["kind"] in AGENTS]


def catalog() -> List[dict]:
    return [{"kind": a.kind, "name": a.name, "per_channel": a.per_channel, "needs_youtube": a.needs_youtube}
            for a in AGENTS.values()]
