"""The Video Assistant chat inside a project."""
import time
from typing import List

from fastapi import HTTPException
from pydantic import BaseModel

from app.studio import assistant, revive, storage
from app.core.errors import QuotaExhausted
from fastapi import APIRouter
from app.core import costs
from app.api.approvals import approve_final, approve_images, approve_research, approve_script, approve_test_image, approve_voice, back_to_images, back_to_script, preview, reject_image, reject_test_image, rerecord_all, rerecord_scene, retry_failed_images, revise_research, revise_script, skip_research, use_stills
from app.api.deps import _load
from app.api.editing import assemble
from app.api.projects import resume
from app.api.schemas import Feedback, Rejection

router = APIRouter()


class AssistantUpload(BaseModel):
    name: str
    mime: str
    data: str  # base64 (a data: URL is fine)


class AssistantMessage(BaseModel):
    message: str = ""
    upload_ids: List[str] = []


@router.post("/api/projects/{slug}/assistant/upload")
def assistant_upload(slug: str, body: AssistantUpload):
    _load(slug)
    try:
        return assistant.save_upload(slug, body.name, body.mime, body.data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{slug}/assistant")
def assistant_chat(slug: str, body: AssistantMessage):
    d = _load(slug)
    if not body.message.strip() and not body.upload_ids:
        raise HTTPException(400, "Type a message or attach a file")
    if (not body.upload_ids and revive.RESUME_WORDS.match(body.message.strip())
            and (d.get("job") or {}).get("state") in ("stopped", "error", "paused")):
        step = resume(slug)["resumed"]          # "continue" resumes at once, free
        reply = f"▶ Resumed ({step})."
        storage.update(slug, lambda x: x.setdefault("assistant", []).extend(
            [{"role": "user", "text": body.message.strip(), "at": time.time()},
             {"role": "assistant", "text": reply, "at": time.time()}]))
        return {"reply": reply, "applied": [], "proposals": []}
    costs.project.set(slug)
    costs.step.set("assistant")
    try:
        return assistant.chat(slug, body.message.strip(), body.upload_ids)
    except QuotaExhausted as e:
        raise HTTPException(429, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _run_proposal(slug: str, p: dict):
    a, args = p["action"], p.get("args", {})
    fb = args.get("feedback") or ""
    runs = {
        "approve_research": lambda: approve_research(slug),
        "revise_research": lambda: revise_research(slug, Feedback(feedback=fb or "Research this topic more thoroughly")),
        "skip_research": lambda: skip_research(slug),
        "revise_script": lambda: revise_script(slug, Feedback(feedback=fb or "Improve the script")),
        "approve_script": lambda: approve_script(slug),
        "back_to_script": lambda: back_to_script(slug),
        "back_to_images": lambda: back_to_images(slug),
        "rerecord_scene": lambda: rerecord_scene(slug, int(args["scene_id"])),
        "rerecord_all": lambda: rerecord_all(slug),
        "approve_voice": lambda: approve_voice(slug),
        "reject_test_image": lambda: reject_test_image(slug, Rejection(feedback=fb)),
        "approve_test_image": lambda: approve_test_image(slug),
        "reject_image": lambda: reject_image(slug, args["shot_id"], Rejection(feedback=fb)),
        "retry_failed_images": lambda: retry_failed_images(slug),
        "approve_images": lambda: approve_images(slug),
        "preview": lambda: preview(slug),
        "use_stills": lambda: use_stills(slug),
        "assemble": lambda: assemble(slug),
        "approve_final": lambda: approve_final(slug),
        "resume": lambda: resume(slug),
    }
    if a not in runs:
        raise HTTPException(400, f"Unknown action {a}")
    return runs[a]()


@router.post("/api/projects/{slug}/assistant/proposals/{pid}/{decision}")
def assistant_decide(slug: str, pid: str, decision: str):
    d = _load(slug)
    p = assistant.find_proposal(d, pid)
    if not p:
        raise HTTPException(404, "Proposal not found")
    if p["status"] != "pending":
        raise HTTPException(409, f"Already {p['status']}")
    if decision == "dismiss":
        assistant.mark_proposal(slug, pid, "dismissed")
        return {"ok": True}
    if decision != "confirm":
        raise HTTPException(400, "decision must be confirm or dismiss")
    result = _run_proposal(slug, p)  # the normal endpoint: all stage checks and gates apply
    assistant.mark_proposal(slug, pid, "done")
    storage.log(slug, f"USER CONFIRMED via Video Assistant: {p['label']}"
                + (f" (feedback: {p['args'].get('feedback', '')[:120]})" if p["args"].get("feedback") else ""))
    return {"ok": True, "result": result}
