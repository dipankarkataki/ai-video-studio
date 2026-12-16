"""The Earnings page (real revenue, road to monetization) and "No long video needed". YouTube is faked."""
import time
from datetime import date, timedelta

import pytest
from fastapi import HTTPException

from app.api import projects, publish_page
from app.studio import earnings, overview, series, storage, youtube

TODAY = date.today()


def _days(n, hours_per_day=2.0, shorts_per_day=100, subs_per_day=1):
    rows = []
    for i in range(3, n + 3):
        d = (TODAY - timedelta(days=i)).isoformat()
        rows.append({"day": d, "creatorContentType": "videoOnDemand", "views": 50, "engagedViews": 40,
                     "estimatedMinutesWatched": hours_per_day * 60, "subscribersGained": subs_per_day, "subscribersLost": 0})
        rows.append({"day": d, "creatorContentType": "shorts", "views": shorts_per_day * 2, "engagedViews": shorts_per_day,
                     "estimatedMinutesWatched": 600, "subscribersGained": 0, "subscribersLost": 0})
    return rows


def _got(**kw):
    return {"at": time.time(), "channel": {"subscribers": 100, "title": "T"}, "days": _days(100), "top": [],
            "videos": [{"id": "a", "privacy": "public", "published": TODAY.isoformat(), "short": False},
                       {"id": "b", "privacy": "private", "published": TODAY.isoformat(), "short": False}], **kw}


def test_counted_the_way_youtube_counts_it():
    f = earnings.figures(_got())
    assert f["subs"] == 100 and f["uploads"] == 1                      # a private video is not a public upload
    assert f["hours"] == 200.0                                          # Shorts watch time never counts as watch hours
    assert f["shorts"] == 87 * 100 and f["shorts_counted"] == "engaged views"   # the last 90 days, by engaged views
    assert f["pace"]["subs"] == pytest.approx(1.0)                      # the last 28 days of data


def test_a_date_is_given_only_when_the_window_can_ever_fill():
    f = earnings.figures(_got())
    full = next(t for t in earnings.progress(f) if t["id"] == "full2027")
    assert full["goals"]["subs"]["date"] and full["goals"]["subs"]["days"] == 900
    assert full["goals"]["hours"]["days"] is None                       # 2 h a day is 730 h a year, never 8,000
    assert full["eta"] is None and not full["reached"]
    assert earnings.days_until([], 10, 3000, 365) == 300
    assert earnings.days_until([], 10, 4000, 365) is None


def test_hours_that_leave_the_window_are_taken_off():
    old = [[(TODAY - timedelta(days=360)).isoformat(), 900.0]]
    assert earnings.days_until(old, 10, 1000, 365) == 100              # the 900 h drop out after 5 days
    assert earnings.days_until(old, 25, 1000, 365) == 4                # fast enough to get there before they do


def test_the_new_thresholds_replace_the_old_ones_on_1_february_2027(monkeypatch):
    f = earnings.figures(_got())
    monkeypatch.setattr(earnings, "_today", lambda: date(2027, 1, 31))
    before = [t["id"] for t in earnings.progress(f)]
    monkeypatch.setattr(earnings, "_today", lambda: date(2027, 2, 1))
    assert before == ["early", "full", "full2027"] and [t["id"] for t in earnings.progress(f)] == ["early", "full2027"]


@pytest.mark.parametrize("error,state", [("YouTube API 403: Forbidden", "not_monetized"),
                                         ("YouTube API 401: Insufficient permission", "reconnect"),
                                         ("YouTube API 500: backend", "unavailable")])
def test_revenue_is_only_what_youtube_reports(monkeypatch, error, state):
    def fail(*a, **k):
        raise RuntimeError(error)
    monkeypatch.setattr(youtube, "_report", fail)
    got = earnings._money(True)
    assert got["state"] == state and "months" not in got
    assert earnings._money(False) == {"state": "reconnect"}             # no permission: nothing is asked


def test_the_page_shows_revenue_and_keeps_the_checklist(studio, monkeypatch):
    acc = [{"id": "UC1", "title": "T", "thumb": "", "needs_reconnect": False}]
    monkeypatch.setattr(youtube, "accounts", lambda: acc)
    monkeypatch.setattr(youtube, "has_money_scope", lambda y: True)
    money = {"state": "ok", "months": [{"month": "2026-12", "estimatedRevenue": 12.5, "cpm": 1.0}],
             "days": [{"day": TODAY.isoformat(), "estimatedRevenue": 2.0}], "videos": [], "countries": []}
    youtube._write("earnings-UC1.json", _got(money=money))
    got = earnings.channel_report("UC1")
    assert got["money"]["year"] == 12.5 and got["money"]["last28"] == 2.0 and got["figures"]["subs"] == 100
    assert got["checklist"]["adsense"]["done"] is False
    earnings.tick("UC1", "adsense", True)
    assert earnings.checklist("UC1")["adsense"]["done"] is True
    with pytest.raises(ValueError):
        earnings.tick("UC2", "adsense", True)


def test_sign_in_asks_to_read_revenue_but_never_to_change_the_channel():
    assert youtube.MONEY_SCOPE.endswith("yt-analytics-monetary.readonly") and youtube.MONEY_SCOPE in youtube.SCOPES
    assert not any(s.endswith("/auth/youtube") or s.endswith("force-ssl") for s in youtube.SCOPES)


# ------------------------------------------------------------------ "No long video needed"

def _long(studio, publish_as="one"):
    slug = storage.unique_slug("लंबी कहानी")
    parts = []
    for k in (1, 2):
        p = f"{slug}-part-{k}"
        storage.create_project(p, {"topic": p, "stage": "done", "settings": {"genre": "mystery"},
                                   "part_of": {"id": slug, "k": k, "n": 2},
                                   "script": {"title_hi": f"भाग {k}", "scenes": []},
                                   "final": {"video": "publish/v.mp4", "youtube": {"title": f"भाग {k}"}}, "job": {"state": "done"}})
        parts.append({"k": k, "slug": p, "status": "done"})
    storage.create_project(slug, {"topic": "लंबी कहानी", "kind": "series", "stage": "parts", "settings": {"genre": "mystery"},
                                  "series": {"n": 2, "publish_as": publish_as, "parts": parts}, "approvals": {},
                                  "job": {"state": "idle"}})
    return slug


def test_no_long_video_needed_completes_it_without_making_anything(studio):
    slug = _long(studio)
    assert overview.card(storage.load(slug))["can_skip_full"]
    assert overview.attention(storage.load(slug))["kind"] == "merge"
    assert publish_page.publish_list()["ready"] == []                   # parts of a joined video aren't listed
    projects.no_full_video(slug)
    d = storage.load(slug)
    assert d["stage"] == "done" and series.full_video_skipped(d) and overview.attention(d) is None
    assert not (d.get("final") or {}).get("video") and not studio.image_calls and not studio.tts_calls
    assert sorted(x["slug"] for x in publish_page.publish_list()["ready"]) == [f"{slug}-part-1", f"{slug}-part-2"]
    with pytest.raises(HTTPException):
        projects.no_full_video(slug)
    projects.want_full_video(slug)                                      # undone
    assert storage.load(slug)["stage"] == "parts" and series.can_merge(storage.load(slug)) is None


def test_no_long_video_needed_waits_for_every_part(studio):
    slug = _long(studio, "episodes")
    storage.update(slug, lambda x: x["series"]["parts"][1].__setitem__("status", "making"))
    assert not overview.card(storage.load(slug))["can_skip_full"]
    with pytest.raises(HTTPException) as e:
        projects.no_full_video(slug)
    assert e.value.status_code == 409


def test_reopening_a_part_brings_the_long_video_back(studio):
    slug = _long(studio)
    projects.no_full_video(slug)
    projects.reopen(f"{slug}-part-2")
    d = storage.load(slug)
    assert d["stage"] == "parts" and not series.full_video_skipped(d)
