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
