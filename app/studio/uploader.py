"""Upload a finished video (or one of its Shorts) to its YouTube channel.

The destination: the project's channel profile → its linked YouTube channel; else the only connected channel.
Resumable upload in 8 MB chunks (an interrupted upload continues where it stopped; Stop works between chunks),
then the custom thumbnail. Every upload declares altered/synthetic content (AI voice and pictures), sets the
language to the video's own (Hindi or English), made-for-kids from the genre, the category, and privacy: private, unlisted, public or scheduled.

Note: YouTube locks uploads from API projects that haven't passed its free compliance audit to PRIVATE.
After the audit (YouTube API Services form) public and scheduled uploads work as chosen.
"""
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests

from app.core import language
from app.core import cancel
from app.studio import channels, genres, prefs, storage, youtube

UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
CAPTIONS_URL = "https://www.googleapis.com/upload/youtube/v3/captions"
VIDEO_URL = f"{youtube.DATA_API}/videos"
CHUNK = 8 * 1024 * 1024
CATEGORIES = {"film": "1", "animation": "1", "music": "10", "pets": "15", "sports": "17", "travel": "19", "gaming": "20",
              "people": "22", "blogs": "22", "comedy": "23", "entertainment": "24", "news": "25", "howto": "26",
              "education": "27", "science": "28", "technology": "28"}


TAGS_MAX = 500      # YouTube's limit for all tags together


def tags_size(tags: list) -> int:
    """How YouTube counts that limit: a tag with a space counts as if in quotes, and the commas between tags count."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


def fit_tags(tags: Optional[list]) -> list:
    """Tags YouTube will accept, in the same order: no < > " or commas, no repeats, within the limit."""
    out, seen = [], set()
    for tag in tags or []:
        t = " ".join(re.sub(r'[<>",]', " ", str(tag)).split())
        if t and t.casefold() not in seen and tags_size(out + [t]) <= TAGS_MAX:
            out.append(t)
            seen.add(t.casefold())
    return out


def _plain(text: str) -> str:
    """YouTube refuses < and > in a title or description."""
    return text.replace("<", "‹").replace(">", "›")


def _packaging_snippet(channel: str, video_id: str) -> tuple:
    if not prefs.value("YOUTUBE_PACKAGING_EDITS"):
        raise RuntimeError("Remote YouTube packaging edits are disabled in Settings")
    if not channel or not video_id:
        raise ValueError("An explicit channel and video ID are required")
    headers = {"Authorization": f"Bearer {youtube._access(channel)}"}
    response = requests.get(VIDEO_URL, params={"part": "snippet", "id": video_id}, headers=headers, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"YouTube video lookup failed ({response.status_code}): {_err(response)}")
    for item in response.json().get("items", []):
        if item.get("id") == video_id and item.get("snippet", {}).get("channelId") == channel:
            return headers, item["snippet"]
    raise ValueError("The video does not belong to the requested YouTube channel")


def update_video_metadata(channel: str, video_id: str, *, title: Optional[str] = None,
                          description: Optional[str] = None, tags: Optional[list] = None) -> dict:
    if title is description is tags is None:
        raise ValueError("Specify at least one packaging field")
    if title is not None and not title.strip():
        raise ValueError("The title cannot be empty")
    headers, existing = _packaging_snippet(channel, video_id)
    snippet = {k: existing[k] for k in ("title", "description", "tags", "categoryId", "defaultLanguage",
                                       "defaultAudioLanguage") if k in existing}
    if title is not None:
        snippet["title"] = _plain(title.strip()[:100])
    if description is not None:
        snippet["description"] = _plain(description[:5000])
    if tags is not None:
        snippet["tags"] = fit_tags(tags)
    response = requests.put(VIDEO_URL, params={"part": "snippet"}, json={"id": video_id, "snippet": snippet},
                            headers=headers, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"YouTube metadata update failed ({response.status_code}): {_err(response)}")
    return response.json()


def set_video_thumbnail(channel: str, video_id: str, thumbnail_path: Path) -> dict:
    path = Path(thumbnail_path)
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}.get(path.suffix.lower())
    if not mime or not path.is_file() or not 0 < path.stat().st_size <= 2_000_000:
        raise ValueError("Choose a JPG or PNG thumbnail up to 2 MB")
    headers, _ = _packaging_snippet(channel, video_id)
    response = requests.post(THUMB_URL, params={"videoId": video_id}, data=path.read_bytes(),
                             headers={**headers, "Content-Type": mime}, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"YouTube thumbnail update failed ({response.status_code}): {_err(response)}")
    return response.json()


def destination(d: dict) -> Optional[dict]:
    """Which connected YouTube channel this project uploads to (None = ask the creator)."""
    accs = [a for a in youtube.accounts()]
    prof = channels.get((d.get("settings") or {}).get("channel_id"))
    want = (prof or {}).get("youtube_channel_id")
    if want:
        return next((a for a in accs if a["id"] == want), None)
    return accs[0] if len(accs) == 1 else None


def _category(meta: dict, genre: str) -> str:
    c = str(meta.get("category") or "").lower()
    for k, v in CATEGORIES.items():
        if k in c:
            return v
    return "27" if genres.main(genre) in ("educational", "history", "science") else "24"


def _resume_offset(session: str, total: int, token: str) -> tuple:
    """Read the resumable offset or the result of an already completed upload."""
    r = requests.put(session, headers={"Authorization": f"Bearer {token}", "Content-Range": f"bytes */{total}"}, timeout=60)
    if r.status_code in (200, 201):
        return total, r.json()
    if r.status_code == 308:
        rng = r.headers.get("Range")
        return (int(rng.split("-")[1]) + 1 if rng else 0), None
        return None, None


def upload_captions(video_id: str, path: Path, spoken: str, channel_id: str) -> str:
    """Insert an SRT using the YouTube upload API. Return its resulting status for the upload record."""
    if not path.is_file() or not (contents := path.read_bytes()).strip():
        return "skipped (no subtitles)"
    snippet = {"snippet": {"videoId": video_id, "language": spoken, "name": "Studio subtitles", "isDraft": False}}
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(snippet)}\r\n"
            f"--{boundary}\r\nContent-Type: application/x-subrip\r\n\r\n").encode() + contents + f"\r\n--{boundary}--\r\n".encode()
    r = requests.post(CAPTIONS_URL, params={"uploadType": "multipart", "part": "snippet"}, data=body, timeout=120,
                      headers={"Authorization": f"Bearer {youtube._access(channel_id)}",
                               "Content-Type": f"multipart/related; boundary={boundary}"})
    return "set" if r.status_code in (200, 201) else f"failed ({r.status_code}): {_err(r)}"


def run_upload(slug: str, privacy: str, publish_at: Optional[str] = None, made_for_kids: Optional[bool] = None,
               short: Optional[int] = None, *, expected_channel: str, expected_video: str, autonomous: bool = False) -> dict:
    from app.pipeline.jobs import _progress

    return upload(slug, privacy, publish_at, made_for_kids, short,
                  progress=lambda done, total, msg: _progress(slug, done, max(1, total), msg),
                  expected_channel=expected_channel, expected_video=expected_video, autonomous=autonomous)


def upload(slug: str, privacy: str = "private", publish_at: Optional[str] = None, made_for_kids: Optional[bool] = None,
           short: Optional[int] = None, progress=None, *, expected_channel: Optional[str] = None,
           expected_video: Optional[str] = None, autonomous: bool = False) -> dict:
    """Upload the final video (or Short number `short`). Returns {video_id, url, …}; saved in project['uploads']."""
    say = progress or (lambda done, total, msg: None)
    d = storage.load(slug)
    if expected_channel and d.get("stage") != "done":
        raise RuntimeError("The approved video is no longer ready to upload")
    if autonomous:
        from app.api.autopilot import evaluate_release_gate
        from app.studio.autonomy import require_enabled
        require_enabled()
        if privacy not in ("private", "unlisted") or publish_at or short or not d.get("autonomy_job"):
            raise RuntimeError("Unattended uploads can only send private or unlisted full-video drafts")
        if why := evaluate_release_gate(d):
            raise RuntimeError(why)
    f = d.get("final") or {}
    meta = f.get("youtube") or {}
    if not f.get("video") or not meta:
        raise RuntimeError("Approve the final video first - the upload uses its title, description and thumbnail")
    dest = destination(d)
    if not dest:
        raise RuntimeError("Choose the YouTube channel for this video's channel profile (Channels page), "
                           "or connect exactly one YouTube channel on the Grow page")
    if not dest["can_upload"]:
        raise RuntimeError(f"Reconnect '{dest['title']}' on the Grow page to allow uploading")
    if expected_channel and dest["id"] != expected_channel:
        raise RuntimeError("The YouTube destination changed after this upload was queued")
    if autonomous and (channels.get(d["settings"].get("channel_id")) or {}).get("youtube_channel_id") != dest["id"]:
        raise RuntimeError("The YouTube destination must be explicitly linked for an unattended upload")
    pdir = storage.project_dir(slug)
    spoken = language.of_settings(d["settings"])      # EN: "hi" or "en" - captions, audio and the Short's link line
    key = f"short-{short}" if short else "video"
    if short:
        shorts = f.get("shorts") or []
        if not 0 < short <= len(shorts):
            raise RuntimeError("The approved Short is no longer ready to upload")
        s = shorts[short - 1]
        rel = s["file"]
        title = s["title_hi"][:95] + (" #shorts" if "#short" not in s["title_hi"].lower() else "")
        watch = "▶ Watch the full video" if spoken == language.ENGLISH else "▶ पूरा वीडियो देखें"
        description = f"{s['title_hi']}\n\n{watch}: {meta.get('title', '')}\n\n#shorts"
    else:
        rel = f["video"]
        title, description = meta.get("title", "")[:100], meta.get("full_description") or meta.get("description", "")
    if expected_video and expected_video != rel:
        raise RuntimeError("The approved render changed after this upload was queued")
    file = pdir / rel.split("?")[0]
    if not file.exists():
        raise RuntimeError(f"{file.name} is missing")
    kids = genres.has(d["settings"].get("genre", ""), "kids") if made_for_kids is None else made_for_kids
    status = {"privacyStatus": "private" if publish_at else privacy, "selfDeclaredMadeForKids": bool(kids),
              "containsSyntheticMedia": True, "embeddable": True}
    when = None
    if publish_at:
        when = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.astimezone()                       # the creator's local time
        status["publishAt"] = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    body = {"snippet": {"title": _plain(title), "description": _plain(description[:5000]), "tags": fit_tags(meta.get("tags")),
                        "categoryId": _category(meta, d["settings"].get("genre", "")),
                        # EN: the video's own language ("hi" for every video made before EN)
                        "defaultLanguage": spoken, "defaultAudioLanguage": spoken}, "status": status}

    total = file.stat().st_size
    rec = (d.get("uploads") or {}).get(key) or {}
    if autonomous and rec.get("video_id"):
        return rec
    session, offset = rec.get("session"), 0
    video = None
    if session and (rec.get("channel") != dest["id"] or rec.get("size") != total or rec.get("file", rel) != rel or
                    (rec.get("status") is not None and rec["status"] != status)):
        raise RuntimeError("The file, destination or publish settings changed since this upload started")
    if not session and when and when <= datetime.now(timezone.utc):
        raise RuntimeError("The scheduled time is in the past")
    token = youtube._access(dest["id"])
    if session:
        offset, video = _resume_offset(session, total, token)
        if offset is None:
            if autonomous:
                raise RuntimeError("YouTube no longer has the draft upload session; verify the channel before retrying")
            if when and when <= datetime.now(timezone.utc):
                raise RuntimeError("The scheduled time is in the past")
            session, offset = None, 0
    if not session:
        if autonomous:
            require_enabled()
        r = requests.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, json=body,
                          headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Length": str(total),
                                   "X-Upload-Content-Type": "video/mp4"}, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"YouTube refused the upload ({r.status_code}): {_err(r)}")
        session = r.headers["Location"]
        storage.update(slug, lambda x: x.setdefault("uploads", {}).__setitem__(
            key, {"session": session, "size": total, "channel": dest["id"], "file": rel, "status": status, "started": time.time()}))
    with file.open("rb") as fh:
        while offset < total:
            cancel.check()                                   # Stop: the upload can be resumed later
            fh.seek(offset)
            chunk = fh.read(CHUNK)
            end = offset + len(chunk) - 1
            say(offset, total, f"Uploading to {dest['title']}: {offset * 100 // total}%")
            for attempt in range(5):
                if autonomous:
                    require_enabled()
                try:
                    r = requests.put(session, data=chunk, timeout=300, headers={
                        "Authorization": f"Bearer {youtube._access(dest['id'])}",
                        "Content-Range": f"bytes {offset}-{end}/{total}"})
                except requests.RequestException:
                    r = None
                if r is not None and r.status_code in (200, 201, 308):
                    break
                if r is not None and r.status_code < 500 and r.status_code != 429:
                    raise RuntimeError(f"Upload failed ({r.status_code}): {_err(r)}")
                time.sleep(5 * (attempt + 1))
            else:
                raise RuntimeError("Upload interrupted - click Upload again to continue where it stopped")
            if r.status_code in (200, 201):
                video = r.json()
                offset = total
            else:
                rng = r.headers.get("Range")
                offset = int(rng.split("-")[1]) + 1 if rng else end + 1
    vid = video["id"]
    got = (video.get("status") or {})
    out = {"video_id": vid, "url": f"https://youtu.be/{vid}", "channel": dest["id"], "channel_title": dest["title"],
           "privacy": got.get("privacyStatus") or status["privacyStatus"], "publish_at": status.get("publishAt"),
           "title": title, "thumbnail": "", "at": time.time(), "size": total}

    def receipt(x):
        x.setdefault("uploads", {})[key] = out
        if not short:
            x["youtube_id"] = vid  # analytics map back to its scenes
    storage.update(slug, receipt)
    if not short:
        _published(slug)
    say(total, total, "Setting the thumbnail…")
    thumb_note = ""
    thumb = pdir / "publish" / "thumbnail-title.jpg"
    if not short and thumb.exists():
        r = requests.post(THUMB_URL, params={"videoId": vid}, data=thumb.read_bytes(), timeout=120,
                          headers={"Authorization": f"Bearer {youtube._access(dest['id'])}", "Content-Type": "image/jpeg"})
        thumb_note = "set" if r.status_code == 200 else (
            "not allowed yet - verify your channel with a phone number (youtube.com/verify) to use custom thumbnails"
            if r.status_code == 403 else f"failed ({r.status_code})")
    out["thumbnail"] = thumb_note
    if not short and f.get("srt") and prefs.value("YOUTUBE_CAPTIONS"):
        say(total, total, "Uploading captions…")
        try:
            out["captions"] = (upload_captions(vid, pdir / f["srt"].split("?")[0], spoken, dest["id"])
                               if dest.get("can_caption") else "skipped (reconnect YouTube to allow captions)")
        except (OSError, RuntimeError, ValueError) as e:
            out["captions"] = f"failed ({type(e).__name__})"
        storage.log(slug, f"YouTube captions: {out['captions']}")
    storage.update(slug, receipt)
    storage.log(slug, f"Uploaded to YouTube ({dest['title']}): {out['url']} · {out['privacy']}"
                      + (f" · scheduled {out['publish_at']}" if out["publish_at"] else "")
                      + (f" · thumbnail {thumb_note}" if thumb_note else ""))
    return out


def _err(r) -> str:
    try:
        e = r.json().get("error", {})
        return (e.get("message") or str(e))[:300]
    except ValueError:
        return r.text[:300]


def _published(slug: str) -> None:
    """The prediction made for this video is now final."""
    from app.intelligence import predictions
    predictions.freeze(slug)
