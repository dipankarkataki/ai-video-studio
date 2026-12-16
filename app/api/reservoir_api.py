"""The Knowledge page: what the library holds, searching it, and adding to it. No AI call."""
from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core import tasks
from app.studio import reservoir

router = APIRouter()


class Link(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


@router.get("/api/reservoir")
def library(q: str = ""):
    return {"counts": reservoir.counts(), "items": reservoir.listing()[:300],
            "hits": reservoir.search(q[:300], 20) if q.strip() else None, "inbox": str(reservoir.DIR / "inbox")}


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
