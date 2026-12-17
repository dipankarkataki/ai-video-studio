"""The Knowledge page: what the library holds, searching it, and adding to it. No AI call."""
from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core import tasks
from app.studio import library_index, reservoir

router = APIRouter()


class Link(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


class Shelf(BaseModel):
    category: str = Field(max_length=80)
    subcategory: str = Field("", max_length=80)


@router.get("/api/reservoir")
def library(q: str = "", category: str = "", sub: str = ""):
    """The library by shelf. `category`/`sub` narrow both the list and a search; no category lets a search pick its own."""
    if category and category != library_index.OTHER and category not in library_index.TAXONOMY:
        raise HTTPException(422, "Not a shelf in this library")
    if any(not m.get("filed_by") for m in reservoir.listing()):
        library_index.organize()
    rows = [m for m in reservoir.listing() if (not category or m.get("category") == category)
            and (not sub or m.get("subcategory") == sub)]
    found = reservoir.find(q[:300], 20, category=category or None) if q.strip() else None
    return {"counts": reservoir.counts(), "shelves": library_index.shelves(), "items": rows[:300], "shown": len(rows),
            "hits": found["hits"] if found else None, "searched": found["searched"] if found else None,
            "widened": found["widened"] if found else False, "inbox": str(reservoir.DIR / "inbox")}


@router.post("/api/reservoir/organize")
def organize(everything: bool = False):
    """File the library again (free, on this computer). Items you moved yourself stay where you put them."""
    tasks.submit("library", "Library: filing every item", lambda say: str(library_index.organize(say, everything)),
                 key="library:organize", link="#knowledge")
    return {"ok": True}


@router.put("/api/reservoir/{item}/shelf")
def put_on_shelf(item: str, body: Shelf):
    try:
        return library_index.move(item, body.category, body.subcategory)
    except KeyError:
        raise HTTPException(404, "Not in the library")
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/api/reservoir/{item}")
def library_item(item: str):
    got = reservoir.get(item)
    if not got:
        raise HTTPException(404, "Not in the library")
    return {**got, "text": reservoir.text(item)[:60_000]}


@router.post("/api/reservoir/link")
def add_link(body: Link):
    url = body.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(422, "Give a web address that starts with https://")
    tasks.submit("library", f"Library: saving {url[:60]}", lambda say: reservoir.capture_all([{"url": url}], say=say),
                 key=f"library:{url}", link="#knowledge")
    return {"ok": True}


@router.post("/api/reservoir/upload")
def add_file(file: UploadFile = File(...)):
    data = file.file.read(reservoir.MAX_FILE + 1)
    try:
        return reservoir.add_file(file.filename or "file", data)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/api/reservoir/import-inbox")
def import_inbox():
    tasks.submit("library", "Library: reading the inbox", reservoir.import_inbox, key="library:inbox", link="#knowledge")
    return {"ok": True}


@router.post("/api/reservoir/collect-past")
def collect_past():
    tasks.submit("library", "Library: saving what past research found", reservoir.collect_past, key="library:past",
                 link="#knowledge")
    return {"ok": True}
