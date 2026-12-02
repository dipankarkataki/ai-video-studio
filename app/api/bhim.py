"""BHIM Studio: chat sessions, uploads, agents, tools and package approvals."""
import shutil
from pathlib import Path
from typing import List

from fastapi import BackgroundTasks, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.core import config
from fastapi import APIRouter

router = APIRouter()


from app.bhim import agents as bhim_agents  # noqa: E402


from app.bhim import orchestrator as bhim  # noqa: E402


from app.bhim import store as bstore  # noqa: E402


from app.bhim import tools as btools  # noqa: E402


class BhimMessage(BaseModel):
    text: str = Field(min_length=1, max_length=500_000)   # long scripts are also saved as a file in the chat
    files: List[str] = []


def _bs(sid: str) -> dict:
    try:
        return bstore.load(sid)
    except FileNotFoundError:
        raise HTTPException(404, "Chat not found")


@router.get("/api/bhim/sessions")
def bhim_sessions():
    return bstore.list_sessions()


@router.post("/api/bhim/sessions")
def bhim_new_session():
    return bstore.new_session()


@router.get("/api/bhim/sessions/{sid}")
def bhim_session(sid: str):
    return _bs(sid)


@router.delete("/api/bhim/sessions/{sid}")
def bhim_delete_session(sid: str):
    d = _bs(sid)
    if bhim.busy(d):
        raise HTTPException(409, "BHIM is still working on this chat - stop it first")
    shutil.rmtree(bstore.sdir(sid))
    from app.studio import tracking
    tracking.chat_removed(sid)
    return {"ok": True}


@router.post("/api/bhim/sessions/{sid}/messages")
def bhim_message(sid: str, body: BhimMessage, request: Request):
    _bs(sid)
    if not config.GEMINI_API_KEY:
        raise HTTPException(400, "Add GEMINI_API_KEY to .env first")
    remote_turn = bool(request.scope.get("remote_ok"))      # sent from a remote device: no code runs, no packages, no new tools
    bstore.update(sid, lambda x: x.__setitem__("remote_turn", remote_turn))
    return bhim.post_message(sid, body.text.strip(), body.files)


@router.post("/api/bhim/sessions/{sid}/upload")
def bhim_upload(sid: str, file: UploadFile = File(...)):
    _bs(sid)
    dst = bstore.unique_path(sid, file.filename or "upload")
    size = 0
    with dst.open("wb") as f:
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > 500 * 1024 * 1024:
                f.close()
                dst.unlink()
                raise HTTPException(400, "File is larger than 500 MB")
            f.write(chunk)
    return bstore.register_file(sid, dst, "user", "uploaded by you")


@router.post("/api/bhim/sessions/{sid}/cancel")
def bhim_cancel(sid: str):
    _bs(sid)
    bhim.cancel(sid)
    return {"ok": True}


@router.get("/api/bhim/sessions/{sid}/download.zip")
def bhim_zip(sid: str, background: BackgroundTasks):
    import tempfile
    import zipfile
    d = _bs(sid)
    tmp = Path(tempfile.mkstemp(suffix=".zip")[1])
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in d["files"]:
            src = bstore.fdir(sid) / f["path"]
            if btools.sandbox.inside(bstore.fdir(sid), src):
                z.write(src, f["path"])
    background.add_task(tmp.unlink, missing_ok=True)
    return FileResponse(tmp, media_type="application/zip", filename=f"bhim-{d['title'][:40]}.zip")


@router.get("/api/bhim/agents")
def bhim_agent_list():
    return [{"id": k, "name": v["name"], "emoji": v["emoji"], "about": bhim.AGENT_CAPS.get(k, ""),
             "tools": v["tools"] + v.get("extra", [])} for k, v in bhim_agents.AGENTS.items()]


@router.get("/api/bhim/tools")
def bhim_tool_list():
    return btools.tool_list()


@router.get("/api/bhim/packages")
def bhim_packages():
    from app.bhim import packages
    return {"installed": packages.installed(), "vetted": packages.VETTED}


@router.post("/api/bhim/sessions/{sid}/approvals/{aid}/{decision}")
def bhim_approval(sid: str, aid: str, decision: str):
    from app.bhim import packages
    _bs(sid)
    if decision not in ("approve", "decline"):
        raise HTTPException(400, "decision must be approve or decline")
    try:
        return packages.decide(sid, aid, decision == "approve")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.delete("/api/bhim/tools/{name}")
def bhim_remove_tool(name: str):
    t = btools.REGISTRY.get(name)
    if not t or not t.dynamic:
        raise HTTPException(400, "Only tools created by the Tools Manager can be removed")
    btools.REGISTRY.pop(name)
    shutil.rmtree(btools.TOOLS_DIR / name, ignore_errors=True)
    return {"ok": True}
