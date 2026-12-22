"""The page's own CSS and JavaScript, served as two files instead of ~50 (no build step).

index.html keeps listing every file, in order, as the source of truth (and works on its own). The studio serves it with
those tags replaced by one stylesheet and one script, each named by a hash of its content: the browser keeps them as
long as they last (`immutable`) and asks again only when a file changed - so a page load over a slow remote link is
two requests, or none, instead of fifty-three re-checks. Everything is rebuilt from the files whenever one changes.
"""
import gzip
import hashlib
import re
import threading
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple

STATIC = Path(__file__).resolve().parents[2] / "static"
CSS_TAG = re.compile(r'[ \t]*<link rel="stylesheet" href="/static/([\w./-]+\.css)"\s*/?>[ \t]*\n?')
JS_TAG = re.compile(r'[ \t]*<script src="/static/([\w./-]+\.js)"></script>[ \t]*\n?')
IMMUTABLE = "public, max-age=31536000, immutable"


class Bundle(NamedTuple):
    stamp: tuple            # what it was built from: (path, mtime_ns, size) of index.html and every file it lists
    version: str            # hash of both bundles' content
    index: bytes            # index.html pointing at the bundles
    css: bytes
    js: bytes
    css_gz: bytes
    js_gz: bytes


_lock = threading.Lock()
_built: Optional[Bundle] = None


def _listed(html: str) -> Tuple[List[str], List[str]]:
    return CSS_TAG.findall(html), JS_TAG.findall(html)


def _file(rel: str) -> Path:
    f = (STATIC / rel).resolve()
    if STATIC not in f.parents:                   # index.html is ours, but a path never leaves static/
        raise ValueError(f"{rel} is outside static/")
    return f


def _stamp(rel: str) -> tuple:
    st = _file(rel).stat()
    return rel, st.st_mtime_ns, st.st_size


def _join(names: List[str], js: bool) -> bytes:
    parts = []
    for rel in names:
        text = _file(rel).read_text(encoding="utf-8")
        # each file keeps a line saying where it starts; ";" ends a last statement that has none
        parts.append(f"/* ---- /static/{rel} ---- */\n{text}\n{';' if js else ''}\n")
    return "".join(parts).encode("utf-8")


def _in_place_of(tags: "re.Pattern[str]", html: str, one: str) -> str:
    """`html` with the first of these tags replaced by `one` and the others removed (the bundle keeps their order)."""
    found = list(tags.finditer(html))
    if not found:
        return html
    out, at = [], 0
    for k, m in enumerate(found):
        out += [html[at:m.start()], one if k == 0 else ""]
        at = m.end()
    return "".join(out) + html[at:]


def current() -> Bundle:
    """The bundle for the files as they are now (rebuilt only when one of them changed)."""
    global _built
    first = _stamp("index.html")          # taken before reading it: a change while reading shows as a new stamp next time
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    css_names, js_names = _listed(html)
    stamp = (first, *(_stamp(rel) for rel in css_names + js_names))
    with _lock:
        if _built is not None and _built.stamp == stamp:
            return _built
        css, js = _join(css_names, js=False), _join(js_names, js=True)
        version = hashlib.sha256(css + b"\0" + js).hexdigest()[:16]
        page = _in_place_of(CSS_TAG, html, f'  <link rel="stylesheet" href="/static/bundle.css?v={version}" />\n')
        page = _in_place_of(JS_TAG, page, f'  <script src="/static/bundle.js?v={version}"></script>\n')
        _built = Bundle(stamp, version, page.encode("utf-8"), css, js,
                        gzip.compress(css, compresslevel=9, mtime=0), gzip.compress(js, compresslevel=9, mtime=0))
        return _built
