"""Bounded ingestion of public, untrusted audience and market data."""
import ipaddress
import json
import os
import re
import socket
import time
import uuid
import xml.etree.ElementTree as ET  # noqa: S405 - bounded UTF-8 input with no declarations
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3

from app.core import logs
from app.db.autonomy import AutonomyStore
from app.studio import channels, genres, growth, prefs, reservoir, trends, youtube

log = logs.get("ingestion")
MAX_FEEDS = 5
MAX_BYTES = 512 * 1024


def timestamp(value) -> float:
    if not value:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.endswith("Z"):
        value = value[:-1] + "+00:00"
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            dt = parse(value)
            if dt.tzinfo is not None:
                return dt.timestamp()
        except (TypeError, ValueError, OverflowError):
            continue
    return 0.0


def freshness_score(published_at: float, now: float) -> float:
    return round(2 ** (-max(0, now - published_at) / (7 * 86400)), 4) if published_at > 0 else 0.0


def _fetch(url: str) -> bytes:
    # Connect to a checked address, retaining hostname verification and SNI. No proxies or redirects.
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in (None, 443):
        raise ValueError("Configure a public HTTPS feed")
    host = u.hostname.encode("idna").decode("ascii")
    addresses = [x[4][0] for x in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise ValueError("Feed host must resolve only to public addresses")
    path = (u.path or "/") + ("?" + u.query if u.query else "")
    with urllib3.HTTPSConnectionPool(addresses[0], port=443, server_hostname=host, assert_hostname=host,
                                     cert_reqs="CERT_REQUIRED", ca_certs=certifi.where()) as pool:
        result = pool.request("GET", path, headers={"Host": host, "Accept-Encoding": "identity"},
                              retries=False, redirect=False, preload_content=False,
                              timeout=urllib3.Timeout(connect=5, read=5, total=10))
        try:
            if result.status != 200 or result.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Feed must return a successful uncompressed response without redirects")
            data = result.read(MAX_BYTES + 1, decode_content=False)
            if len(data) > MAX_BYTES:
                raise ValueError("Feed exceeds the size limit")
            return data
        finally:
            result.close()


def _feed_items(url: str, raw: bytes) -> list:
    xml = raw.decode("utf-8-sig")
    if len(raw) > MAX_BYTES or re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", xml, re.IGNORECASE):
        raise ValueError("Feed exceeds the size limit or contains XML declarations")
    root = ET.fromstring(xml)  # noqa: S314 - declaration/entity syntax forbidden above
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    out = []
    for node in (root.findall("./channel/item") or root.findall("entry"))[:25]:
        link = next((n.get("href") or (n.text or "") for n in node.findall("link")
                     if n.get("rel", "alternate") == "alternate"), "")
        link = urljoin(url, link) if link else ""
        u = urlsplit(link)
        if u.scheme not in ("http", "https") or not u.hostname or u.username:
            link = ""
        title = (node.findtext("title") or "").strip()[:200]
        content = node.findtext("description") or node.findtext("summary") or node.findtext("content") or ""
        external = node.findtext("guid") or node.findtext("id") or link or title
        if not external or not title:
            continue
        _, content, restricted = reservoir._page(content)
        out.append({"external_id": external[:500], "url": link, "title": title, "content": "" if restricted else content[:2000],
                    "published_at": timestamp(node.findtext("pubDate") or node.findtext("published")
                                              or node.findtext("updated"))})
    return out


class IngestionService:
    def __init__(self, store=None, feeds=(), *, index=False):
        self.store = store or AutonomyStore()
        self.feeds = tuple(dict.fromkeys(feeds))[:MAX_FEEDS]
        self.index = index

    def keep(self, source: str, *, external_id: str, title: str, content: str, url: str = "",
             published_at: float = 0.0, metadata: dict = None, now: float = None) -> bool:
        now = time.time() if now is None else now
        key = uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{external_id}").hex
        record = self.store.create("ingestion_items", record_id=key, source=source, external_id=external_id,
                                   url=url, title=title, content=content, metadata_json={
                                       **(metadata or {}), "published_at": published_at},
                                   freshness_score=freshness_score(published_at, now), ingested_at=now)
        if record and self.index and source.startswith("feed:") and record["freshness_score"] >= 0.75 and len(content) >= 200:
            reservoir.add_note(title, content, source=url)
        return bool(record)

    def comments(self, channel: str, videos: list) -> int:
        signals = growth.extract_comment_signals(videos)
        kinds = {(s["video_id"], s["id"]): s["kinds"] for s in signals}
        count = sum(self.keep("youtube_comment", external_id=f"{channel}:{c['id']}", title=v["title"][:200],
                              content=c["text"], url=f"https://www.youtube.com/watch?v={v['id']}",
                              published_at=timestamp(c.get("published_at")),
                              metadata={"channel": channel, "video_id": v["id"], "likes": c.get("likes", 0),
                                        "signals": kinds.get((v["id"], c["id"]), [])})
                    for v in videos for c in v.get("comment_sample") or [])
        if count:
            growth.learn_comment_signals(growth.studio_channel(), signals)
        return count

    def channel(self) -> int:
        data = youtube.data()
        channel = (data.get("channel") or {}).get("id")
        if not channel:
            return 0
        now = time.time()
        profile = channels.get(growth.studio_channel()) or {}
        day_bucket = 86400 * max(1, int(prefs.value("DEMAND_EVERY_DAYS")))
        external = f"{channel}:{profile.get('id') or 'default'}:{int(now // day_bucket)}"
        key = uuid.uuid5(uuid.NAMESPACE_URL, f"youtube_niche:{external}").hex
        count = 0
        if not self.store.get("ingestion_items", key):
            try:
                sample = trends.niche_sample(profile.get("genre") or genres.DEFAULT_GENRE)
            except (RuntimeError, OSError) as e:
                log.info("Niche sample skipped: %s", type(e).__name__)
            else:
                count += self.keep("youtube_niche", external_id=external, title=sample["query"],
                                   content=json.dumps(sample, ensure_ascii=False)[:5000], published_at=now)
        market = youtube._market() if youtube.competitors() else []
        return count + sum(self.keep("youtube_competitor", external_id=f"{channel}:{v['id']}", title=v["title"],
                             content=f"{v['views']} views, {v['outlier']} times the channel median.",
                             url=f"https://www.youtube.com/watch?v={v['id']}",
                             published_at=timestamp(v["published_at"]) if v.get("published_at") else
                             timestamp(v["published"][:10] + "T00:00:00+00:00"), metadata=v) for v in market)

    def public_sources(self) -> int:
        demand = trends.demand()
        at = float(demand.get("at") or 0)
        count = sum(self.keep("youtube_demand", external_id=f"{group}:{key}:{at}", title=row["query"],
                              content=json.dumps(row, ensure_ascii=False)[:5000], published_at=at)
                    for group in ("genres", "formats") for key, row in (demand.get(group) or {}).items())
        for url in self.feeds:
            try:
                items = _feed_items(url, _fetch(url))
            except (OSError, ValueError, UnicodeError, ET.ParseError, urllib3.exceptions.HTTPError) as e:
                log.info("Feed skipped: %s", type(e).__name__)
                continue
            source = "feed:" + uuid.uuid5(uuid.NAMESPACE_URL, url).hex
            count += sum(self.keep(source, **item) for item in items)
        return count

    @classmethod
    def configured(cls):
        return cls(feeds=os.getenv("AUTONOMY_FEEDS", "").split(),
                   index=prefs.value("AUTONOMY_INDEX_FEEDS"))
