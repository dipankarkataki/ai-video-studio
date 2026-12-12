"""Bridge between BHIM and the Video Studio.

- Video Assistant → BHIM: anything the assistant's own tools can't do (new media, research, documents, image
  editing, code…) is handed to BHIM in a chat linked to the project (project["bhim_session"] ↔
  session["project"]). BHIM's messages in that chat are mirrored into the project's assistant panel.
- BHIM → project: agents can read a project (video_project_info), copy its files into the chat
  (import_from_video_project) and apply results (apply_to_video_project). Applying goes through the project's
  Video Assistant, so approvals, paid steps and deletions still wait for the creator's confirmation.
"""
import shutil
import time
from typing import List

from app.studio import storage
from app.bhim import sandbox, store
from app.bhim.tools import BHIM, CONTENT, CREATOR, MEDIA, S, SL, Ctx, tool


# ================================================================ links

def linked_session(slug: str) -> str:
    """The BHIM chat for this project (created on first use)."""
    d = storage.load(slug)
    sid = d.get("bhim_session")
    if sid:
        try:
            store.load(sid)
            return sid
        except FileNotFoundError:
            pass
    title = ((d.get("script") or {}).get("title_hi") or d.get("topic") or slug)[:50]
    s = store.new_session(f"🎬 {title}")
    store.update(s["id"], lambda x: x.__setitem__("project", slug))
    storage.update(slug, lambda x: x.__setitem__("bhim_session", s["id"]))
    return s["id"]


def ask_bhim(slug: str, task: str, upload_ids: List[str]) -> str:
    """Called by the Video Assistant. Copies the attached uploads into the chat and posts the brief."""
    from app.bhim import orchestrator
    d = storage.load(slug)
    sid = linked_session(slug)
    files = []
    pdir = storage.project_dir(slug)
    for uid in upload_ids or []:
        u = next((x for x in d.get("attachments", []) if x["id"] == uid), None)
        if not u:
            continue
        src = pdir / u["path"]
        if not src.is_file() or src.is_symlink():
            continue
        dst = store.unique_path(sid, u["name"])
        shutil.copyfile(src, dst)
        files.append(store.register_file(sid, dst, "user", "from the Video Studio")["path"])
    title = (d.get("script") or {}).get("title_hi") or d.get("topic")
    text = (f"[From the Video Studio - video project '{title}' (id {slug}), current step: {d.get('stage')}]\n"
            f"{task.strip()}")
    was_busy = orchestrator.busy(store.load(sid))
    orchestrator.post_message(sid, text, files)
    storage.log(slug, f"Video Assistant handed a task to BHIM: {task.strip()[:150]}")
    return ("Sent to BHIM, which is busy with earlier work - its reply will appear here." if was_busy
            else "Handed to BHIM - its agents are working on it; progress and results will appear here.")


def mirror(sid: str, msg: dict) -> None:
    """Copy a BHIM message from a linked chat into the project's assistant panel."""
    try:
        slug = store.load(sid).get("project")
        if not slug:
            return
        item = {"role": "assistant", "from": "bhim", "kind": msg.get("kind"), "text": msg.get("text", ""),
                "bhim_session": sid, "files": msg.get("files", []), "links": msg.get("links", []),
                "applied": [], "proposals": [], "at": time.time()}
        storage.update(slug, lambda x: x.setdefault("assistant", []).append(item))
    except Exception:  # noqa: BLE001 - mirroring is best-effort (project may have been deleted)
        pass


def plan_context(sid: str) -> str:
    """What BHIM's planner is told about Video Studio projects."""
    lines = []
    linked = store.load(sid).get("project")
    if linked:
        try:
            d = storage.load(linked)
            lines.append(f"THIS CHAT IS LINKED TO VIDEO PROJECT '{linked}' "
                         f"('{(d.get('script') or {}).get('title_hi') or d.get('topic')}', step {d.get('stage')}). "
                         "Requests here are about that video unless the user says otherwise.")
        except FileNotFoundError:
            pass
    projects = storage.list_projects()[:15]
    if projects:
        lines.append("Video Studio projects: " + " | ".join(
            f"{p.get('slug')}: {p.get('title_hi') or p.get('topic', '')} ({p.get('stage')})" for p in projects))
    lines.append("To read or change a video project, agents use video_project_info, import_from_video_project "
                 "(copy a project image/audio/video into this chat to edit it) and apply_to_video_project (the "
                 "project's Video Assistant applies settings, script, style, shot prompts, images, music, "
                 "intro/ending; approvals and redraws wait for the creator's confirmation). Assign such work to "
                 "the media agent, the creator, or bhim (direct).")
    return "\n".join(lines)


# ================================================================ agent tools

def _slug(ctx: Ctx, project: str) -> str:
    if project:
        try:
            storage.load(project)
            return project
        except FileNotFoundError:
            match = [p for p in storage.list_projects()
                     if project.lower() in f"{p.get('title_hi') or ''} {p.get('topic') or ''}".lower()]
            if len(match) == 1:
                return match[0]["slug"]
            raise ValueError(f"No single video project matches '{project}' - call video_project_info with no "
                             "project to list them")
    linked = store.load(ctx.sid).get("project")
    if linked:
        return linked
    raise ValueError("Which video project? Call video_project_info with no project to list them.")


def _project_files(slug: str) -> List[str]:
    root = storage.project_dir(slug)
    out = []
    for sub in ("images", "audio", "video", "publish", "branding", "uploads", "script", "research"):
        for f in sorted((root / sub).rglob("*")) if (root / sub).exists() else []:
            rel = f.relative_to(root)
            if f.is_file() and not f.is_symlink() and not any(x.startswith(".") for x in rel.parts):
                out.append(rel.as_posix())
    return out[:300]


@tool("video_project_info", "Read a Video Studio project: step, settings, script scenes, shots and their prompts, "
      "characters, style, background sounds and its files. With no project (and no project linked to this chat) "
      "it lists the projects.", {"project": S}, {MEDIA, CREATOR, BHIM, CONTENT})
def video_project_info(ctx: Ctx, project: str = ""):
    from app.studio import assistant
    try:
        slug = _slug(ctx, project)
    except ValueError:
        if project:
            raise
        return {"ok": True, "projects": [{"id": p["slug"], "title": p.get("title_hi") or p.get("topic"),
                                          "stage": p.get("stage")} for p in storage.list_projects()]}
    st = assistant._state(storage.load(slug))
    for k in ("voice_catalogue", "sound_catalogue"):
        st.pop(k, None)
    return {"ok": True, "project": slug, "state": st, "files": _project_files(slug)}


@tool("import_from_video_project", "Copy a file of a Video Studio project (e.g. images/scene-002-part-001.png, "
      "audio/scene-001.wav, publish/thumbnail.jpg) into this chat so you can edit or use it.",
      {"path": S, "project": S}, {MEDIA, CREATOR, BHIM}, required=("path",))
def import_from_video_project(ctx: Ctx, path: str, project: str = ""):
    slug = _slug(ctx, project)
    root = storage.project_dir(slug)
    src = root / path.split("?")[0]
    rel = src.relative_to(root) if sandbox.inside(root, src) else None
    if rel is None or src.is_symlink() or not src.is_file() or any(x.startswith(".") for x in rel.parts) \
            or rel.parts[0] not in ("images", "audio", "video", "publish", "branding", "uploads", "script", "research"):
        raise ValueError(f"'{path}' is not a file of project {slug} (see video_project_info → files)")
    dst = ctx.out(f"{slug[:20]}-{src.name}", src.suffix.lower())
    shutil.copyfile(src, dst)
    return {"ok": True, "file": ctx.done(dst, f"from video project {slug}: {rel.as_posix()}")}


@tool("apply_to_video_project", "Change a Video Studio project by instructing its Video Assistant, optionally with "
      "files from this chat. It can: change settings (voice, genre, length, intro/ending, ambience), pronunciations, "
      "scene narration/visuals, visual style, characters, shot prompts, background sounds; use a file as a shot's "
      "image, the background music, a style/character reference, reference material, or the intro/ending video. "
      "Steps that approve, regenerate, re-assemble or delete are proposed to the creator, who confirms them in the "
      "Video Studio. Be explicit, e.g. 'Use the attached image as the image of shot 3a'.",
      {"instruction": S, "files": SL, "project": S}, {MEDIA, CREATOR, BHIM}, required=("instruction",))
def apply_to_video_project(ctx: Ctx, instruction: str, files: List[str] = None, project: str = ""):
    from app.studio import assistant
    slug = _slug(ctx, project)
    ids = []
    for f in files or []:
        p = ctx.path(f)
        ids.append(assistant.add_upload_file(slug, p, p.name)["id"])
    r = assistant.chat(slug, instruction, ids, from_bhim=True)
    ctx.log(f"Video Assistant ({slug}): {(r['reply'] or '')[:150]}")
    return {"ok": True, "project": slug, "assistant_reply": r["reply"], "applied": r["applied"],
            "waiting_for_creator_confirmation": [p["label"] for p in r["proposals"]],
            "note": "Tell the user what was applied and which buttons are waiting in the Video Studio panel."}


@tool("control_video_project", "Control a Video Studio project's work directly: 'stop' (stop the running step and "
      "anything queued at once - nothing more is spent, finished work is kept), 'resume' (continue a stopped, paused "
      "or failed step from its checkpoint), 'start_part' (start the next part of a long video; give part), 'merge' "
      "(join all approved parts of a long video into one), 'reopen' (re-open an approved video or part for editing - "
      "back to the review step with all files kept; it must then be approved again), 'status' (what is running/waiting). "
      "Use it when the user says stop/cancel/resume/continue/start the next part/merge/edit an approved video again. Approvals are NOT done here - the creator "
      "approves each step in the Video Studio.",
      {"action": {"type": "string", "enum": ["stop", "resume", "start_part", "merge", "reopen", "status"]},
       "project": S, "part": {"type": "integer"}}, {MEDIA, CREATOR, BHIM, CONTENT}, required=("action",))
def control_video_project(ctx: Ctx, action: str, project: str = "", part: int = 0):
    from fastapi import HTTPException

    from app.api import projects as api
    from app.studio import overview
    slug = _slug(ctx, project)
    try:
        if action == "stop":
            r = api.stop(slug)
            storage.log(slug, "Stopped by BHIM at the creator's request")
            return {"ok": True, "project": slug, **r,
                    "note": "Stopped. Tell the user finished work is kept and Resume continues later."
                    if r["stopped"] else "Nothing was running."}
        if action == "resume":
            return {"ok": True, "project": slug, **api.resume(slug)}
        if action == "start_part":
            d = storage.load(slug)
            main = (d.get("part_of") or {}).get("id") or slug
            k = part or next((p["k"] for p in storage.load(main).get("series", {}).get("parts", []) if not p.get("slug")), 0)
            if not k:
                raise ValueError("All parts are already started")
            return {"ok": True, "project": main, "part": k, **api.start_part(main, k)}
        if action == "merge":
            d = storage.load(slug)
            main = (d.get("part_of") or {}).get("id") or slug
            return {"ok": True, "project": main, **(api.merge_parts(main) or {})}
        if action == "reopen":
            return {"ok": True, "project": slug, **api.reopen(slug),
                    "note": "Re-opened: the creator can now edit it in the Video Studio, re-assemble and approve again."}
        if action == "status":
            d = storage.load(slug)
            return {"ok": True, "project": slug, "stage": d.get("stage"), "job": d.get("job"),
                    "queue": d.get("queue"), "next_for_creator": overview.attention(d)}
    except HTTPException as e:
        raise ValueError(str(e.detail))
    raise ValueError(f"Unknown action {action}")


# ================================================================ the studio's own agents (BHIM orchestrates them)

@tool("studio_status", "What the studio's background agents are doing: YouTube sync, growth analysis, story scout, "
      "demand map, self-check, attention model, Studio Doctor - running, queued and recent results.",
      {}, {BHIM, CREATOR})
def studio_status(ctx: Ctx):
    from app.studio import hub
    rows = hub.status("*")[:15]
    return {"ok": True, "result": {"agents": hub.catalog(), "tasks": [
        {k: t.get(k) for k in ("kind", "title", "state", "message", "error", "scope")} for t in rows]}}


@tool("run_studio_agent", "Start one of the studio's background agents: sync (YouTube data + analysis), analyze, "
      "stories (story scout), demand (demand map), selfcheck, attention, doctor. If it is already running, this "
      "joins it (nothing is paid twice). channel = a channel profile name or id (default: the active profile).",
      {"agent": S, "channel": S}, {BHIM}, required=("agent",))
def run_studio_agent(ctx: Ctx, agent: str, channel: str = ""):
    from app.studio import channels, growth, hub
    if agent not in hub.AGENTS:
        return {"ok": False, "error": f"Unknown studio agent '{agent}'. Choose: {', '.join(hub.AGENTS)}"}
    ch = next((c for c in channels.list_all() if channel and channel.lower() in (c["id"], c["name"].lower())), None)
    if channel and not ch:
        return {"ok": False, "error": f"No channel profile called '{channel}'"}
    try:
        t = hub.start(agent, ch["id"] if ch else growth.active())
    except hub.NotConnected as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "result": {"task": t["id"], "state": t["state"], "title": t["title"],
                                   "note": "It runs in the background; Runs & queue shows its progress."}}

