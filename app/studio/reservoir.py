"""The knowledge library: what research has read is kept, and searched before the internet. No AI call here.

workspace/reservoir/
  items/<id>.json   where it came from, when, what kind, and whether its words were saved
  text/<id>.txt     the words
  files/<id>.pdf    the original, where one was offered
  inbox/            put your own files here, then press "Import from inbox"

A page is read only the way a polite visitor reads it: robots.txt is obeyed, and a page that asks for a login or
payment, refuses, or says not to keep a copy is kept as a link only. Nothing is done to get around that.
"""
import hashlib
import io
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Optional, Tuple

from app.core import config, logs

DIR = config.ROOT / "workspace" / "reservoir"
AGENT = "BHIMStudio-Library/1.0"
MAX_BYTES = 25 * 1024 * 1024          # one web page or PDF
MAX_FILE = 200 * 1024 * 1024          # one file of your own
MAX_TEXT = 1_500_000                  # characters kept and searched per item (a long book)
PASSAGE_WORDS = 180
MIN_WORDS = 40                        # less than this from a page is a menu or a wall, not its content
EVIDENCE = ("page", "pdf", "your file")   # an AI-written research note helps you find things; it proves nothing
COVERED = 0.8                         # share of the topic's words the saved evidence must contain to skip the web
_HINDI_STOP = set("का के की को है हैं था थे थी में से पर और या क्या कौन कैसे क्यों एक यह वह ये वे हम इस उस तो भी ही".split())

log = logs.get("reservoir")


# ------------------------------------------------------------------ the store

def _id(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def get(item: str) -> Optional[dict]:
    if not re.fullmatch(r"[0-9a-f]{16}", item or ""):
        return None
    try:
        return json.loads((DIR / "items" / f"{item}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def text(item: str) -> str:
    try:
        return (DIR / "text" / f"{item}.txt").read_text(encoding="utf-8") if get(item) else ""
    except OSError:
        return ""


def listing() -> List[dict]:
    """Every record, newest first."""
    got = [get(p.stem) for p in (DIR / "items").glob("*.json")]
    return sorted((x for x in got if x), key=lambda x: -x["added_at"])


def write_meta(meta: dict) -> None:
    (DIR / "items").mkdir(parents=True, exist_ok=True)
    (DIR / "items" / f"{meta['id']}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


def _save(item: str, meta: dict, words: str = "", blob: Optional[Tuple[str, bytes]] = None) -> dict:
    for sub in ("items", "text", "files"):
        (DIR / sub).mkdir(parents=True, exist_ok=True)
    words = words.strip()[:MAX_TEXT]
    if words:
        (DIR / "text" / f"{item}.txt").write_text(words, encoding="utf-8")
    if blob:
        original = DIR / "files" / f"{item}{blob[0]}"
        if not original.exists():                 # an original once kept is never written over
            original.write_bytes(blob[1])
        meta["file"] = f"files/{item}{blob[0]}"
    meta = {**meta, "id": item, "added_at": time.time(), "words": len(words.split())}
    from app.studio import library_index
    try:
        meta = library_index.file_item(meta, words)         # its shelf, topics and summary: counted, never an AI call
    except Exception as e:  # noqa: BLE001 - an item is kept even if it can't be filed; it is filed at the next search
        log.warning("could not file an item (%s)", type(e).__name__)
    write_meta(meta)
    return meta


def add_note(title: str, words: str, source: str = "", project: str = "") -> dict:
    """An AI-written research brief or dossier: findable, but never used as proof."""
    item = _id("note:" + words)
    return get(item) or _save(item, {"title": title[:200], "kind": "research note", "url": "", "source": source,
                                     "project": project, "status": "saved", "reason": ""}, words)


# ------------------------------------------------------------------ your own files

def _pdf_words(data: bytes) -> str:
    try:
        from pypdf import PdfReader
        return "\n\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    except Exception as e:  # noqa: BLE001 - a damaged or locked PDF is kept without words
        log.warning("could not read a PDF (%s)", type(e).__name__)
        return ""


def add_file(name: str, data: bytes) -> dict:
    """A book or document you added. Raises ValueError for a type that can't be read."""
    kind = Path(name).suffix.lower()
    if kind not in (".pdf", ".docx", ".txt", ".md", ".html", ".htm"):
        raise ValueError("Add a PDF, Word, text, Markdown or web page file")
    if len(data) > MAX_FILE:
        raise ValueError("The file is larger than 200 MB")
    item = _id("file:" + hashlib.sha256(data).hexdigest())
    if get(item):
        return get(item)
    if kind == ".pdf":
        words = _pdf_words(data)
    elif kind == ".docx":
        import docx
        words = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    else:
        raw = data.decode("utf-8-sig", errors="replace")
        words = _page(raw)[1] if kind in (".html", ".htm") else raw
    readable = len(words.split()) >= 5
    return _save(item, {"title": Path(name).name[:200], "kind": "your file", "url": "", "source": "added by you",
                        "project": "", "status": "saved" if readable else "no words",
                        "reason": "" if readable else "Its words could not be read (a scanned book?)"},
                 words if readable else "", (kind, data))


def import_inbox(say=lambda m: None) -> str:
    """Add every file put in workspace/reservoir/inbox. The files stay there."""
    box = DIR / "inbox"
    box.mkdir(parents=True, exist_ok=True)
    before, bad = len(listing()), 0
    for f in sorted(box.rglob("*")):
        if f.is_file() and not f.is_symlink() and not f.name.startswith("."):
            say(f"Reading {f.name}…")
            try:
                add_file(f.name, f.read_bytes())
            except (ValueError, OSError) as e:
                bad += 1
                log.warning("inbox file not added: %s", e)
    return f"{len(listing()) - before} new file(s) added" + (f", {bad} could not be read" if bad else "")


# ------------------------------------------------------------------ web pages

def _public(url: str) -> bool:
    """Only ordinary web addresses: never this computer or your home network."""
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username:
        return False
    try:
        found = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except (OSError, ValueError):
        return False
    return bool(found) and all(ipaddress.ip_address(x[4][0].split("%")[0]).is_global for x in found)


class _Checked(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _public(newurl):
            raise urllib.error.URLError("redirected to a private address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str) -> Tuple[str, str, str, bytes]:
    """(final address, content type, charset, bytes)."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})  # noqa: S310 - checked by _public
    with urllib.request.build_opener(_Checked).open(req, timeout=20) as r:  # noqa: S310
        return r.geturl(), r.headers.get_content_type(), r.headers.get_content_charset() or "utf-8", r.read(MAX_BYTES + 1)


def _robots_allow(url: str) -> bool:
    u = urllib.parse.urlparse(url)
    try:
        _, _, charset, data = _open(f"{u.scheme}://{u.netloc}/robots.txt")
    except urllib.error.HTTPError as e:
        return 400 <= e.code < 500 and e.code not in (401, 403)        # no rules file = no rules
    except Exception:  # noqa: BLE001 - if the rules can't be read, the page is left alone
        return False
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(data.decode(charset, errors="replace").splitlines())
    return rules.can_fetch(AGENT, url)


class _Words(HTMLParser):
    SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg", "button"}
    BREAK = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.title, self.skip, self.in_title, self.no_copy = [], "", 0, False, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and (a.get("name") or "").lower() == "robots" and "noarchive" in (a.get("content") or "").lower():
            self.no_copy = True
        self.skip += tag in self.SKIP
        self.in_title = self.in_title or tag == "title"
        if tag in self.BREAK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)


def _page(html: str) -> Tuple[str, str, bool]:
    """(title, readable words, the page asks not to be copied)."""
    p = _Words()
    p.feed(html)
    words = re.sub(r"[ \t\r\f]+", " ", "".join(p.out))
    paid = bool(re.search(r'"isAccessibleForFree"\s*:\s*"?false', html, re.I))
    return " ".join(p.title.split()), re.sub(r"\n\s*\n+", "\n\n", words).strip(), p.no_copy or paid


def capture(url: str, title: str = "", project: str = "") -> dict:
    """Save one web page or PDF. What can't or mustn't be saved is kept as a link, with the reason."""
    url = url.strip()
    item = _id("url:" + url.split("#")[0].rstrip("/").lower())
    had = get(item)
    if had and had["status"] == "saved":
        return had
    meta = {"title": (title or url)[:200], "kind": "page", "url": url, "source": urllib.parse.urlparse(url).netloc,
            "project": project, "status": "link only", "reason": ""}

    def link(why: str) -> dict:
        return _save(item, {**meta, "reason": why})

    if not _public(url):
        return link("Not a public web address")
    try:
        if not _robots_allow(url):
            return link("The site asks automated visitors not to read this page")
        final, ctype, charset, data = _open(url)
        if urllib.parse.urlparse(final).netloc != urllib.parse.urlparse(url).netloc and not _robots_allow(final):
            return link("The site asks automated visitors not to read this page")
    except urllib.error.HTTPError as e:
        return link("Needs a login or payment" if e.code in (401, 402, 403, 451) else f"The site answered {e.code}")
    except Exception as e:  # noqa: BLE001 - an unreachable page is only a link
        return link(f"Could not be opened ({type(e).__name__})")
    if len(data) > MAX_BYTES:
        return link("Larger than 25 MB")
    if ctype == "application/pdf" or data[:5] == b"%PDF-":
        words = _pdf_words(data)
        meta["kind"] = "pdf"
        saved = len(words.split()) >= MIN_WORDS
        return _save(item, {**meta, "status": "saved" if saved else "no words",
                            "reason": "" if saved else "Its words could not be read (a scanned book?)"},
                     words if saved else "", (".pdf", data))
    if ctype not in ("text/html", "application/xhtml+xml", "text/plain"):
        return link(f"Not a page or document ({ctype})")
    raw = data.decode(charset, errors="replace")
    found, words, no_copy = ("", raw, False) if ctype == "text/plain" else _page(raw)
    if no_copy:
        return link("The page asks not to be copied, or is for paying readers")
    if len(words.split()) < MIN_WORDS:
        return link("No readable text (the page may build itself in the browser)")
    return _save(item, {**meta, "title": (title or found or url)[:200], "status": "saved"}, words)


def capture_all(sources: List[dict], project: str = "", say=lambda m: None) -> str:
    saved = 0
    for i, s in enumerate(sources, 1):
        say(f"Saving source {i} of {len(sources)}…")
        saved += capture(s.get("url", ""), s.get("title", ""), project)["status"] == "saved"
    return f"{saved} of {len(sources)} source(s) saved; the others are kept as links"


def _brief_words(brief: dict) -> str:
    facts = "\n".join(f"- {f.get('claim', '')} ({f.get('status', '')})" for f in brief.get("facts", []))
    return f"{brief.get('summary_md', '')}\n\n{facts}".strip()


def keep_brief(topic: str, brief: dict, project: str = "") -> None:
    """After a research call: keep its notes now, and save the pages it cited in the background."""
    from app.core import tasks
    words = _brief_words(brief)
    if words:
        add_note(topic, words, "research brief", project)
    web = [s for s in brief.get("sources", []) if str(s.get("url", "")).startswith("http")]
    if web:
        tasks.submit("library", f"Library: saving the sources of '{topic[:50]}'",
                     lambda say: capture_all(web, project, say), key=f"library:{_id(topic + str(len(web)))}",
                     link="#knowledge")


def collect_past(say=lambda m: None) -> str:
    """What earlier research found: its notes are added and its cited pages are saved."""
    from app.bhim import store
    from app.studio import storage
    sources, seen = [], set()

    def take(brief: dict, topic: str, project: str) -> None:
        words = _brief_words(brief)
        if words:
            add_note(topic, words, "research brief", project)
        for s in brief.get("sources", []):
            url = str(s.get("url", ""))
            if url.startswith("http") and url not in seen:
                seen.add(url)
                sources.append({"url": url, "title": s.get("title", "")})

    for row in storage.list_projects():
        try:
            d = storage.load(row["slug"])
        except (OSError, ValueError):
            continue
        take(d.get("research") or {}, d.get("topic") or d["slug"], d["slug"])
    for f in sorted(Path(store.SESSIONS).glob("*/files/*")):
        if f.suffix == ".json" and f.name.startswith("research"):
            try:
                take(json.loads(f.read_text(encoding="utf-8")), f.stem, "")
            except (OSError, ValueError, AttributeError):
                continue
        elif f.suffix == ".md" and re.search(r"research|dossier", f.name, re.I):
            add_note(f.stem, f.read_text(encoding="utf-8", errors="replace"), "chat research file")
    return capture_all(sources, say=say)


# ------------------------------------------------------------------ search

def _passages(words: str) -> List[str]:
    out, cur, n = [], [], 0
    for para in words.split("\n"):
        bits = para.split()
        while bits:
            take, bits = bits[:PASSAGE_WORDS - n], bits[PASSAGE_WORDS - n:]
            cur.append(" ".join(take))
            n += len(take)
            if n >= PASSAGE_WORDS:
                out.append("\n".join(cur))
                cur, n = [], 0
    return out + (["\n".join(cur)] if cur else [])


def _query(question: str) -> List[str]:
    from app.intelligence import retrieval
    return [t for t in retrieval.terms(question) if t not in _HINDI_STOP]


def search(question: str, k: int = 8, evidence_only: bool = False, per_item: int = 2,
           category: Optional[str] = None) -> List[dict]:
    """The best passages, at most `per_item` from one item. Looks on the shelves that fit the question first (or on
    `category` alone); widens to the whole library only when that finds too little."""
    return find(question, k, evidence_only, per_item, category)["hits"]


def find(question: str, k: int = 8, evidence_only: bool = False, per_item: int = 2,
         category: Optional[str] = None) -> dict:
    """{hits, searched, widened}: search() with the shelves it looked on."""
    from app.studio import library_index
    rows = listing()
    if any(not m.get("filed_by") for m in rows):
        library_index.organize()                    # new items are filed once, free, before they are searched
        rows = listing()
    return library_index.find(question, rows, k, evidence_only, EVIDENCE, per_item, category, _passages, text)


def for_research(topic: str) -> dict:
    """{covered, block, sources}: what the library can give a research call. `covered` = no web search is needed."""
    try:
        hits = search(topic, 10, evidence_only=True, per_item=3)
    except Exception as e:  # noqa: BLE001 - a library problem never stops research
        log.warning("library search failed (%s)", type(e).__name__)
        hits = []
    from app.intelligence import retrieval
    want = set(_query(topic))
    have = set(retrieval.terms(" ".join(f"{h['title']} {h['passage']}" for h in hits)))
    covered = len(want) >= 3 and len({h["id"] for h in hits}) >= 2 and len(want & have) / len(want) >= COVERED
    sources = {h["id"]: {"title": h["title"], "domain": "your library", "url": h["url"] or f"library:{h['id']}"}
               for h in hits}
    block = "\n\n".join(f"[{h['title']} - {sources[h['id']]['url']}]\n{h['passage']}" for h in hits)
    return {"covered": covered, "block": block, "sources": list(sources.values())}


def counts() -> dict:
    rows = listing()
    return {"total": len(rows), "saved": sum(x["status"] == "saved" for x in rows),
            "links": sum(x["status"] != "saved" for x in rows), "words": sum(x["words"] for x in rows)}
