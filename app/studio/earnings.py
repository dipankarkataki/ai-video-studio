"""Earnings and the road to monetization, from each connected channel's own YouTube figures. No AI call, no cost.

Money is only ever what YouTube reports: it needs the "money reports" permission (one reconnect) and a channel that
is in the YouTube Partner Program. Nothing is estimated in its place.

The goal figures are the studio's count from YouTube Analytics (watch time of long videos and live streams, views of
Shorts, subscribers, public uploads). YouTube's Earn tab is the official count: it also leaves out private, unlisted,
deleted and advertised views, which these reports can't separate.

Thresholds: support.google.com/youtube/answer/72851, /13429240 and /12843009, read on 17 Dec 2026 (RULES_CHECKED).
"""
import time
from datetime import date, timedelta
from typing import List, Optional

from app.core import logs
from app.studio import channels, cost_review, growth, storage, youtube

log = logs.get("earnings")

RULES_CHECKED = "2026-12-17"
CHANGE = date(2027, 2, 1)          # new applicants need double the watch hours / Shorts views from this day
FRESH_S = 6 * 3600                 # figures older than this are fetched again when the page is opened
PACE_DAYS = 28                     # the recent pace the dates are projected from
HORIZON = 5 * 365                  # further than this is "not at this pace"
LONG = ("videoOnDemand", "liveStream")

TIERS = [
    {"id": "early", "name": "Early access: memberships, Super Chat, Shopping", "money": "No ad revenue yet",
     "subs": 500, "uploads": 3, "hours": 3000, "shorts": 3_000_000},
    {"id": "full", "name": "Full monetization: ad revenue (apply before 1 Feb 2027)", "money": "Ads and YouTube Premium",
     "subs": 1000, "hours": 4000, "shorts": 10_000_000, "until": CHANGE},
    {"id": "full2027", "name": "Full monetization: ad revenue (from 1 Feb 2027)", "money": "Ads and YouTube Premium",
     "subs": 1000, "hours": 8000, "shorts": 20_000_000, "from": CHANGE},
]

# what YouTube also asks and no report can tell: you tick these yourself
CHECKLIST = {
    "two_step": "2-Step Verification is on for the Google account",
    "no_strikes": "No active Community Guidelines strikes",
    "policies": "The videos follow YouTube's monetization policies (original, not mass-produced or reused)",
    "advanced": "Advanced features are unlocked (YouTube Studio → Settings → Channel → Feature eligibility)",
    "adsense": "An AdSense for YouTube account is ready to link",
    "country": "You live in a country where the Partner Program is available (India is)",
}


def _file(yid: str) -> str:
    return f"earnings-{yid}.json"


def _today() -> date:
    return date.today()


# ------------------------------------------------------------------ fetching (read-only, free)

def _by_day(start: str) -> List[dict]:
    wanted = "views,estimatedMinutesWatched,engagedViews,subscribersGained,subscribersLost"
    try:
        return youtube._report(wanted, "day,creatorContentType", start=start, sort="day")
    except RuntimeError as e:                  # engagedViews is newer than some reports
        log.info("daily report without engaged views: %s", str(e)[:150])
        return youtube._report(wanted.replace(",engagedViews", ""), "day,creatorContentType", start=start, sort="day")


def _month_start(d: date, back: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - back, 12)
    return date(y, m + 1, 1)


def _money(token_scope: bool) -> dict:
    """What YouTube says the channel earned. `state`: ok | reconnect | not_monetized | unavailable."""
    if not token_scope:
        return {"state": "reconnect"}
    today = _today()
    year = (today - timedelta(days=365)).isoformat()
    try:
        months = youtube._report("estimatedRevenue,estimatedAdRevenue,grossRevenue,cpm,monetizedPlaybacks,adImpressions",
                                 "month", start=_month_start(today, 11).isoformat(), end=_month_start(today, 0).isoformat(),
                                 sort="month")
    except RuntimeError as e:
        why = str(e)
        if " 403" in why:                      # YouTube answers 403 to a channel outside the Partner Program
            return {"state": "not_monetized"}
        if " 401" in why:
            return {"state": "reconnect"}
        return {"state": "unavailable", "why": why[:200]}

    def more(fn):
        try:
            return fn()
        except RuntimeError as e:              # one breakdown YouTube won't give never hides the totals
            log.info("revenue breakdown not available: %s", str(e)[:150])
            return []
    return {
        "state": "ok", "currency": "USD", "months": months,
        "days": more(lambda: youtube._report("estimatedRevenue", "day", start=(today - timedelta(days=28)).isoformat(), sort="day")),
        "videos": more(lambda: youtube._report("estimatedRevenue,views,estimatedMinutesWatched", "video", start=year,
                                               sort="-estimatedRevenue", max_results=25)),
        "countries": more(lambda: youtube._report("estimatedRevenue", "country", start=year, sort="-estimatedRevenue",
                                                  max_results=10)),
    }


def fetch(yid: str) -> dict:
    """Ask YouTube again for one connected channel and keep the answer (readable by you only)."""
    today = _today()
    with youtube.use(yid):
        ch = youtube.channel_info()
        rows = _by_day((today - timedelta(days=365)).isoformat())
        videos = youtube._videos(ch["uploads"], limit=200, own=True)
        try:
            top = youtube._report("views,estimatedMinutesWatched,subscribersGained", "video",
                                  start=(today - timedelta(days=365)).isoformat(), sort="-estimatedMinutesWatched", max_results=15)
        except RuntimeError as e:
            log.info("top videos not available: %s", str(e)[:150])
            top = []
        money = _money(youtube.has_money_scope(yid))
    got = {"at": time.time(), "channel": ch, "days": rows, "top": top, "money": money,
           "videos": [{k: v.get(k) for k in ("id", "title", "published", "privacy", "short", "duration")} for v in videos]}
    youtube._write(_file(yid), got)
    return got


def saved(yid: str) -> dict:
    return youtube._read(_file(yid), {}) or {}


# ------------------------------------------------------------------ counting

def _sum(rows: List[dict], key: str, since: date, kinds=None) -> float:
    return sum(float(r.get(key) or 0) for r in rows
               if r.get("day", "") > since.isoformat() and (kinds is None or r.get("creatorContentType") in kinds))


def _daily(rows: List[dict], value, days: int, end: date) -> List[list]:
    """[[date, value]] for the last `days` days up to `end`, days with nothing included."""
    got: dict = {}
    for r in rows:
        got[r.get("day")] = got.get(r.get("day"), 0.0) + value(r)
    return [[d, round(got.get(d, 0.0), 2)] for d in ((end - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1))]


def days_until(history: List[list], rate: float, target: float, window: int) -> Optional[int]:
    """Days until the total of the last `window` days reaches `target`, adding `rate` a day from now: what drops out of
    the window as it moves is taken off. None = never at this pace."""
    today = _today()
    old = [(date.fromisoformat(d), v) for d, v in history if v]
    for t in range(0, HORIZON + 1):
        cut = today + timedelta(days=t - window)
        if sum(v for d, v in old if d > cut) + rate * min(t, window) >= target:
            return t
    return None


def figures(got: dict) -> dict:
    """What counts today, the recent pace, and the daily history behind them."""
    today = _today()
    rows = got.get("days") or []
    through = max((r.get("day", "") for r in rows), default="") or (today - timedelta(days=3)).isoformat()
    end = date.fromisoformat(through)
    engaged = any("engagedViews" in r for r in rows)
    shorts_key = "engagedViews" if engaged else "views"
    pace_from = end - timedelta(days=PACE_DAYS)
    pace = {
        "subs": (_sum(rows, "subscribersGained", pace_from) - _sum(rows, "subscribersLost", pace_from)) / PACE_DAYS,
        "hours": _sum(rows, "estimatedMinutesWatched", pace_from, LONG) / 60 / PACE_DAYS,
        "shorts": _sum(rows, shorts_key, pace_from, ("shorts",)) / PACE_DAYS,
    }
    public = [v for v in got.get("videos") or [] if v.get("privacy") == "public"]
    since90 = (today - timedelta(days=90)).isoformat()
    return {
        "through": through, "shorts_counted": "engaged views" if engaged else "views",
        "subs": int((got.get("channel") or {}).get("subscribers") or 0),
        "uploads": sum(v.get("published", "") >= since90 for v in public),
        "hours": round(_sum(rows, "estimatedMinutesWatched", today - timedelta(days=365), LONG) / 60, 1),
        "shorts": int(_sum(rows, shorts_key, today - timedelta(days=90), ("shorts",))),
        "pace": {k: round(v, 3) for k, v in pace.items()},
        "history": {
            "hours": _daily(rows, lambda r: float(r.get("estimatedMinutesWatched") or 0) / 60
                            if r.get("creatorContentType") in LONG else 0.0, 365, end),
            "shorts": _daily(rows, lambda r: float(r.get(shorts_key) or 0) if r.get("creatorContentType") == "shorts" else 0.0, 90, end),
            "subs": _daily(rows, lambda r: float(r.get("subscribersGained") or 0) - float(r.get("subscribersLost") or 0), 90, end),
            "views": _daily(rows, lambda r: float(r.get("views") or 0), 90, end),
        },
    }


def _goal(have: float, need: float, eta: Optional[int], pace: float, window: Optional[int]) -> dict:
    """One requirement: where you are, when the current pace gets there, and the daily pace that would."""
    done = have >= need
    out = {"have": have, "need": need, "done": done, "share": round(min(1.0, have / need), 4),
           "days": 0 if done else eta, "pace": pace}
    if not done:
        # in a moving window the pace must fill the whole window; a total can simply be divided over half a year
        out["per_day"] = round(need / window, 2) if window and window <= 180 else round((need - have) / 182, 2)
    return out


def progress(f: dict) -> List[dict]:
    today = _today()
    out = []
    for t in TIERS:
        if (t.get("until") and today >= t["until"]):
            continue
        p = f["pace"]
        goals = {
            "subs": _goal(f["subs"], t["subs"], None if p["subs"] <= 0 else int(-(-(t["subs"] - f["subs"]) // p["subs"])),
                          p["subs"], None),
            "hours": _goal(f["hours"], t["hours"], days_until(f["history"]["hours"], p["hours"], t["hours"], 365), p["hours"], 365),
            "shorts": _goal(f["shorts"], t["shorts"], days_until(f["history"]["shorts"], p["shorts"], t["shorts"], 90),
                            p["shorts"], 90),
        }
        if t.get("uploads"):
            have = f["uploads"]
            goals["uploads"] = {"have": have, "need": t["uploads"], "done": have >= t["uploads"],
                                "share": round(min(1.0, have / t["uploads"]), 4), "days": 0 if have >= t["uploads"] else None}
        # subscribers AND (watch hours OR Shorts views) (AND uploads)
        views = [g["days"] for g in (goals["hours"], goals["shorts"]) if g["days"] is not None]
        need = [goals["subs"]["days"], min(views) if views else None]
        eta = None if None in need or (goals.get("uploads") and not goals["uploads"]["done"]) else max(need)
        if eta is not None and eta > HORIZON:
            eta = None
        reached = bool(goals["subs"]["done"] and (goals["hours"]["done"] or goals["shorts"]["done"])
                       and goals.get("uploads", {}).get("done", True))
        item = {"id": t["id"], "name": t["name"], "money": t["money"], "goals": goals, "reached": reached,
                "eta": None if eta is None else (today + timedelta(days=eta)).isoformat(),
                "starts": t["from"].isoformat() if t.get("from") and today < t["from"] else None}
        for g in goals.values():
            if g.get("days") is not None:
                g["date"] = (today + timedelta(days=g["days"])).isoformat() if g["days"] <= HORIZON else None
        out.append(item)
    return out


def per_video(f: dict, got: dict) -> dict:
    """What one more video like your own average brings, over the last year (only videos that were watched)."""
    top = got.get("top") or []
    long_ids = {v["id"] for v in got.get("videos") or [] if not v.get("short") and v.get("privacy") == "public"}
    watched = [r for r in top if r.get("video") in long_ids]
    if not watched:
        return {}
    hours = sum(float(r.get("estimatedMinutesWatched") or 0) for r in watched) / 60 / len(watched)
    subs = sum(float(r.get("subscribersGained") or 0) for r in watched) / len(watched)
    return {"videos": len(watched), "hours": round(hours, 2), "subs": round(subs, 2)}


# ------------------------------------------------------------------ what the page shows

def _spent(yid: str) -> Optional[float]:
    """The studio's AI spend on the videos made for this YouTube channel (its price estimates)."""
    mine = {c["id"] for c in channels.list_all() if growth.yt_for(c["id"]) == yid}
    total = 0.0
    for p in storage.list_projects():
        if p.get("part_of") or p.get("channel_id") not in mine:
            continue
        try:
            total += cost_review.brief(storage.load(p["slug"]))["usd"]
        except (FileNotFoundError, ValueError):
            continue
    return round(total, 2)


def checklist(yid: str) -> dict:
    ticked = (youtube._read("monetization-checklist.json", {}) or {}).get(yid) or []
    return {k: {"label": v, "done": k in ticked} for k, v in CHECKLIST.items()}


def tick(yid: str, key: str, done: bool) -> dict:
    if key not in CHECKLIST:
        raise ValueError("Unknown item")
    if yid not in {a["id"] for a in youtube.accounts()}:
        raise ValueError("That channel isn't connected")
    all_ = youtube._read("monetization-checklist.json", {}) or {}
    ticked = set(all_.get(yid) or []) - {key}
    all_[yid] = sorted(ticked | ({key} if done else set()))
    youtube._write("monetization-checklist.json", all_)
    return checklist(yid)


def channel_report(yid: str) -> dict:
    """Everything the page shows for one channel, from what was last fetched."""
    acc = next((a for a in youtube.accounts() if a["id"] == yid), {})
    got = saved(yid)
    out = {"id": yid, "title": (got.get("channel") or {}).get("title") or acc.get("title"), "thumb": acc.get("thumb"), "needs_reconnect": acc.get("needs_reconnect"),
           "money_permission": youtube.has_money_scope(yid), "fetched_at": got.get("at"),
           "stale": not got or time.time() - got.get("at", 0) > FRESH_S, "checklist": checklist(yid)}
    if not got:
        return out
    f = figures(got)
    titles = {v["id"]: v for v in got.get("videos") or []}

    def named(rows):
        return [{**r, "title": (titles.get(r.get("video")) or {}).get("title") or r.get("video")} for r in rows]
    money = got.get("money") or {"state": "reconnect"}
    if money["state"] == "reconnect" and youtube.has_money_scope(yid):
        money = {"state": "refresh"}             # permission given since the last fetch
    if money["state"] == "ok":
        money = {**money, "videos": named(money.get("videos") or []),
                 "year": round(sum(float(m.get("estimatedRevenue") or 0) for m in money.get("months") or []), 2),
                 "last28": round(sum(float(d.get("estimatedRevenue") or 0) for d in money.get("days") or []), 2)}
    return {**out, "channel": got.get("channel"), "money": money, "spent_usd": _spent(yid),
            "figures": {k: v for k, v in f.items() if k != "history"},
            "history": {k: v[-90:] for k, v in f["history"].items()},
            "tiers": progress(f), "top": named(got.get("top") or []), "per_video": per_video(f, got)}


def channel_ids(profile: Optional[str]) -> List[str]:
    """The YouTube channel(s) the page is about: the selected profile's, else every connected one."""
    if profile:
        yid = growth.yt_for(profile)
        return [yid] if yid else []
    return [a["id"] for a in youtube.accounts()]
