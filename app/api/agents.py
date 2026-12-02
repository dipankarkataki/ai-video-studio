"""Agents: the studio agents (hub), BHIM's standing, promoted and temporary agents (Agent Factory) and the tools
agents built - what exists, what is running, what was created and destroyed, and their lifecycle actions."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.bhim import factory, skillbook, tools
from app.core import tasks
from app.studio import hub

router = APIRouter()


@router.get("/api/agents")
def overview():
    return {**factory.overview(), "studio": hub.catalog(), "studio_tasks": hub.status("*")[:20]}


@router.post("/api/agents/promote/{key}")
def promote(key: str):
    """Keep a design BHIM keeps creating as a permanent agent."""
    try:
        return factory.promote(key)
    except KeyError:
        raise HTTPException(404, "That design isn't a candidate any more")


@router.post("/api/agents/{agent_id}/retire")
def retire_agent(agent_id: str):
    try:
        factory.retire(agent_id)
    except KeyError:
        raise HTTPException(404, "No such permanent agent")
    return {"ok": True}


@router.post("/api/tools/{name}/retire")
def retire_tool(name: str):
    if not tools.retire(name, "retired by you"):
        raise HTTPException(409, "That tool isn't active")
    return {"ok": True}


@router.post("/api/tools/{name}/restore")
def restore_tool(name: str):
    if not tools.restore(name):
        raise HTTPException(409, "That tool isn't retired")
    return {"ok": True}


@router.get("/api/tasks/{tid}")
def task(tid: str):
    """One background task's state (for a page that started it and follows it to the end)."""
    t = tasks.get(tid)
    if not t:
        raise HTTPException(404, "No such task")
    return t


@router.post("/api/tasks/{tid}/stop")
def stop_task(tid: str):
    """Stop a queued or running agent task before its next paid call."""
    before = tasks.get(tid)
    if not before:
        raise HTTPException(404, "No such task")
    tasks.stop(tid)
    return {"stopped": before["state"] in tasks.ACTIVE}


@router.post("/api/tasks/{tid}/retry")
def retry_task(tid: str):
    """Start a failed or interrupted agent task again, the same way it was started the first time."""
    t = tasks.get(tid)
    if not t:
        raise HTTPException(404, "No such task")
    if t["state"] not in ("error", "interrupted", "stopped"):
        raise HTTPException(409, "Only a task that failed, was stopped or was interrupted can be restarted")
    r = t.get("retry") or {}
    try:
        if r.get("type") == "agent":
            return hub.start(r["kind"], r.get("profile"))
        if r.get("type") == "reference":
            from app.studio import references
            references.start(r["id"])
            return next((x for x in tasks.listing("*") if x["key"] == f"reference:{r['id']}"), t)
        if r.get("type") == "story":
            from app.studio import ideas
            ideas.start_deep_dive(r["id"], r.get("profile"))
            return next((x for x in tasks.listing("*") if x["key"] == f"story:{r['id']}"), t)
        if r.get("type") == "sounds":
            from app.studio import missing_sounds as ms
            sounds = list(r.get("sounds") or [])
            return tasks.submit("sounds", t["title"], lambda say: ms.find_similar(sounds, say),
                                key="missing-sounds:" + ("|".join(sorted(sounds)) or "all"), joins=["missing-sounds:all"],
                                locks=["sfx-library"], link=t.get("link", ""), retry=r)
    except hub.NotConnected as e:
        raise HTTPException(409, str(e))
    raise HTTPException(409, "This task can't be restarted from here - start it again from its own page")


class LessonState(BaseModel):
    status: str          # active | off | proposed


@router.get("/api/skills")
def skills_overview():
    """The agents' built-in skills (with how often they were loaded and how those tasks went) and the guidelines
    they learned: waiting for a second sighting or your approval, in use, or switched off."""
    return skillbook.overview()


@router.post("/api/skills/lessons/{lid}")
def set_lesson(lid: str, body: LessonState):
    try:
        return skillbook.set_status(lid, body.status)
    except KeyError:
        raise HTTPException(404, "No such guideline")
    except ValueError:
        raise HTTPException(422, "Status must be active, off or proposed")


@router.delete("/api/skills/lessons/{lid}")
def delete_lesson(lid: str):
    skillbook.remove(lid)
    return {"ok": True}


@router.post("/api/skills/{name}/{state}")
def switch_skill(name: str, state: str):
    if state not in ("on", "off"):
        raise HTTPException(422, "State must be on or off")
    try:
        skillbook.set_skill(name, state == "on")
    except KeyError:
        raise HTTPException(404, "No such skill")
    return {"ok": True}
