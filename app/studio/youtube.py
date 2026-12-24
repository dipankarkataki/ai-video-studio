"""YouTube connection: sign in with Google (on this computer only) and pull the channel's analytics.

Security: the OAuth client secret and the tokens stay in workspace/youtube/ (git-ignored, readable only by you) and
are only ever sent to Google's own servers (accounts.google.com, oauth2.googleapis.com, googleapis.com). Nothing is
logged or shown in the UI except the channel's name. The studio can read your figures (revenue included), and upload; it can't edit or delete.

Several Google logins: a "Personal" OAuth client only works for the login that created it, so every connected channel
keeps the client it signed in with. Adding another login's client never signs the other channels out.

workspace/youtube/
  client.json  - the OAuth client (Desktop app) added last: used for the next new sign-in
  accounts/    - one file per connected channel: its tokens and its own OAuth client
  token.json   - a copy of the channel the analytics read
  data.json    - the last sync: channel, videos (stats, analytics, retention curve, reach), search terms, audience
"""
import base64
import contextvars
import csv
import hashlib
import io
import json
import os
import re
import secrets
import threading
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from contextlib import contextmanager
from typing import Dict, List, Optional
from urllib.parse import urlencode

import requests

from app.core import logs, provider_health
from app.core.config import ROOT
from app.studio import prefs

DIR = ROOT / "workspace" / "youtube"
SCOPES = ["https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly",
          "https://www.googleapis.com/auth/youtube.upload",   # upload videos + set thumbnails (can't delete or edit others)
          "https://www.googleapis.com/auth/yt-analytics-monetary.readonly"]   # read the revenue reports (Earnings page)
UPLOAD_SCOPE = SCOPES[2]
MONEY_SCOPE = SCOPES[3]
CAPTIONS_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - a public endpoint, not a secret
REVOKE = "https://oauth2.googleapis.com/revoke"
DATA_API = "https://www.googleapis.com/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
REPORTING = "https://youtubereporting.googleapis.com/v1"
REACH_REPORT = "channel_reach_basic_a1"   # thumbnail impressions + click-through rate (bulk, daily)
DEFINITIONS = {                              # what each figure is, in YouTube Analytics' terms
    "subs_lost": "Viewers who unsubscribed, counted from this video",
    "traffic": "Views by where YouTube says they came from (insightTrafficSourceType)",
    "subscribed": "Views split by whether the viewer was subscribed when watching (subscribedStatus)",
}
MARKET_FRESH_HOURS = 12      # other channels are asked again only after this
MARKET_HISTORY = 180         # days of their figures kept
EXTRA_FRESH_DAYS = 3         # an older video's breakdown is asked for again only after this
RETENTION_VIDEOS = 30                     # newest videos whose retention curve is pulled each sync
log = logs.get("youtube")
_lock = threading.Lock()
_pending: Dict[str, dict] = {}            # OAuth state → PKCE verifier + redirect (in memory, 10 minutes)
_missing: contextvars.ContextVar = contextvars.ContextVar("yt_missing", default=None)     # reports a sync could not get


class NotConnected(RuntimeError):
    pass


# Which connected YouTube channel the current request/job works with (None = the analytics/primary one).
# The active channel profile sets it, so data never mixes between channels.
_account: contextvars.ContextVar = contextvars.ContextVar("yt_account", default=None)


@contextmanager
def use(channel_id: Optional[str]):
    tok = _account.set(channel_id or None)
    try:
        yield
    finally:
        _account.reset(tok)


def current() -> Optional[str]:
    return _account.get()


def _data_name() -> str:
    cur = current()
    return f"data-{cur}.json" if cur else "data.json"


def _f(name: str) -> Path:
    return DIR / name


def _read(name: str, default=None):
    try:
        return json.loads(_f(name).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def _write(name: str, data, private: bool = True) -> None:
    """Everything here (sign-ins and the channel's own analytics) is readable by the owner only."""
    f = _f(name)
    f.parent.mkdir(parents=True, exist_ok=True)
    for folder in {DIR, f.parent}:
        os.chmod(folder, 0o700)
    tmp = f.with_name(f".{f.stem}-{uuid.uuid4().hex}.tmp")      # its own: the sync and a request may write at once
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(f)


# ------------------------------------------------------------------ OAuth client + sign-in

def client() -> Optional[dict]:
    """The OAuth client for a new sign-in: the one added last, else .env (YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET)."""
    c = _read("client.json")
    if c and c.get("client_id") and c.get("client_secret"):
        return c
    cid, sec = os.environ.get("YOUTUBE_CLIENT_ID", ""), os.environ.get("YOUTUBE_CLIENT_SECRET", "")
    return {"client_id": cid, "client_secret": sec} if cid and sec else None


def _client_of(token: dict) -> Optional[dict]:
    """The client a channel signed in with (a refresh token only works with that one)."""
    return token.get("client") or client()


def _keep_clients() -> None:
    """Channels connected before each kept its own client: pin today's client to them before it is replaced."""
    c = client()
    if not c:
        return
    with _lock:
        names = ["token.json"] + [f"accounts/{f.name}" for f in (DIR / "accounts").glob("*.json")]
        for name in names:
            t = _read(name)
            if t and t.get("refresh_token") and not t.get("client"):
                _write(name, {**t, "client": c}, private=True)


def save_client(raw: dict) -> None:
    """Accepts Google's downloaded client JSON ({"installed": {...}} or {"web": {...}}) or {client_id, client_secret}."""
    c = raw.get("installed") or raw.get("web") or raw
    cid, sec = str(c.get("client_id", "")).strip(), str(c.get("client_secret", "")).strip()
    if not cid.endswith(".apps.googleusercontent.com") or len(sec) < 10:
        raise ValueError("That doesn't look like a Google OAuth client (client_id ending in .apps.googleusercontent.com "
                         "and its client_secret)")
    _keep_clients()
    _write("client.json", {"client_id": cid, "client_secret": sec}, private=True)


def auth_url(redirect_uri: str, channel_id: Optional[str] = None) -> str:
    """Google's sign-in page. With channel_id, sign in again with the client that channel already uses."""
    known = next((a["id"] for a in accounts() if a["id"] == channel_id), None)
    c = _client_of(_read(f"accounts/{known}.json") or {}) if known else client()
    if not c:
        raise NotConnected("Add your Google OAuth client first")
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    now = time.time()
    for k in [k for k, v in _pending.items() if now - v["at"] > 600]:
        _pending.pop(k, None)
    _pending[state] = {"verifier": verifier, "redirect": redirect_uri, "client": c, "at": now}
    return AUTH + "?" + urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join([*SCOPES, CAPTIONS_SCOPE] if any(prefs.value(k) for k in
                          ("YOUTUBE_CAPTIONS", "YOUTUBE_COMMENT_MINING", "YOUTUBE_PACKAGING_EDITS")) else SCOPES),
        "access_type": "offline", "prompt": "consent select_account",
        "include_granted_scopes": "true",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})


def finish(code: str, state: str) -> dict:
    p = _pending.pop(state, None)
    if not p or time.time() - p["at"] > 600:
        raise ValueError("The sign-in link expired or didn't start here - try Connect again")
    c = p["client"]
    r = requests.post(TOKEN_URL, data={"code": code, "client_id": c["client_id"], "client_secret": c["client_secret"],
                                   "redirect_uri": p["redirect"], "grant_type": "authorization_code",
                                   "code_verifier": p["verifier"]}, timeout=30)
    if r.status_code != 200:
        raise ValueError(f"Google refused the sign-in ({r.status_code}): {r.json().get('error_description', '')[:200]}")
    t = r.json()
    if not t.get("refresh_token"):
        raise ValueError("Google didn't return a long-lived token - remove the studio's access at "
                         "myaccount.google.com/permissions and connect again")
    tok = {"refresh_token": t["refresh_token"], "access_token": t["access_token"],
           "expires": time.time() + int(t.get("expires_in", 3600)) - 60, "scope": t.get("scope", ""), "client": c}
    r = requests.get(f"{DATA_API}/channels", params={"part": "snippet", "mine": "true"},
                     headers={"Authorization": f"Bearer {t['access_token']}"}, timeout=30)
    items = (r.json().get("items") or []) if r.status_code == 200 else []
    if not items:
        raise ValueError("This Google account has no YouTube channel - pick the account (or brand channel) that owns it")
    cid, sn = items[0]["id"], items[0]["snippet"]
    tok.update(channel_id=cid, title=sn["title"], thumb=sn["thumbnails"]["default"]["url"])
    _write(f"accounts/{cid}.json", tok, private=True)          # every connected channel keeps its own sign-in
    primary = _read("token.json") or {}
    if not primary.get("refresh_token") or primary.get("channel_id") in (None, cid):
        _write("token.json", tok, private=True)               # the channel the analytics read
    log.info("YouTube connected: %s", sn["title"])
    return {"id": cid, "title": sn["title"]}


def connected() -> bool:
    name = f"accounts/{current()}.json" if current() else "token.json"
    return bool((_read(name) or {}).get("refresh_token"))


def accounts() -> List[dict]:
    """Connected YouTube channels (no secrets): which can upload, need a new sign-in, or feed the analytics."""
    primary = (_read("token.json") or {}).get("channel_id")
    out = []
    for f in sorted((DIR / "accounts").glob("*.json")) if (DIR / "accounts").exists() else []:
        t = _read(f"accounts/{f.name}") or {}
        if t.get("refresh_token"):
            out.append({"id": t.get("channel_id"), "title": t.get("title"), "thumb": t.get("thumb"),
                        "can_upload": UPLOAD_SCOPE in (t.get("scope") or ""), "primary": t.get("channel_id") == primary,
                        "can_caption": CAPTIONS_SCOPE in (t.get("scope") or "").split(),
                        "needs_reconnect": bool(t.get("needs_reconnect"))})
    return out


def has_money_scope(cid: str) -> bool:
    """Was the channel's sign-in given permission to read revenue? (Older sign-ins need one reconnect.)"""
    return MONEY_SCOPE in ((_read(f"accounts/{cid}.json") or {}).get("scope") or "")


def set_primary(cid: str) -> None:
    t = _read(f"accounts/{cid}.json")
    if not t:
        raise ValueError("That channel isn't connected")
    _write("token.json", t, private=True)


def disconnect(cid: Optional[str] = None) -> None:
    """Remove a channel's sign-in (default: the analytics channel)."""
    cid = cid or (_read("token.json") or {}).get("channel_id")
    for name in [f"accounts/{cid}.json"] if cid else []:
        t = _read(name) or {}
        if t.get("refresh_token"):
            try:
                requests.post(REVOKE, params={"token": t["refresh_token"]}, timeout=15)
            except requests.RequestException:
                pass
        _f(name).unlink(missing_ok=True)
    if not cid or (_read("token.json") or {}).get("channel_id") in (cid, None):
        _f("token.json").unlink(missing_ok=True)
        rest = accounts()
        if rest:
            set_primary(rest[0]["id"])


def _access(cid: Optional[str] = None) -> str:
    """A fresh access token for a connected channel (default: the analytics channel)."""
    cid = cid or current()
    name = f"accounts/{cid}.json" if cid else "token.json"
    with _lock:
        t = _read(name)
        if not t or not t.get("refresh_token"):
            raise NotConnected("YouTube isn't connected")
        if time.time() < t.get("expires", 0):
            return t["access_token"]
        c = _client_of(t)
        if not c:
            raise NotConnected("The Google OAuth client is missing")
        r = requests.post(TOKEN_URL, data={"client_id": c["client_id"], "client_secret": c["client_secret"],
                                       "refresh_token": t["refresh_token"], "grant_type": "refresh_token"}, timeout=30)
        if r.status_code != 200:
            try:
                why = r.json().get("error", "")
            except ValueError:
                why = ""
            if why not in ("invalid_grant", "invalid_client", "deleted_client", "unauthorized_client"):
                raise RuntimeError(f"Google couldn't renew the YouTube sign-in ({r.status_code}) - try again shortly")
            _write(name, {**t, "needs_reconnect": True}, private=True)
            if t.get("channel_id") and name == "token.json":      # the accounts list reads the channel's own file
                own = _read(f"accounts/{t['channel_id']}.json")
                if own and own.get("refresh_token") == t["refresh_token"]:
                    _write(f"accounts/{t['channel_id']}.json", {**own, "needs_reconnect": True}, private=True)
            raise NotConnected(f"YouTube access for {t.get('title') or 'this channel'} was removed or expired - "
                               "reconnect it on the Grow page")
        n = r.json()
        t.update(access_token=n["access_token"], expires=time.time() + int(n.get("expires_in", 3600)) - 60, client=c)
        t.pop("needs_reconnect", None)
        _write(name, t, private=True)
        return t["access_token"]


RETRY_ON = (429, 500, 502, 503, 504)         # worth asking again; anything else is an answer
RETRY_WAITS = (1.0, 4.0)


def _get(url: str, **params) -> dict:
    for wait in (*RETRY_WAITS, None):
        r = requests.get(url, params={k: v for k, v in params.items() if v is not None},
                         headers={"Authorization": f"Bearer {_access()}"}, timeout=60)
        if r.status_code not in RETRY_ON or wait is None:
            break
        time.sleep(wait)                     # a read: asking again changes nothing and costs no money
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = r.text[:200]
        if r.status_code in RETRY_ON or (r.status_code == 403 and any(k in msg.lower() for k in ("quota", "rate limit"))):
            provider_health.failure("YouTube")
        raise RuntimeError(f"YouTube API {r.status_code}: {msg[:300]}")
    return r.json()


# ------------------------------------------------------------------ pulling the data

def channel_info() -> dict:
    items = _get(f"{DATA_API}/channels", part="snippet,statistics,contentDetails", mine="true").get("items") or []
    if not items:
        raise RuntimeError("This Google account has no YouTube channel")
    c = items[0]
    st = c.get("statistics", {})
    return {"id": c["id"], "title": c["snippet"]["title"], "thumb": c["snippet"]["thumbnails"]["default"]["url"],
            "since": c["snippet"].get("publishedAt", "")[:10],
            "subscribers": int(st.get("subscriberCount", 0)), "views": int(st.get("viewCount", 0)),
            "videos": int(st.get("videoCount", 0)),
            "uploads": c["contentDetails"]["relatedPlaylists"]["uploads"]}


def _iso_seconds(d: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def _shape(item: dict) -> Optional[str]:
    """"vertical" or "horizontal" from the file's pixels (only the owner can read them); None when YouTube doesn't say."""
    st = (((item.get("fileDetails") or {}).get("videoStreams")) or [{}])[0]
    w, h = st.get("widthPixels"), st.get("heightPixels")
    if not w or not h:
        return None
    if st.get("rotation") in ("clockwise", "counterClockwise"):
        w, h = h, w
    return "vertical" if h >= w else "horizontal"


def _details(ids: str, own: bool) -> list:
    basic = "snippet,statistics,contentDetails"
    if own:
        try:
            return _get(f"{DATA_API}/videos", part=basic + ",status,fileDetails", id=ids).get("items", [])
        except RuntimeError as e:       # without them the sync still works; shapes then come from the studio's projects
            log.info("video file details not available: %s", str(e)[:150])
    return _get(f"{DATA_API}/videos", part=basic, id=ids).get("items", [])


def _videos(uploads: str, limit: int = 200, own: bool = False) -> List[dict]:
    ids, token = [], None
    while len(ids) < limit:
        r = _get(f"{DATA_API}/playlistItems", part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token)
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            break
    out = []
    for i in range(0, len(ids), 50):
        for v in _details(",".join(ids[i:i + 50]), own):
            st, sn = v.get("statistics", {}), v["snippet"]
            secs = _iso_seconds(v["contentDetails"].get("duration", ""))
            out.append({"id": v["id"], "title": sn["title"], "published": sn["publishedAt"][:10],
                        "published_at": sn["publishedAt"],
                        "thumb": (sn.get("thumbnails", {}).get("medium") or {}).get("url", ""),
                        "tags": sn.get("tags", [])[:20], "duration": secs, "shape": _shape(v),
                        # a Short is a tall or square video of up to 3 minutes; unknown shape: the old 60 s rule
                        "short": (_shape(v) == "vertical" and secs <= 180) if _shape(v) else secs <= 60,
                        "privacy": (v.get("status") or {}).get("privacyStatus"),
                        "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                        "comments": int(st.get("commentCount", 0))})
    return out


def _report(metrics: str, dimensions: str = "", start: str = "2010-01-01", end: Optional[str] = None,
            filters: str = "", sort: str = "", max_results: int = 0) -> List[dict]:
    r = _get(ANALYTICS, ids="channel==MINE", startDate=start, endDate=end or date.today().isoformat(),
             metrics=metrics, dimensions=dimensions or None, filters=filters or None, sort=sort or None,
             maxResults=max_results or None)
    cols = [h["name"] for h in r.get("columnHeaders", [])]
    return [dict(zip(cols, row, strict=False)) for row in r.get("rows") or []]


def _safe(what: str, fn, default):
    try:
        return fn()
    except NotConnected:
        raise
    except Exception as e:  # noqa: BLE001 - one missing report never breaks the sync
        log.info("YouTube %s not available: %s", what, str(e)[:200])
        missing = _missing.get()
        if missing is not None:
            missing.append({"report": re.sub(r" [\w-]{11}$", "", what), "why": str(e)[:200]})
        return default


def reach_requested_days_ago() -> Optional[float]:
    """How long ago the studio asked YouTube for the click-through report (data follows by itself, after about 2 days)."""
    t = (_read("reach-job.json", {}) or {}).get("created_at")
    return round((time.time() - t) / 86400, 1) if t else None


def _reach(old: dict) -> Dict[str, dict]:
    """Thumbnail impressions + CTR per video from the Reporting API's daily reach report (first data ~2 days after
    the job is created). Returns {video_id: {impressions, ctr}} summed over the downloaded days."""
    jobs = _get(f"{REPORTING}/jobs").get("jobs", [])
    job = next((j for j in jobs if j.get("reportTypeId") == REACH_REPORT), None)
    if not job:
        r = requests.post(f"{REPORTING}/jobs", json={"reportTypeId": REACH_REPORT, "name": "studio reach"},
                          headers={"Authorization": f"Bearer {_access()}"}, timeout=30)
        log.info("YouTube reach report job created (%s) - first data in about 2 days", r.status_code)
        _write("reach-job.json", {"created_at": time.time(), "status": r.status_code})
        return old
    reports = _get(f"{REPORTING}/jobs/{job['id']}/reports").get("reports", [])
    agg: Dict[str, dict] = {}
    for rep in sorted(reports, key=lambda x: x.get("startTime", ""), reverse=True)[:28]:
        r = requests.get(rep["downloadUrl"], headers={"Authorization": f"Bearer {_access()}"}, timeout=120)
        if r.status_code != 200:
            continue
        for row in csv.DictReader(io.StringIO(r.text)):
            vid = row.get("video_id")
            if not vid:
                continue
            a = agg.setdefault(vid, {"impressions": 0, "clicks": 0.0})
            imp = int(float(row.get("video_thumbnail_impressions") or 0))
            a["impressions"] += imp
            a["clicks"] += imp * float(row.get("video_thumbnail_impressions_ctr") or 0)
    for a in agg.values():
        a["ctr"] = round(a["clicks"] / a["impressions"], 4) if a["impressions"] else None
        a.pop("clicks")
    return agg or old


def _comments(vids: List[dict], n_videos: int = 8, per_video: int = 20) -> None:
    """Attach bounded samples of public comments without collecting author information."""
    for v in [x for x in vids if x.get("privacy") == "public" and not x.get("short")][:n_videos]:
        try:
            r = _get(f"{DATA_API}/commentThreads", part="snippet", videoId=v["id"], maxResults=per_video,
                     order="relevance", textFormat="plainText")
        except (RuntimeError, requests.RequestException) as e:
            log.info("Comment sample unavailable for %s: %s", v["id"], type(e).__name__)
            if "quota" in str(e).lower() or "429" in str(e):
                break
            continue
        v["comment_sample"] = []
        for item in (r.get("items") or [])[:per_video]:
            comment = item.get("snippet", {}).get("topLevelComment") or {}
            c = comment.get("snippet") or {}
            if comment.get("id") and c.get("textDisplay"):
                v["comment_sample"].append({"id": comment["id"], "text": c["textDisplay"][:300],
                                            "likes": c.get("likeCount", 0), "published_at": c.get("publishedAt")})


def _comp_name() -> str:
    return f"competitors-{current()}.json" if current() else "competitors.json"


def competitors() -> List[str]:
    return list((_read(_comp_name(), {}) or {}).get("handles", []))


def set_competitors(handles: List[str]) -> List[str]:
    import re
    clean = []
    for h in handles:
        h = h.strip()
        m = re.search(r"youtube\.com/(@[\w.\-]+)", h)
        h = m.group(1) if m else h
        if h and not h.startswith("@") and not h.startswith("UC"):
            h = "@" + h
        if re.fullmatch(r"@[\w.\-]{2,60}|UC[\w\-]{20,24}", h) and h not in clean:
            clean.append(h)
    _write(_comp_name(), {**(_read(_comp_name(), {}) or {}), "handles": clean[:10]})
    return clean[:10]


def _market() -> List[dict]:
    """Competitors' latest videos with an outlier score (views ÷ that channel's median): proven demand right now.
    Public figures only, about 3 quota units a channel, asked at most every MARKET_FRESH_HOURS; each day's figures are
    kept so change can be seen."""
    import statistics
    watched = competitors()
    saved = _read(_comp_name(), {}) or {}
    if saved.get("fetched") == watched and time.time() - saved.get("fetched_at", 0) < MARKET_FRESH_HOURS * 3600:
        return saved.get("market", [])
    out, history, failed = [], saved.get("history") or {}, []
    today = date.today().isoformat()
    for h in watched:
        try:
            params = {"forHandle": h} if h.startswith("@") else {"id": h}
            items = _get(f"{DATA_API}/channels", part="snippet,statistics,contentDetails", **params).get("items") or []
            if not items:
                continue
            c = items[0]
            vids = _videos(c["contentDetails"]["relatedPlaylists"]["uploads"], limit=25)
        except Exception as e:  # noqa: BLE001 - one channel that can't be read doesn't lose the others
            failed.append(f"{h}: {str(e)[:120]}")
            continue
        views = [v["views"] for v in vids if not v["short"]] or [1]
        med = max(1, statistics.median(views))
        for v in vids:
            out.append({"channel": c["snippet"]["title"], "subs": int(c["statistics"].get("subscriberCount", 0)),
                        "title": v["title"], "published": v["published"], "views": v["views"],
                        "minutes": round(v["duration"] / 60, 1), "short": v["short"],
                        "outlier": round(v["views"] / med, 2), "id": v["id"], "thumb": v["thumb"]})
        month = (date.today() - timedelta(days=28)).isoformat()
        row = {"date": today, "channel": c["snippet"]["title"],
               **{k: int(c["statistics"][n]) if n in c["statistics"] else None          # a hidden figure stays unknown
                  for k, n in (("subs", "subscriberCount"), ("views", "viewCount"), ("videos", "videoCount"))},
               "median_views": int(med), "uploads_28d": sum(v["published"] >= month for v in vids)}
        history[h] = ([x for x in history.get(h, []) if x["date"] != today] + [row])[-MARKET_HISTORY:]
    out = sorted(out, key=lambda x: -x["outlier"])
    if failed and not out:
        raise RuntimeError("; ".join(failed))
    for f in failed:
        _missing.get([]).append({"report": "competitor", "error": f})
    _write(_comp_name(), {**saved, "handles": watched, "history": history, "market": out,
                          "fetched": watched, "fetched_at": time.time() if not failed else 0})
    return out


def competitor_tracking() -> List[dict]:
    """Each watched channel now, and against the oldest figures kept from the last 28 days."""
    history = (_read(_comp_name(), {}) or {}).get("history") or {}
    since = (date.today() - timedelta(days=28)).isoformat()
    out = []
    for h in competitors():
        rows = history.get(h) or []
        if not rows:
            continue
        now = rows[-1]
        then = next((x for x in rows if x["date"] >= since and x["date"] < now["date"]), None)
        change = {k: now[k] - then[k] if then and now.get(k) is not None and then.get(k) is not None else None
                  for k in ("subs", "views", "videos")}
        out.append({"handle": h, **now, "since": then["date"] if then else None, "change": change})
    return out


def sync(progress=None) -> dict:
    """Pull the channel's data; what could not be fetched is kept with it, so the page can say so."""
    missing: list = []
    token = _missing.set(missing)
    try:
        data = _sync(progress)
    except Exception as e:
        old = _read(_data_name(), {}) or {}
        _write(_data_name(), {**old, "last_error": {"at": time.time(), "why": str(e)[:300]}})
        raise
    finally:
        _missing.reset(token)
    seen = {}
    for m in missing:
        seen.setdefault((m["report"], m["why"]), {**m, "videos": 0})["videos"] += 1
    data["problems"] = list(seen.values())
    _write(_data_name(), data)
    if prefs.value("YOUTUBE_COMMENT_MINING") and (cid := (data.get("channel") or {}).get("id")):
        try:
            from app.intelligence.ingestion import IngestionService
            IngestionService().comments(cid, data.get("videos", []))
        except Exception as e:  # noqa: BLE001 - a mirror failure must not fail a completed sync
            log.info("Comment mirror skipped: %s", type(e).__name__)
    return data


def _sync(progress=None) -> dict:
    """Pull everything the growth agents use. Cheap on quota: one call per 50 videos + a few reports."""
    say = progress or (lambda m: None)
    old = _read(_data_name(), {}) or {}
    say("Reading your channel…")
    ch = channel_info()
    say("Listing your videos…")
    vids = _videos(ch["uploads"], own=True)
    today = date.today()
    say("Pulling views, watch time and % watched per video…")
    per = {r["video"]: r for r in _safe("video metrics", lambda: _report(
        "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,subscribersGained,subscribersLost,shares,comments",
        "video", sort="-views", max_results=200), [])}
    old_ret = {v["id"]: v for v in old.get("videos", []) if v.get("retention")}
    for v in vids:
        a = per.get(v["id"])
        if a:
            v["a"] = {"views": int(a["views"]), "minutes": int(a["estimatedMinutesWatched"]),
                      "avg_view_s": int(a["averageViewDuration"]), "avg_pct": round(float(a["averageViewPercentage"]), 1),
                      "subs": int(a["subscribersGained"]), "shares": int(a["shares"])}
            if "subscribersLost" in a:
                v["a"]["subs_lost"] = int(a["subscribersLost"])
    say("Pulling the retention curve of your newest videos…")
    for v in vids[:RETENTION_VIDEOS]:
        prev = old_ret.get(v["id"])
        if prev and prev.get("retention_at", 0) > time.time() - 3 * 86400 and v["published"] < (today - timedelta(days=30)).isoformat():
            v["retention"], v["retention_at"] = prev["retention"], prev["retention_at"]
            continue
        rows = _safe(f"retention {v['id']}", lambda vid=v["id"]: _report(
            "audienceWatchRatio,relativeRetentionPerformance", "elapsedVideoTimeRatio", filters=f"video=={vid}"), [])
        if rows:
            v["retention"] = [[float(r["elapsedVideoTimeRatio"]), round(float(r["audienceWatchRatio"]), 4),
                               round(float(r["relativeRetentionPerformance"]), 3)] for r in rows]
            v["retention_at"] = time.time()
    say("Pulling where each newest video's views came from…")
    _extras(vids[:RETENTION_VIDEOS], {v["id"]: v for v in old.get("videos", [])}, today)
    say("Pulling search terms, traffic sources and your audience…")
    start90 = (today - timedelta(days=90)).isoformat()
    data = {
        "synced_at": time.time(), "channel": ch, "videos": vids,
        "daily": _safe("daily", lambda: _report("views,estimatedMinutesWatched,subscribersGained", "day",
                                                start=start90, sort="day"), []),
        "traffic": _safe("traffic", lambda: _report("views,estimatedMinutesWatched", "insightTrafficSourceType",
                                                    start=start90, sort="-views"), []),
        "search_terms": _safe("search terms", lambda: _report(
            "views", "insightTrafficSourceDetail", start=start90, filters="insightTrafficSourceType==YT_SEARCH",
            sort="-views", max_results=25), []),
        "audience": _safe("demographics", lambda: _report("viewerPercentage", "ageGroup,gender", start=start90), []),
        "countries": _safe("countries", lambda: _report("views", "country", start=start90, sort="-views",
                                                        max_results=10), []),
        "devices": _safe("devices", lambda: _report("views", "deviceType", start=start90, sort="-views"), []),
    }
    if prefs.value("YOUTUBE_COMMENT_MINING"):
        say("Sampling comments on recent public videos…")
        _comments(vids)
    if competitors():
        say("Checking what's working for the channels you watch…")
        data["market"] = _safe("market", _market, old.get("market", []))
    say("Pulling thumbnail impressions and click-through…")
    reach = _safe("reach", lambda: _reach(old.get("reach", {})), old.get("reach", {}))
    data["reach"] = reach
    for v in vids:
        if v["id"] in reach:
            v["reach"] = reach[v["id"]]
    _write(_data_name(), data)
    log.info("YouTube sync: %d videos", len(vids))
    return data


def _extras(vids: List[dict], old: dict, today: date) -> None:
    """Each video's traffic sources and subscribed/unsubscribed views. Kept from the last sync while still fresh, so a
    repeat asks for nothing again; a report YouTube won't give leaves the last figures (or none) - never a guess."""
    for v in vids:
        prev = old.get(v["id"]) or {}
        v.update({k: prev[k] for k in ("traffic", "subscribed", "extra_at") if k in prev})
        fresh = prev.get("extra_at", 0) > time.time() - EXTRA_FRESH_DAYS * 86400
        if fresh or (prev.get("extra_at") and v["published"] < (today - timedelta(days=90)).isoformat()):
            continue
        traffic = _safe(f"traffic {v['id']}", lambda vid=v["id"]: _report(
            "views", "insightTrafficSourceType", filters=f"video=={vid}", sort="-views"), None)
        status = _safe(f"subscribed {v['id']}", lambda vid=v["id"]: _report("views", "subscribedStatus", filters=f"video=={vid}"), None)
        if traffic is not None:
            v["traffic"] = [[r["insightTrafficSourceType"], int(r["views"])] for r in traffic]
        if status is not None:
            v["subscribed"] = {r["subscribedStatus"]: int(r["views"]) for r in status}
        if traffic is not None or status is not None:
            v["extra_at"] = time.time()


def data() -> dict:
    d = _read(_data_name(), {}) or {}
    if not d and current():                      # data synced before channels were kept apart
        legacy = _read("data.json", {}) or {}
        if (legacy.get("channel") or {}).get("id") == current():
            return legacy
    return d


def status() -> dict:
    d = data()
    return {"client": bool(client()), "connected": connected(), "channel": (d.get("channel") or {}).get("title"),
            "synced_at": d.get("synced_at"), "videos": len(d.get("videos", [])), "accounts": accounts(),
            "problems": d.get("problems") or [], "last_error": d.get("last_error"),
            "not_collected": ["Viewer comments (needs permission to manage the channel, which the studio doesn't ask for)"]}
