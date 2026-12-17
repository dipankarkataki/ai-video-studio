"""The library's word index: which words are in which passage, so a search reads none of the texts.

One SQLite file (workspace/reservoir/index.db, full-text search built into Python). It is only a copy of what the text
files already say: it is brought up to date before a search (new, changed and removed items), and deleting it is safe -
it is built again. No database server, no AI call.

What is indexed is the studio's own words for a passage (the same lower-casing, word endings and accent folding the
question goes through), so Hindi and English match exactly as they did before; ranking is BM25.
"""
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Iterable, List, Tuple

from app.core import logs

log = logs.get("library_search")
_LOCK = threading.Lock()                       # one writer at a time
# M* keeps Hindi vowel signs inside their word (the default would split a word at every matra)
_TOKENS = "unicode61 remove_diacritics 0 categories 'L* M* N* Co'"


def path() -> Path:
    from app.studio import reservoir
    return reservoir.DIR / "index.db"


def _connect() -> sqlite3.Connection:
    path().parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path(), timeout=60)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS items (item TEXT PRIMARY KEY, stamp TEXT NOT NULL, first INTEGER, last INTEGER)")
    db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5("
               f'words, item UNINDEXED, body UNINDEXED, tokenize="{_TOKENS}")')
    return db


def _stamp(m: dict) -> str:
    """Changes whenever the item's words or title do."""
    from app.studio import reservoir
    try:
        s = (reservoir.DIR / "text" / f"{m['id']}.txt").stat()
    except OSError:
        return ""
    return f"{s.st_mtime_ns}:{s.st_size}:{m.get('title', '')}"


def sync(rows: List[dict], passages, text_of, words) -> int:
    """Make the index match the library. `rows` are the records; returns how many items were (re)indexed."""
    want = {m["id"]: (m, _stamp(m)) for m in rows if m.get("words")}
    with _LOCK, closing(_connect()) as db, db:
        have = {item: (stamp, first, last) for item, stamp, first, last in db.execute("SELECT * FROM items")}
        for item, (stamp, first, last) in have.items():
            if item not in want or want[item][1] != stamp:
                db.execute("DELETE FROM passages WHERE rowid BETWEEN ? AND ?", (first, last))
                db.execute("DELETE FROM items WHERE item = ?", (item,))
        done = 0
        top = db.execute("SELECT COALESCE(MAX(last), 0) FROM items").fetchone()[0]
        for item, (m, stamp) in want.items():
            if not stamp or (item in have and have[item][0] == stamp):
                continue
            parts = passages(text_of(item))
            first, last = top + 1, top + len(parts)
            db.executemany("INSERT INTO passages (rowid, words, item, body) VALUES (?, ?, ?, ?)",
                           [(first + n, " ".join(words(f"{m['title']} {m['title']} {p}")), item, p)
                            for n, p in enumerate(parts)])
            db.execute("INSERT INTO items VALUES (?, ?, ?, ?)", (item, stamp, first, last))
            top, done = max(top, last), done + 1
    return done


def search(query: List[str], items: Iterable[str], k: int, per_item: int) -> List[Tuple[float, str, str]]:
    """[(score, item id, passage)] best first, only from `items`, at most `per_item` of each."""
    wanted = list(items)
    if not query or not wanted:
        return []
    match = " OR ".join('"' + t.replace('"', "") + '"' for t in sorted(set(query)))
    out, used = [], {}
    with closing(_connect()) as db:
        db.execute("CREATE TEMP TABLE wanted (item TEXT PRIMARY KEY)")
        db.executemany("INSERT OR IGNORE INTO wanted VALUES (?)", [(i,) for i in wanted])
        rows = db.execute("SELECT rank, item, body FROM passages WHERE passages MATCH ? "
                          "AND item IN (SELECT item FROM wanted) ORDER BY rank", (match,))
        for rank, item, body in rows:
            if used.get(item, 0) < per_item:
                used[item] = used.get(item, 0) + 1
                out.append((-rank, item, body))
                if len(out) >= k:
                    break
    return out
