"""The Earnings page: real YouTube revenue and the progress to monetization. Reads only; no AI call."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.studio import earnings, growth, youtube

router = APIRouter()


class Tick(BaseModel):
    channel: str
    item: str
    done: bool


def _page() -> dict:
    cid = growth.studio_channel()
    return {"profile": cid, "connected": bool(youtube.accounts()), "rules_checked": earnings.RULES_CHECKED,
            "channels": [earnings.channel_report(y) for y in earnings.channel_ids(cid)]}


@router.get("/api/earnings")
def get_earnings():
    return _page()


@router.post("/api/earnings/refresh")
def refresh_earnings():
    """Ask YouTube again (free). One channel that can't be read doesn't hide the others."""
    failed = []
    for yid in earnings.channel_ids(growth.studio_channel()):
        try:
            earnings.fetch(yid)
        except (RuntimeError, OSError) as e:
            failed.append(str(e)[:300])
    return {**_page(), "problems": failed}


@router.post("/api/earnings/checklist")
def tick_item(body: Tick):
    try:
        return earnings.tick(body.channel, body.item, body.done)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
