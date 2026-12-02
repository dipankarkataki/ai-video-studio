"""Chat memory for the agents: what they see of a conversation, kept small and never forgetful.

The old way showed the last 14 messages and silently lost everything older. Now:
- WINDOW: the newest messages that fit a size budget (not a fixed count), so a long message does not crowd out the rest;
- SUMMARY: what scrolled out of the window is kept as a short running summary, written by the planning call BHIM already
  makes for every message - no extra AI call. The summary is stored with the chat (and copied to the database);
- every message keeps its full text in the chat file; only what is SHOWN to the model is limited.
"""
import time
from typing import List, Tuple

WINDOW_CHARS = 18000        # the newest messages shown in full, up to this many characters
LINE_CHARS = 2500           # one message is cut to this when shown (a long one also lives in a chat file)
MIN_MESSAGES = 4            # always show at least the last few, however long they are
OLD_LINE_CHARS = 300        # an older message is handed over for summarising in this much text
OLD_BATCH = 40              # at most this many older messages are summarised in one go
SUMMARY_CHARS = 2400


def visible(d: dict) -> List[Tuple[int, dict]]:
    """(index, message) for every message that counts as conversation (steering notes are not)."""
    return [(i, m) for i, m in enumerate(d.get("messages") or []) if not m.get("steer")]


OPEN = {"Pending", "Assigned", "In Progress", "Waiting for Dependency", "Awaiting User Approval", "Failed"}   # as in bhim/store.py


def tasks_in_view(tasks: List[dict], recent_done: int = 8, cap: int = 20) -> List[dict]:
    """The tasks the planner needs: all that are still open or failed (they may need a decision), then the latest finished
    ones. A plain 'last 12' dropped an old open task as soon as newer ones were added."""
    open_ = [t for t in tasks if t.get("status") in OPEN]
    done = [t for t in tasks if t.get("status") not in OPEN][-recent_done:]
    keep = {id(t) for t in open_[-cap:]} | {id(t) for t in done}
    return [t for t in tasks if id(t) in keep]


def window(d: dict, budget: int = WINDOW_CHARS) -> List[Tuple[int, dict]]:
    """The newest messages that fit the budget, oldest first."""
    out, used = [], 0
    for i, m in reversed(visible(d)):
        cost = min(len(m.get("text") or ""), LINE_CHARS) + 40
        if out and len(out) >= MIN_MESSAGES and used + cost > budget:
            break
        out.append((i, m))
        used += cost
    return list(reversed(out))


def unsummarised(d: dict, win: List[Tuple[int, dict]]) -> List[Tuple[int, dict]]:
    """Messages older than the window that the summary does not cover yet."""
    first = win[0][0] if win else 0
    done = int((d.get("memory") or {}).get("upto", -1))
    return [(i, m) for i, m in visible(d) if i < first and i > done][:OLD_BATCH]      # the oldest not yet covered, so nothing is skipped


def summary(d: dict) -> str:
    return ((d.get("memory") or {}).get("summary") or "").strip()


def block(d: dict) -> str:
    """The summary as a section of the prompt ('' when the chat is still short)."""
    s = summary(d)
    return f"Earlier in this chat (a summary of what is no longer shown):\n{s}\n\n" if s else ""


def to_summarise(d: dict, win: List[Tuple[int, dict]]) -> Tuple[str, int]:
    """(text, last message number it covers): the older messages to fold into the summary, shortened. ('', -1) when nothing is new."""
    old = unsummarised(d, win)
    if not old:
        return "", -1
    lines = [f"{m['role'].upper()}: {(m.get('text') or '')[:OLD_LINE_CHARS]}" for _, m in old]
    return ("Older messages that are no longer shown. In the field `memory`, return ONE updated running summary of the whole "
            "chat so far (merge these into the existing summary above; keep decisions, names, preferences, chosen channel, "
            "file names, what was made and what is still open; under 350 words; plain text):\n" + "\n".join(lines), old[-1][0])


def store(d: dict, text: str, upto: int) -> None:
    """Keep a new summary and remember which messages it covers (inside a store.update callback)."""
    text = (text or "").strip()[:SUMMARY_CHARS]
    if not text or upto < 0:
        return
    d["memory"] = {"summary": text, "upto": upto, "at": time.time()}
