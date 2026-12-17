"""The database copy of the Story Library (tables storybooks and book_stories) and the story search.

Like the rest of the studio: the files are the working copy, so a stopped database never stops anything - writes are
skipped and the search reads the files instead. Processing a book again replaces its rows.
"""
import json
from typing import List

from app import db
from app.core import logs

log = logs.get("story_db")


def body(book: str, n: int) -> str:
    from app.studio import storybooks
    try:
        return (storybooks.DIR / "parts" / book / f"{n:04}.txt").read_text(encoding="utf-8")
    except OSError:
        return ""


def save(rec: dict) -> bool:
    """Write one processed book and its stories. True when the database has them."""
    if not db.enabled():
        return False
    try:
        with db.conn() as c:                       # one transaction: the book's rows are replaced together
            c.execute("""INSERT INTO storybooks (id, title, author, rights, pages, words, scanned, added, removed)
                         VALUES (%s, %s, %s, %s, %s, %s, %s, to_timestamp(%s), false)
                         ON CONFLICT (id) DO UPDATE SET title = excluded.title, author = excluded.author,
                           rights = excluded.rights, pages = excluded.pages, words = excluded.words,
                           scanned = excluded.scanned, removed = false""",
                      (rec["id"], rec["title"], rec.get("author", ""), rec["rights"], rec.get("pages", 0),
                       rec.get("words", 0), bool(rec.get("scanned")), rec.get("at", 0)))
            c.execute("DELETE FROM book_stories WHERE book_id = %s", (rec["id"],))
            for s in rec.get("stories") or []:
                c.execute("""INSERT INTO book_stories (book_id, n, title, kind, summary, language, words, first_page,
                                                       last_page, body, ingredients, flags)
                             VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)""",
                          (rec["id"], s["n"], s["title"], s["kind"], s["summary"], s["language"], s["words"],
                           s["first_page"], s["last_page"], body(rec["id"], s["n"]).replace("\x00", ""),
                           json.dumps(s["ingredients"], ensure_ascii=False), json.dumps(s["flags"], ensure_ascii=False)))
        return True
    except Exception as e:  # noqa: BLE001 - the files have everything; it is written again at the next change
        log.warning("the story database could not be written (%s)", type(e).__name__)
        db.reset()
        return False


def mark_removed(book: str) -> None:
    try:
        db.execute("UPDATE storybooks SET removed = true WHERE id = %s", (book,))
    except Exception as e:  # noqa: BLE001
        log.warning("the story database could not be updated (%s)", type(e).__name__)


def find(query: str, limit: int = 20) -> List[dict]:
    """Stories whose title, summary or text has the words: [{book, book_title, n, title, summary, words}]."""
    words = [w for w in query.split() if w][:12]
    if not words:
        return []
    if db.enabled():
        try:
            return db.query("""SELECT s.book_id AS book, b.title AS book_title, s.n, s.title, s.summary, s.words
                               FROM book_stories s JOIN storybooks b ON b.id = s.book_id,
                                    websearch_to_tsquery('simple', %s) q
                               WHERE NOT b.removed AND s.kind = 'story' AND s.tsv @@ q
                               ORDER BY ts_rank_cd(s.tsv, q) DESC LIMIT %s""", (" or ".join(words), limit))
        except Exception as e:  # noqa: BLE001 - the files still answer
            log.warning("story search in the database failed (%s)", type(e).__name__)
            db.reset()
    from app.studio import storybooks
    scored = []
    for rec in storybooks.books():
        for s in rec.get("stories") or []:
            if s["kind"] != "story":
                continue
            text = f"{s['title']} {s['summary']} {body(rec['id'], s['n'])}".lower()
            hits = sum(text.count(w.lower()) for w in words)
            if hits:
                scored.append((hits, {"book": rec["id"], "book_title": rec["title"], "n": s["n"], "title": s["title"],
                                      "summary": s["summary"], "words": s["words"]}))
    return [row for _, row in sorted(scored, key=lambda x: -x[0])[:limit]]
