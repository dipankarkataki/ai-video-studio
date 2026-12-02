"""🩺 Studio Doctor: the audit report, one-click setting fixes, and snoozing a finding."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import metrics

from app.studio import doctor

router = APIRouter()


@router.get("/api/doctor")
def get_report():
    return doctor.report()


@router.post("/api/doctor/run")
def run_now():
    """Rescan now (free) - and let the Doctor apply its safe fixes, as on its 20-minute rounds."""
    doctor.scan()
    return doctor.report()


@router.post("/api/doctor/{fid}/apply")
def apply_fix(fid: str):
    try:
        doctor.apply(fid)
    except KeyError:
        raise HTTPException(404, "That finding is gone - check again.")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return doctor.report()


@router.post("/api/doctor/{fid}/recheck")
def recheck(fid: str):
    """'I fixed it - check again': the Doctor looks at this problem again (free). Fixed → it is hidden and logged."""
    try:
        res = doctor.recheck(fid)
    except KeyError:
        raise HTTPException(404, "That finding is gone - check again.")
    f = res["finding"]
    msg = ("✓ Fixed - the Doctor checked again and found nothing. It comes back by itself if the problem returns." if res["fixed"] else
           f"Still found: {(f['evidence'] or [f['detail']])[0]}")
    return {"fixed": res["fixed"], "message": msg, "report": doctor.report(max_age_h=1e9)}


@router.post("/api/doctor/undo")
def undo_fix(key: str):
    try:
        doctor.undo(key)
    except KeyError:
        raise HTTPException(404, "Nothing to undo there")
    return doctor.report()


@router.post("/api/doctor/{fid}/resolve")
def resolve(fid: str):
    """An error whose cause was fixed: close it; it reopens by itself if it happens again."""
    try:
        doctor.resolve(fid)
    except KeyError:
        raise HTTPException(404, "Only errors can be marked fixed")
    return doctor.report(max_age_h=1e9)


@router.post("/api/doctor/{fid}/snooze")
def snooze(fid: str, days: int = doctor.SNOOZE_DAYS):
    doctor.snooze(fid, max(0, min(days, 365)))
    return doctor.report(max_age_h=1e9)


class PageError(BaseModel):
    kind: str = Field("js", max_length=20)
    message: str = Field(..., max_length=400)
    where: str = Field("", max_length=300)
    page: str = Field("", max_length=80)


@router.post("/api/telemetry/error")
def page_error(body: PageError):
    """An error the page hit (kept on this computer, bounded) - evidence for the Doctor's UX audit."""
    metrics.record_error(body.message, body.where, body.page, body.kind if body.kind in ("js", "promise") else "js")
    return {"ok": True}
