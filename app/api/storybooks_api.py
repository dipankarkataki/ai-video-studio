"""The Story Library page: your story books, their ingredients, and the stories cooked from them."""
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core import tasks
from app.studio import genres, story_db, story_pipeline, storybooks

router = APIRouter()


class BookChange(BaseModel):
    title: str = Field("", max_length=200)
    rights: str = Field("", max_length=30)


class Pick(BaseModel):
    book: str = Field(max_length=32)
    kind: str = Field(max_length=20)
    index: int = Field(ge=0, le=50)


class Recipe(BaseModel):
    recipe: List[Pick] = Field(min_length=2, max_length=30)
    minutes: float = Field(5, ge=0.5, le=60)
    genre: str = Field("", max_length=40)
    language: str = Field("", max_length=60)
    audience: str = Field("", max_length=200)
    notes: str = Field("", max_length=1500)


def _known(fn, *args):
    try:
        return fn(*args)
    except KeyError:
        raise HTTPException(404, "Not in the Story Library")
    except ValueError as e:
        raise HTTPException(422, str(e))


def _start(item: str, title: str) -> None:
    storybooks.patch(item, pipeline={"stage": "queued", "done": 0, "total": 0, "error": ""})
    tasks.submit("storybook", f"Story Library: processing {title[:50]}", lambda say: story_pipeline.process(item, say),
                 key=f"storybook:read:{item}", link="#storybooks")


@router.get("/api/storybooks")
def shelf():
    books = storybooks.books()
    active = {t["key"].rsplit(":", 1)[-1] for t in tasks.listing("*")
              if t["kind"] == "storybook" and t["state"] in tasks.ACTIVE}
    for b in books:                              # a run the studio was stopped in the middle of waits for your click
        if story_pipeline.running(b) and b["id"] not in active:
            b["pipeline"] = {**b["pipeline"], "stage": "stopped"}
    return {"books": books, "stories": storybooks.stories(), "rights": storybooks.RIGHTS, "kinds": list(storybooks.KINDS),
            "genres": [{"id": k, "label": v["label"]} for k, v in genres.GENRES.items()], "auto_usd": story_pipeline.AUTO_USD,
            "estimates": {b["id"]: story_pipeline.estimate(b) for b in books if not b["ingredients"]}}


@router.get("/api/storybooks/find")
def find(q: str = ""):
    return {"rows": story_db.find(q[:200])}


@router.get("/api/storybooks/books/{item}/stories/{n}")
def book_story(item: str, n: int):
    rec = _known(storybooks.book, item)
    got = next((s for s in rec.get("stories") or [] if s["n"] == n), None)
    if not got:
        raise HTTPException(404, "Not in this book")
    return {**got, "book_title": rec["title"], "text": story_db.body(item, n)}


@router.post("/api/storybooks/upload")
def upload(file: UploadFile = File(...), rights: str = Form(...), title: str = Form("")):
    data = file.file.read(storybooks.MAX_FILE + 1)
    rec = _known(storybooks.add_book, file.filename or "book", data, title, rights)
    price = story_pipeline.estimate(rec)
    if price["auto"] and not rec.get("ingredients"):
        _start(rec["id"], rec["title"])                   # processed by itself; a dearer book waits for your click
    return {**rec, "estimate": price}


@router.put("/api/storybooks/books/{item}")
def change(item: str, body: BookChange):
    return _known(storybooks.update_book, item, body.title or None, body.rights or None)


@router.delete("/api/storybooks/books/{item}")
def remove_book(item: str):
    _known(storybooks.remove, "books", item)
    return {"ok": True}


@router.post("/api/storybooks/books/{item}/read")
def read(item: str):
    """Process a book, or continue where it stopped. Pieces already done are not paid for again."""
    _start(item, _known(storybooks.book, item)["title"])
    return {"ok": True}


@router.post("/api/storybooks/estimate")
def estimate(body: Recipe):
    _known(storybooks.recipe_items, [p.model_dump() for p in body.recipe])
    return storybooks.story_estimate(body.minutes)


@router.post("/api/storybooks/stories")
def cook(body: Recipe):
    picks = [p.model_dump() for p in body.recipe]
    _known(storybooks.recipe_items, picks)                     # refused now, not inside the background task
    tasks.submit("storybook", "Story Library: writing a story",
                 lambda say: storybooks.write_story(picks, body.minutes, body.genre, body.language, body.audience,
                                                    body.notes, say),
                 key="storybook:write", link="#storybooks")
    return {"ok": True}


@router.get("/api/storybooks/stories/{item}")
def one_story(item: str):
    return _known(storybooks.story, item)


@router.delete("/api/storybooks/stories/{item}")
def remove_story(item: str):
    _known(storybooks.remove, "stories", item)
    return {"ok": True}
