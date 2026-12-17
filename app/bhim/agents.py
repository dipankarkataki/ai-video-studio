"""The specialised agents. Each runs its own Gemini tool loop on one task and returns the standard response:
{task_id, status, summary, output_text, files, tools_used, validation, errors, pending}.
Agents never talk to each other directly - delegation goes through BHIM (the orchestrator).

An agent is a declarative spec: name, role, tools (an allow-list), rounds, model tier ("main" | "fast") and a
budget. The standing agents are below; BHIM's Agent Factory (factory.py) adds temporary ones at run time and
removes them when their task is done. Every task runs under a spending meter: spend is tagged with the agent, and
the agent stops the moment its budget is reached (a hard cap, checked every round)."""
import json
import threading
import time
from typing import Dict, List, Union

from google.genai import types

from app.core import config, costs
from app.studio import guidelines
from app.core.errors import BudgetStop, QuotaExhausted
from app.ai.gemini import _retry, client
from app.bhim import store, tools
from app.bhim.tools import BHIM, CONTENT, CREATOR, MEDIA, TOOLS_MGR, Cancelled, Ctx

AGENTS: Dict[str, dict] = {
    CONTENT: {
        "name": "Content Writing Agent", "emoji": "✍️", "rounds": 16,
        "tools": ["search_library", "web_research", "fact_check", "read_file", "save_text", "list_files", "inspect_file",
                  "video_project_info"],
        "role": """You are the Content Writing Agent of BHIM Studio: a world-class researcher, critical thinker and
writer. Specialities: research-backed articles, books, reports, scripts and storytelling.
- Research when facts matter (web_research), cross-check important claims (fact_check). Prefer primary,
  authoritative sources. Separate verified facts, interpretation, opinion and speculation. Flag misleading,
  fabricated, manipulative, outdated or hype claims; never repeat them as fact. When sources disagree, say so.
- Never invent facts, quotes, statistics, citations or references.
- Fiction/creative writing has full creative freedom, but must not be presented as fact.
- Scripts and stories: strong hook, clear structure and progression, emotional engagement, natural human
  voice, pacing, transitions, satisfying ending / call to action. Write in the language the user wants.
- Long outputs (chapters, full scripts, books): save them with save_text (one file per chapter is fine) and
  return the file paths; put a short version or excerpt in output_text.
- Match the length to the output. A video of N seconds needs about 2.5 spoken words per second and a line per
  shot, not a bible: no summaries of the books and guides you searched, no side-by-side matrices, no checklists
  nobody asked for. Quote a source only where the script uses it. Search the library once or twice with
  specific queries, then write.""",
    },
    MEDIA: {
        "name": "Media Agent", "emoji": "🎨", "rounds": 24,
        "tools": ["generate_image", "edit_image", "generate_speech", "list_voices", "list_sounds", "generate_ambience",
                  "images_to_video", "animate_image_ai", "make_gif", "save_svg", "create_document",
                  "create_spreadsheet", "convert_file", "read_file", "save_text", "list_files", "inspect_file",
                  "video_project_info", "import_from_video_project", "apply_to_video_project"],
        "role": """You are the Media Agent of BHIM Studio. You generate, edit, convert and export media and document
files: images, speech/voice-overs, ambience, videos (free image-to-video with zoom/pan; paid AI video only if
enabled), GIFs, SVG, PDF/DOCX/EPUB/HTML documents, XLSX/CSV.
- REUSE BEFORE YOU MAKE: before you generate an image, a sound or any other file, look at what already exists
  (list_files, list_sounds, the chat's files) and use a file that really fits the brief; make a new one only when
  none does. Say in your summary what you reused and why it fits.
- Pick the right tool and follow the requested format, size and quality. Write rich, specific image prompts in
  English (subject, setting, composition, lighting, style); keep a consistent style across a set by passing
  reference_files. Speech text is read aloud exactly - never put instructions in it.
- Validate every output with inspect_file before finishing. Never claim a file exists unless a tool created it.
- One try, one fix at most. Judge an image against the brief you wrote before generating; if it meets the brief,
  keep it. Do not regenerate an image over a small detail (a scar, a hand, a prop) or check it again and again with
  read_file: each try costs money and time. Never animate an image (animate_image_ai, paid) until the picture is
  accepted, and stop at the first clip that fits.
- A clip's frame must match its picture. If a tool returns a clip of the wrong shape, stop and report it; do not
  animate the rest.
- Episodes and YouTube videos are made in the Video Studio (start_video_project), not here.""",
    },
    CREATOR: {
        "name": "Creator Agent", "emoji": "🎬", "rounds": 32,
        "tools": ["create_ebook", "create_document", "create_spreadsheet", "images_to_video", "make_gif",
                  "save_svg", "convert_file", "list_sounds", "read_file", "save_text", "list_files", "inspect_file",
                  "video_project_info", "import_from_video_project", "apply_to_video_project"],
        "extra": ["delegate_to_content_writer", "delegate_to_media", "start_video_project"],
        "role": """You are the Creator Agent of BHIM Studio. You produce complete, finished deliverables (YouTube
videos, e-books, courses, reports, presentations, campaigns…) by assembling work from other agents.
- Work out every component the deliverable needs. Ask the Content Writing Agent for research/text
  (delegate_to_content_writer) and the Media Agent for images, audio, video and other media (delegate_to_media)
  - give each a precise, self-contained brief with format and quality requirements, and reuse their files.
- Only call the agents you actually need. Check what you receive (inspect_file/read_file) before using it.
- Assemble with your own tools (create_ebook, create_document, images_to_video…) and keep style and content
  consistent across all parts.
- When the user gives their OWN script, never rewrite it: pass the file with their full script as
  start_video_project's script_file (their words are kept; the studio adds scenes, voices, effects and visuals).
  Long scripts (over 30 minutes) need nothing special: the studio splits them into parts at paragraph breaks,
  makes them one after another and joins them into one complete video (up to 120 minutes).
- ANY story, drama, episode or YouTube video for the user's channel - however short, vertical or horizontal, with
  or without paid AI clips - is made with start_video_project, never by hand: it opens a project in the Video
  Studio where the creator approves each step and the paid ones (it is not finished until they do - report it as
  awaiting approval and give its link). The Video Studio has the picture, voice, AI-clip and assembly steps,
  the spend limits and the right frame shape. Do not build an episode yourself from images, voice and
  animate_image_ai in this chat: that work never reaches the Video Studio, cannot be resumed or approved there, and
  is not protected by its checks. Assemble a video yourself only for a one-off clip, preview or demo the user asked
  for outside the Video Studio.
- Size the work to the output. A script for a 60-90 second video is one page (the spoken words and one line per
  shot), not a production bible; do not ask for summaries of reference material that the output does not need.""",
    },
    TOOLS_MGR: {
        "name": "Tools Manager Agent", "emoji": "🛠️", "rounds": 12,
        "tools": ["run_python", "list_files", "inspect_file", "read_file"],
        "extra": ["list_tools", "install_package", "create_tool"],
        "role": """You are the Tools Manager Agent of BHIM Studio. You give other agents the capabilities they need.
- First check list_tools: reuse or extend an existing tool instead of duplicating it.
- DO NOT build capabilities from scratch when a proven Python package exists. Install it with install_package
  (e.g. qrcode, python-pptx, pypdf, pandas, reportlab, ebooklib, xlsxwriter, wordcloud…) and write only a thin
  wrapper tool around it. Vetted packages install at once; others need the user's approval - if so, finish
  with status awaiting_user and explain which package and why.
- Then create the wrapper with create_tool. It is safety-checked, tested in a sandbox with your test_args
  and registered only if the test passes - if it fails, read the error, fix the code and call create_tool
  again. Keep tools general and reusable, with a clear parameter schema and description.
- """ + tools.TOOL_CONTRACT,
    },
    BHIM: {
        "name": "BHIM (direct)", "emoji": "🧠", "rounds": 14,
        "tools": ["run_python", "web_research", "fact_check", "create_document", "create_spreadsheet", "save_svg",
                  "convert_file", "read_file", "save_text", "list_files", "inspect_file",
                  "video_project_info", "import_from_video_project", "apply_to_video_project",
                  "studio_status", "run_studio_agent"],
        "extra": ["install_package"],
        "role": """You are BHIM, the studio manager, executing a technical task yourself: code, calculations, data
processing, file transformations, small utilities. Use run_python (sandboxed) and inspect the output; fix
errors and re-run. Never claim code ran if it didn't; return the files you produced.""",
    },
}

COMMON_EXTRA = ["request_tool", "use_skill", "propose_lesson", "flag_guideline"]
_registry_lock = threading.RLock()   # AGENTS gains/loses temporary agents while others run


def grant(agent_id: str, names) -> None:
    """Permission is ONE source of truth - the tool's `agents` set: what an agent may call is exactly what it is
    shown. A spec's "tools" list is turned into grants here."""
    for n in names:
        if n in tools.REGISTRY:
            tools.REGISTRY[n].agents.add(agent_id)


for _aid, _spec in AGENTS.items():          # the standing agents' grants
    grant(_aid, _spec["tools"])


def get(agent: Union[str, dict]) -> dict:
    """The spec of a standing or temporary agent (or the spec itself)."""
    if isinstance(agent, dict):
        return agent
    with _registry_lock:
        return AGENTS[agent]


def register(agent_id: str, spec: dict) -> None:
    with _registry_lock:
        AGENTS[agent_id] = spec


def unregister(agent_id: str) -> None:
    with _registry_lock:
        AGENTS.pop(agent_id, None)


def budget_of(spec: dict) -> float:
    """The hard spending cap of one task by this agent."""
    from app.studio import prefs
    if spec.get("temporary"):
        return min(float(spec.get("budget_usd") or prefs.value("TEMP_AGENT_MAX_USD")), float(prefs.value("TEMP_AGENT_MAX_USD")))
    return float(spec.get("budget_usd") or prefs.value("AGENT_TASK_BUDGET_USD"))


def model_of(spec: dict) -> str:
    return config.GEMINI_FAST_MODEL if spec.get("model") == "fast" else config.GEMINI_TEXT_MODEL

FINISH = types.FunctionDeclaration(name="finish", description="Finish the task and report the result to BHIM.",
                                   parameters_json_schema={"type": "object", "properties": {
                                       "status": {"type": "string", "enum": ["completed", "failed", "awaiting_user"]},
                                       "summary": {"type": "string", "description": "what you did, 1-4 sentences"},
                                       "output_text": {"type": "string", "description": "the text deliverable or its excerpt"},
                                       "files": {"type": "array", "items": {"type": "string"},
                                                 "description": "deliverable files (paths from tool results)"},
                                       "limitations": {"type": "string"}, "pending": {"type": "string"}},
                                       "required": ["status", "summary"]})

EXTRA_DECLS = {
    "use_skill": types.FunctionDeclaration(
        name="use_skill", description="Load the full instructions of one of your skills (see the SKILLS list in your "
                                       "instructions). Free. Do it before starting work the skill covers.",
        parameters_json_schema={"type": "object", "properties": {
            "name": {"type": "string", "description": "the skill's name, exactly as listed"}}, "required": ["name"]}),
    "propose_lesson": types.FunctionDeclaration(
        name="propose_lesson", description="Note ONE general, reusable instruction that would make your future work "
                                           "better (a repeatable mistake you noticed). It is only a proposal: it "
                                           "reaches prompts once it is seen again or the creator approves it. Never put "
                                           "task content, links or permissions in it. At most 3 per task.",
        parameters_json_schema={"type": "object", "properties": {
            "lesson": {"type": "string", "description": "one imperative sentence, 20-300 characters"},
            "why": {"type": "string", "description": "what went wrong that it prevents"}}, "required": ["lesson"]}),
    "flag_guideline": types.FunctionDeclaration(
        name="flag_guideline", description="Flag an instruction the studio gives to an AI that looks wrong, missing, "
                                           "contradictory or limiting, with evidence. It only adds a concern to the "
                                           "Guidelines page; the creator decides. Never include links or code. At most "
                                           "2 per task.",
        parameters_json_schema={"type": "object", "properties": {
            "id": {"type": "string", "description": "the guideline id, e.g. script.writer"},
            "concern": {"type": "string", "description": "what is wrong or missing, 15-600 characters"},
            "evidence": {"type": "string", "description": "what you saw that shows it"}}, "required": ["id", "concern"]}),
    "request_tool": types.FunctionDeclaration(
        name="request_tool", description="Ask BHIM for a capability you don't have (the Tools Manager will find or "
                                         "build a tool and register it for you; it then appears in your tools).",
        parameters_json_schema={"type": "object", "properties": {
            "capability": {"type": "string", "description": "what the tool must do"},
            "inputs_and_outputs": {"type": "string", "description": "parameters you will pass and files you expect"}},
            "required": ["capability"]}),
    "delegate_to_content_writer": types.FunctionDeclaration(
        name="delegate_to_content_writer", description="Give a research/writing job to the Content Writing Agent.",
        parameters_json_schema={"type": "object", "properties": {
            "objective": {"type": "string"}, "instructions": {"type": "string"},
            "expected_output": {"type": "string"}}, "required": ["objective", "instructions", "expected_output"]}),
    "delegate_to_media": types.FunctionDeclaration(
        name="delegate_to_media", description="Give a media/document generation job to the Media Agent.",
        parameters_json_schema={"type": "object", "properties": {
            "objective": {"type": "string"}, "instructions": {"type": "string"},
            "expected_output": {"type": "string"},
            "input_files": {"type": "array", "items": {"type": "string"}}},
            "required": ["objective", "instructions", "expected_output"]}),
    "start_video_project": types.FunctionDeclaration(
        name="start_video_project", description="Start a full Hindi YouTube video project in the Video Studio "
                                                "(research → script → voice → images → video, with the creator's approvals).",
        parameters_json_schema={"type": "object", "properties": {
            "topic": {"type": "string"},
            "duration_min": {"type": "number", "description": "0.5-120 minutes. Over 30 minutes the studio makes it "
                                                              "in parts, one after another, and joins them into one video."},
            "genre": {"type": "string", "description": "devotional, educational, history, horror, mystery, fantasy, scifi, comedy, kids, motivational"},
            "audience": {"type": "string"}, "notes": {"type": "string"}, "voice": {"type": "string"},
            "channel": {"type": "string", "description": "channel name or id if the video is for one of the user's channels"},
            "research": {"type": "boolean", "description": "web research before the script. false for stories, "
                                                          "the user's own script, or when the user says no research; "
                                                          "true only when facts need checking"},
            "script_file": {"type": "string", "description": "chat file with the user's OWN finished script - it is "
                                                             "used word for word (length is measured from it; leave "
                                                             "duration_min 0)"}},
            "required": ["topic", "genre"]}),
    "request_specialist": types.FunctionDeclaration(
        name="request_specialist", description="Ask BHIM to create a temporary specialist agent for a part of your "
                                               "task that none of the standing agents does well. It is created, does "
                                               "that part, and is removed. Use it rarely - only for real gaps.",
        parameters_json_schema={"type": "object", "properties": {
            "objective": {"type": "string"}, "instructions": {"type": "string"}, "expected_output": {"type": "string"},
            "input_files": {"type": "array", "items": {"type": "string"}},
            "specialist": {"type": "object", "description": "name, purpose, role, tools (registered names), model "
                                                            "(fast|main), budget_usd, rounds"}},
            "required": ["objective", "instructions", "expected_output", "specialist"]}),
    "install_package": types.FunctionDeclaration(
        name="install_package", description="Install a proven Python package (pip name) so tools can import it. "
                                            "Vetted packages install immediately; others ask the user to approve.",
        parameters_json_schema={"type": "object", "properties": {
            "package": {"type": "string", "description": "exact pip package name, e.g. qrcode, python-pptx"},
            "reason": {"type": "string", "description": "what it is needed for"}}, "required": ["package", "reason"]}),
    "list_tools": types.FunctionDeclaration(
        name="list_tools", description="List all registered tools (built-in and created).",
        parameters_json_schema={"type": "object", "properties": {}}),
    "create_tool": types.FunctionDeclaration(
        name="create_tool", description="Create (or update) a tool: safety check → sandbox test → register.",
        parameters_json_schema={"type": "object", "properties": {
            "name": {"type": "string", "description": "snake_case"}, "description": {"type": "string"},
            "parameters": {"type": "object", "description": "JSON-schema 'properties' for run(args)"},
            "required": {"type": "array", "items": {"type": "string"}},
            "code": {"type": "string", "description": "full Python source defining def run(args) -> dict"},
            "test_args": {"type": "object", "description": "realistic arguments for the sandbox test"},
            "agents": {"type": "array", "items": {"type": "string"},
                       "description": "agents allowed: media, content_writer, creator, tools_manager, bhim"}},
            "required": ["name", "description", "parameters", "code", "test_args"]}),
}


def _decl(t: tools.Tool) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(name=t.name, description=t.description[:1000], parameters_json_schema={
        "type": "object", "properties": t.params or {}, "required": t.required or []})


def _declarations(agent: str) -> List[types.FunctionDeclaration]:
    spec = get(agent)
    decls = [_decl(t) for t in list(tools.REGISTRY.values()) if agent in t.agents]   # granted = shown
    extra = spec.get("extra", []) + COMMON_EXTRA + ([] if spec.get("temporary") else ["request_specialist"])
    decls += [EXTRA_DECLS[n] for n in extra if n in EXTRA_DECLS and not
              (agent == TOOLS_MGR and n in ("request_tool", "request_specialist"))]
    return decls + [FINISH]


def brief(task: dict, files: List[dict], dep_results: List[dict]) -> str:
    lines = [f"TASK {task['id']}" + (f" (part of {task['parent']})" if task.get("parent") else ""),
             f"Objective: {task['objective']}", f"Instructions: {task.get('instructions', '')}",
             f"Expected output: {task.get('expected_output', '')}"]
    if task.get("quality"):
        lines.append(f"Quality requirements: {task['quality']}")
    if task.get("inputs"):
        lines.append(f"Input files: {', '.join(task['inputs'])}")
    if task.get("context"):
        lines.append(f"Conversation context: {task['context'][:3000]}")
    if task.get("channel_context"):          # bounded, and only for the channel of the chat's video
        lines.append(f"About the channel and video this is for:\n{task['channel_context'][:3000]}")
    for r in dep_results:
        lines.append(f"\nResult of {r['task_id']} ({r.get('agent')}): {r.get('summary', '')}\n"
                     f"Files: {', '.join(r.get('files', [])) or 'none'}\nText: {(r.get('output_text') or '')[:6000]}")
    if task.get("fix"):
        lines.append(f"\nBHIM REVIEW - your previous attempt was not accepted. Fix this: {task['fix']}")
    lines.append("\nFiles in this chat: " + (", ".join(f"{f['path']} ({f['kind']})" for f in files[-60:]) or "none"))
    lines.append("\nWork step by step with your tools, validate outputs, then call finish.")
    return "\n".join(lines)


def run(agent: str, task: dict, ctx: Ctx, dep_results: List[dict], spent_before: float = 0.0) -> dict:
    """Run one task with one agent, inside its spending meter (spend tagged 'agent: <name>'). The budget covers
    the whole task: spent_before = what earlier attempts of the same task already spent."""
    spec = get(agent)
    token = costs.step.set(f"agent: {spec['name']}")
    try:
        budget = budget_of(spec)
        with costs.meter(agent, cap=max(0.0, budget - spent_before)) as m:
            try:
                out = _run(agent, spec, task, ctx, dep_results, m, spent_before)
            except BudgetStop as e:
                if e.scope != "agent":             # the month or the whole job: not this agent's to absorb
                    raise
                ctx.log(f"💰 budget reached - {e}")
                out = _result(task, ctx, "failed", f"Stopped at its budget (${budget:.2f}). {e}", "", [],
                              f"budget of ${budget:.2f} reached", "raise the budget or split the task")
                out["budget_stop"] = True
        out["usd"] = round(m.usd, 4)
        return out
    finally:
        costs.step.reset(token)


def _skills_text(agent: str, spec: dict) -> str:
    """The skill index and the guidelines this agent has learned (empty if none)."""
    from app.bhim import skillbook
    try:
        t = skillbook.prompt_for(agent, temporary=bool(spec.get("temporary")))
    except Exception:  # noqa: BLE001 - a damaged notebook must never stop an agent
        return ""
    return "\n\n" + t if t else ""


def _run(agent: str, spec: dict, task: dict, ctx: Ctx, dep_results: List[dict], spent: "costs.Meter",
         spent_before: float = 0.0) -> dict:
    budget = budget_of(spec)
    d = store.load(ctx.sid)
    contents = [types.Content(role="user", parts=[types.Part(text=brief(task, d["files"], dep_results))])]
    seen_notes = len(d.get("notes", []))
    system = (guidelines.get(f"agent.{agent}", spec["role"]) + _skills_text(agent, spec) + "\n\nNEVER re-implement standard file formats or algorithms by hand (QR/barcodes, PPTX/DOCX/XLSX internals, PDF parsing, image/audio codecs, compression, encryption, charts…). If a library you need is missing, get it with install_package (or request_tool) - proven packages, not home-made code.\n\nRules: work only on your task; never invent results; never claim a file or "
              "action exists unless a tool returned it; if something can't be done, finish with status failed "
              "and explain. Language of deliverables (documents, voice-overs, scripts): match the user's request. "
              "Your own messages, summaries and explanations to the user are always in English (Hinglish only to quote "
              "Hindi content).")
    for rnd in range(int(spec["rounds"])):
        if ctx.cancelled():
            raise Cancelled()
        if spent_before + spent.usd >= budget:   # hard cap for the whole task: stop before the next paid call
            ctx.log(f"💰 budget reached (${spent_before + spent.usd:.2f} of ${budget:.2f}) - stopping")
            out = _result(task, ctx, "failed", f"Stopped at its budget (${budget:.2f}) after {rnd} rounds.", "",
                          [], f"budget of ${budget:.2f} reached", "raise the budget or split the task")
            out["budget_stop"] = True
            return out
        notes = store.load(ctx.sid).get("notes", [])
        if len(notes) > seen_notes:  # the user added instructions while we were working
            new = [n["text"] for n in notes[seen_notes:]]
            seen_notes = len(notes)
            contents.append(types.Content(role="user", parts=[types.Part(
                text="Additional instruction from the user (apply it if relevant to your task): " + " | ".join(new))]))
        cfg = types.GenerateContentConfig(
            system_instruction=system, tools=[types.Tool(function_declarations=_declarations(agent))],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        resp = _retry(lambda: client().models.generate_content(model=model_of(spec), contents=contents,
                                                               config=cfg))
        calls = resp.function_calls or []
        if not calls:
            text = resp.text or ""
            if rnd < spec["rounds"] - 1 and not text.strip():
                contents.append(types.Content(role="user", parts=[types.Part(text="Continue, then call finish.")]))
                continue
            return _result(task, ctx, "completed", text[:300], text, [], "", "")
        contents.append(resp.candidates[0].content)
        parts, finished = [], None
        for fc in calls:
            args = dict(fc.args or {})
            if fc.name == "finish":
                finished = args
                parts.append(types.Part.from_function_response(name="finish", response={"result": "ok"}))
                continue
            ctx.log(f"{spec['emoji']} {fc.name}({_short(args)})")
            out = _call(fc.name, args, ctx, task)
            ctx.log(f"   → {'✓' if out.get('ok', True) else '✗'} {_short(out.get('files') or out.get('error') or out.get('result'), 140)}")
            parts.append(types.Part.from_function_response(name=fc.name, response={"result": _trim(out)}))
        contents.append(types.Content(role="user", parts=parts))
        if finished:
            st = finished.get("status", "completed")
            return _result(task, ctx, st, finished.get("summary", ""), finished.get("output_text", ""),
                           finished.get("files") or [], finished.get("limitations", ""), finished.get("pending", ""))
    return _result(task, ctx, "failed", "Ran out of steps before finishing.", "", [], "step limit reached", "")


def _call(name: str, args: dict, ctx: Ctx, task: dict) -> dict:
    orch = ctx.orchestrator
    if name == "use_skill":
        from app.bhim import skillbook
        text = skillbook.read(str(args.get("name", "")), ctx.agent)
        if text is None:
            return {"ok": False, "error": "No such skill for you. Names: " + ", ".join(
                x["name"] for x in skillbook.catalog(ctx.agent))}
        ctx.tools_used.append(f"skill:{args['name']}")
        return {"ok": True, "result": text}
    if name == "propose_lesson":
        from app.bhim import skillbook
        if ctx.tools_used.count("propose_lesson") >= 3:
            return {"ok": False, "error": "Enough proposals for this task."}
        ctx.tools_used.append("propose_lesson")
        item = skillbook.learn(skillbook.key_for(get(ctx.agent), ctx.agent), str(args.get("lesson", "")),
                               str(args.get("why", "")), source="agent", task=task["id"])
        return {"ok": True, "result": "noted (a proposal - it is used once confirmed)"} if item else \
            {"ok": False, "error": "Not accepted: one clear sentence of 20-300 characters, no links, code or permissions."}
    if name == "flag_guideline":
        from app.studio import guidelines as _g
        if ctx.tools_used.count("flag_guideline") >= 2:
            return {"ok": False, "error": "Enough flags for this task."}
        gid = str(args.get("id", ""))
        if gid not in _g.CATALOG or _g.CATALOG[gid].locked:
            return {"ok": False, "error": "No such instruction. Ids: " + ", ".join(
                k for k, v in _g.CATALOG.items() if not v.locked)}
        ctx.tools_used.append("flag_guideline")
        item = _g.add_concern(gid, str(args.get("concern", "")), str(args.get("evidence", "")), by=f"agent: {ctx.agent}")
        return {"ok": True, "result": "noted on the Guidelines page"} if item else \
            {"ok": False, "error": "Not accepted: 15-600 characters, no links, code or orders."}
    if name == "request_tool":
        return orch.request_tool(ctx, task, args.get("capability", ""), args.get("inputs_and_outputs", ""))
    if name == "delegate_to_content_writer":
        return orch.subtask(ctx, task, CONTENT, args)
    if name == "delegate_to_media":
        return orch.subtask(ctx, task, MEDIA, args)
    if name == "request_specialist":
        if get(ctx.agent).get("temporary"):
            return {"ok": False, "error": "A temporary agent can't create further agents - finish your part."}
        return orch.subtask(ctx, task, "new", args)
    if name == "start_video_project":
        return orch.start_video_project(ctx, args)
    if name == "install_package":
        from app.bhim import packages
        return packages.request(ctx.sid, ctx.task_id, args.get("package", "").strip(), args.get("reason", ""))
    if name == "list_tools":
        return {"ok": True, "result": tools.tool_list()}
    if name == "create_tool":
        return tools.create_tool(ctx, args.get("name", ""), args.get("description", ""), args.get("parameters") or {},
                                 args.get("required") or [], args.get("code", ""), args.get("test_args") or {},
                                 args.get("agents"))
    return tools.execute(ctx, name, args)


def _result(task, ctx, status, summary, text, files, limitations, pending) -> dict:
    real = {f["path"] for f in store.load(ctx.sid)["files"]}
    claimed_missing = [f for f in files if f not in real]
    return {"task_id": task["id"], "agent": ctx.agent, "status": status, "summary": summary,
            "output_text": text, "files": [f for f in files if f in real], "tools_used": sorted(set(ctx.tools_used)),
            "errors": limitations + (f" | claimed but missing files: {claimed_missing}" if claimed_missing else ""),
            "pending": pending, "at": time.time()}


def _short(x, n: int = 90) -> str:
    s = json.dumps(x, ensure_ascii=False, default=str) if not isinstance(x, str) else x
    return s if len(s) <= n else s[:n] + "…"


def _trim(out: dict) -> dict:
    s = json.dumps(out, ensure_ascii=False, default=str)
    return out if len(s) < 40000 else {"ok": out.get("ok"), "files": out.get("files"), "result": s[:40000] + "…(truncated)"}


__all__ = ["AGENTS", "run", "QuotaExhausted"]
