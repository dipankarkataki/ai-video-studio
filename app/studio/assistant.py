"""Video Assistant: a chat panel that changes a project from plain instructions + media.

Gemini reads the message (and any attached image/audio/video/PDF/text) with the project's current
state, then calls tools:
  - direct changes (settings, requirements, pronunciations, script/style/character/shot prompts, uploads)
    are applied immediately and listed in the reply;
  - anything that costs money, deletes files or passes an approval gate is only PROPOSED - the user
    confirms it with a button, so the assistant can never bypass a gate.
"""
import base64
import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Dict, List, Optional

from google.genai import types
from PIL import Image

from app.core import language
from app.media import frame
from app.core import config
from app.studio import dialogue, guidelines
from app.studio import genres
from app.media import sounds
from app.studio import assets, storage, takes
from app.studio.dialogue import EMOTIONS
from app.ai.gemini import _fit_frame, _retry, client
from app.core.errors import BudgetStop

MAX_UPLOAD_MB = 20
HISTORY_TURNS = 16
MAX_TOOL_ROUNDS = 8

# proposals the user can confirm → (label, needs args)
ACTIONS = {
    "approve_research": "Approve research → write script",
    "revise_research": "Research again with this feedback",
    "skip_research": "Skip research",
    "revise_script": "Ask Gemini to revise the script",
    "approve_script": "Approve script → record voice",
    "back_to_script": "Go back to the script (from the voice or test-picture step)",
    "back_to_images": "Go back to the pictures (from the test video)",
    "rerecord_scene": "Re-record this scene's voice",
    "rerecord_all": "Re-record all scenes",
    "approve_voice": "Approve voice → draw test image",
    "reject_test_image": "Reject & redraw the test image",
    "approve_test_image": "Approve test image → draw the rest",
    "reject_image": "Reject & redraw this image",
    "retry_failed_images": "Retry failed images",
    "approve_images": "Approve all images",
    "preview": "Build free preview",
    "use_stills": "Build video free from the images",
    "assemble": "Assemble / re-assemble the video",
    "approve_final": "Approve final video (deletes intermediate files)",
    "resume": "Resume the paused/failed step",
}

SYSTEM = """You are "Video Assistant" inside Hindi Video Studio, an app that turns a topic into a Hindi-narrated
YouTube video. Workflow stages (each needs the creator's approval): research → script → voice → test_image →
images → (test_video → clips, only in paid AI-video mode) → review → done.

You help the creator change the project by calling tools. Rules:
- Make direct changes with the edit tools when the creator asks (settings, requirements, pronunciations,
  script text while in the script stage, style, characters, shot prompts, using uploaded files).
- When the creator says stop / cancel / रोको / band karo, call stop_work at once (no confirmation needed).
- To change the script while the test picture or test video is on screen, first propose back_to_script or
  back_to_images (if a step is running, stop_work first). Nothing is deleted by going back.
- NEVER approve, reject, regenerate, assemble or delete on your own: use propose_action. The creator
  confirms it with a button. Explain what it will do (and that rejected files are deleted).
- When the creator wants an image or script changed, prefer a precise prompt edit or a proposal with clear
  feedback. Shot/image prompts are ENGLISH and must never ask for text, letters or logos in the picture.
- Hindi narration is Devanagari, written exactly as spoken (numbers as words).
- Scenes are BEATS: narrator lines, character lines (each character has their own cast voice; change it with
  edit_character's voice) and sound effects (sfx) at exact moments. To add dialogue or effects to a scene, send
  the whole scene as beats with edit_scene.
- Don't invent facts. If a change affects facts, suggest revising the research or script instead.
- The video has a genre (horror, comedy, kids, devotional…) that sets tone, pace, visuals and background
  sounds. Each scene has background sound layers chosen from the sound catalogue; you can change them.
- The final video is: intro video + generated video + ending video (each optional; defaults can be saved).
- Use uploaded files only for what the creator asked. Look at attached media to understand requests
  (e.g. "make the images look like this").
- Changing voice or pronunciation only affects new recordings - propose re-recording. Changing style or a
  character only affects images drawn afterwards - propose redrawing the affected images if needed.
- You are part of BHIM Studio. BHIM is the studio manager with a team of agents (research & writing, media
  creation and editing, documents, data, code, new tools). When a request needs something YOUR tools can't do
  - e.g. create or edit an image/thumbnail/logo with instructions, make music/ambience/voice clips or a custom
  intro/ending video, research or fact-check, write extra content (captions, blog post, social posts,
  translation), documents/spreadsheets, calculations - call ask_bhim with a complete, self-contained brief
  (what to make, for which scene/shot, format, and how to apply it to this project). Never say it's impossible.
  BHIM can also apply its results to this project. Do things your own tools can do yourself.
- Reply briefly in ENGLISH (quote Hindi script lines in Hinglish, Roman letters), whatever language the creator
  writes in. Say exactly what you changed and what is
  waiting for their confirmation. If something isn't possible at this stage, say why and what to do."""


# ================================================================ tool declarations

def _fn(name: str, description: str, props: dict, required: Optional[List[str]] = None) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(name=name, description=description, parameters_json_schema={
        "type": "object", "properties": props, "required": required or []})


TOOLS = [types.Tool(function_declarations=[
    _fn("update_settings", "Change project settings / requirements. Only pass what should change.", {
        "voice": {"type": "string", "description": "Narrator voice id from voice_catalogue (Hindi voices like "
                                                    "hi-in-storyteller-2, or classic names like Kore)"},
        "music_volume": {"type": "number", "description": "Background music volume 0-0.5 (default 0.18)"},
        "burn_subtitles": {"type": "boolean"},
        "duration_min": {"type": "number", "description": "Target video length in minutes (0.5-30)"},
        "audience": {"type": "string"},
        "language_style": {"type": "string", "enum": ["conversational", "hinglish", "shuddh"]},
        "notes": {"type": "string", "description": "Replace the creator's extra instructions/requirements"},
        "notes_append": {"type": "string", "description": "Add a line to the extra instructions/requirements"},
        "pronunciations_add": {"type": "object", "additionalProperties": {"type": "string"},
                               "description": "written → spoken Hindi, e.g. {\"AI\": \"ए आई\"}"},
        "pronunciations_remove": {"type": "array", "items": {"type": "string"}},
        "genre": {"type": "string",
                  "description": "Video genre (sets tone, pace, visuals, sounds). Best changed before the script. One of "
                                 + ", ".join(genres.GENRES) + "; mix up to 3 with '+', main first (e.g. horror+mystery)."},
        "ambience_volume": {"type": "number", "description": "Background sounds level 0-0.8 (0 = off)"},
        "title_card": {"type": "boolean", "description": "Show the cinematic title (genre font) over the opening, "
                                                         "right after the intro"},
        "title_card_text": {"type": "string", "description": "Text for the title card ('' = the script's Hindi title)"},
        "intro_mode": {"type": "string", "enum": ["default", "custom", "none"],
                       "description": "Intro video: the creator's default, this project's own upload, or none"},
        "outro_mode": {"type": "string", "enum": ["default", "custom", "none", "same_as_intro"],
                       "description": "Ending video: default, own upload, none, or same as the intro"},
    }),
    _fn("edit_scene", "Edit one scene's narration/visual. In the script stage it just edits the text; in the "
        "voice, images, clips or review steps it re-records that scene's voice (and redraws its images if the "
        "visual changed), then the video must be re-assembled.", {
        "scene_id": {"type": "integer"},
        "narration_hi": {"type": "string", "description": "New Hindi narration (narrator only), exactly as spoken. "
                                                         "For scenes with dialogue or sound effects use beats instead."},
        "beats": {"type": "array", "description": "The whole scene as beats (replaces it): narrator/character lines "
                                                  "and sound effects in order", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["line", "sfx"]},
            "speaker": {"type": "string", "description": "'narrator' or a character id"},
            "text_hi": {"type": "string"}, "emotion": {"type": "string", "enum": [""] + EMOTIONS},
            "sound_en": {"type": "string"}, "volume": {"type": "number"}, "pause": {"type": "number"}}}},
        "visual_en": {"type": "string", "description": "New English visual description"},
    }, ["scene_id"]),
    _fn("edit_style", "Change the visual style paragraph used for every image drawn from now on.", {
        "style_bible": {"type": "string", "description": "English style paragraph"},
    }, ["style_bible"]),
    _fn("edit_character", "Change a recurring character: English visual description and/or their voice "
        "(voice id from the voice catalogue - then propose re-recording the scenes where they speak).", {
        "character_id": {"type": "string"}, "description_en": {"type": "string"},
        "voice": {"type": "string", "description": "voice id for this character's dialogue"},
    }, ["character_id"]),
    _fn("edit_shot_prompt", "Change a shot's first-frame image prompt and/or motion prompt (English).", {
        "shot_id": {"type": "string"}, "image_prompt_en": {"type": "string"}, "motion_prompt_en": {"type": "string"},
    }, ["shot_id"]),
    _fn("use_upload", "Use a file the creator uploaded.", {
        "upload_id": {"type": "string"},
        "purpose": {"type": "string", "enum": ["background_music", "style_reference", "character_reference",
                                               "shot_image", "reference_material", "intro_video", "ending_video"],
                    "description": "background_music: audio for the background. style_reference: image whose look "
                                   "all new images copy. character_reference: image showing a character's design "
                                   "(target = character_id). shot_image: replace a shot's image with this picture "
                                   "(target = shot_id). reference_material: read the file and add its key points "
                                   "to the project requirements. intro_video / ending_video: use a video as this "
                                   "project's intro or ending (target = \"default\" to also save it as the default "
                                   "for every new video)."},
        "target": {"type": "string", "description": "character_id or shot_id when needed"},
    }, ["upload_id", "purpose"]),
    _fn("ask_bhim", "Hand a task your tools can't do to BHIM (studio manager + agents). It works in the "
        "background and reports back in this panel.", {
        "task": {"type": "string", "description": "complete brief: goal, details, format, and how to use the result "
                                                  "in this project (e.g. 'then use it as the image of shot 3a')"},
        "upload_ids": {"type": "array", "items": {"type": "string"}, "description": "attached files BHIM needs"},
    }, ["task"]),
    _fn("set_scene_sound", "Choose the background sound layers for one scene (from the sound catalogue).", {
        "scene_id": {"type": "integer"},
        "layers": {"type": "array", "items": {"type": "object", "properties": {
            "sound_id": {"type": "string", "description": "id from the sound catalogue"},
            "volume": {"type": "number", "description": "0.1-1.0"}}, "required": ["sound_id", "volume"]}},
        "mood": {"type": "string"},
    }, ["scene_id", "layers"]),
    _fn("stop_work", "STOP the step that is running now and anything queued (e.g. the creator started something "
        "by mistake, or says stop/cancel/रोको). Takes effect at once, before the next paid AI call. Finished work "
        "is kept; resume later with propose_action resume.", {}),
    _fn("propose_action", "Propose a step the creator must confirm with a button (approvals, rejections, "
        "regeneration, assembly, re-recording, resume).", {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "scene_id": {"type": "integer", "description": "for rerecord_scene"},
        "shot_id": {"type": "string", "description": "for reject_image"},
        "feedback": {"type": "string", "description": "for revise_*/reject_* - what to change, specific"},
        "reason": {"type": "string", "description": "one short sentence shown to the creator"},
    }, ["action"]),
])]


# ================================================================ state given to the model

def _state(d: dict) -> dict:
    sc = d.get("script") or {}
    shots = storage.all_shots(d)
    return {
        "topic": d.get("topic"), "stage": d.get("stage"),
        "job": {k: (d.get("job") or {}).get(k) for k in ("state", "name", "message")},
        "video_mode": "free stills (zoom/pan)" if config.STILLS_MODE else "paid AI video",
        "settings": d.get("settings"),
        "approvals": {k: v.get("status") for k, v in (d.get("approvals") or {}).items()},
        "research": (None if not d.get("research") else
                     {"skipped": True} if d["research"].get("skipped") else
                     {"facts": [f"{f['id']}: {f['claim']}" for f in d["research"].get("facts", [])][:40]}),
        "title_hi": sc.get("title_hi"), "style_bible": sc.get("style_bible"),
        "characters": [{"id": c["id"], "name": c["name"], "description_en": c["description_en"],
                        "voice": c.get("voice"), "gender": c.get("gender"), "age": c.get("age"),
                        "personality": c.get("personality")} for c in sc.get("characters", [])],
        "scenes": [{"id": s["id"], "beats": [{k: v for k, v in b.items() if k != "resolved"}
                                             for b in dialogue.beats_of(s)], "visual_en": s.get("visual_en"),
                    "voice_seconds": s.get("audio_duration"),
                    "shots": [x["id"] for x in s.get("shots", [])]} for s in sc.get("scenes", [])],
        "shots": [{"id": x["id"], "image": x.get("image_status"), "clip": x.get("clip_status"),
                   "image_prompt_en": x.get("image_prompt_en"), "motion_prompt_en": x.get("motion_prompt_en")}
                  for x in shots],
        "test_shot": ((d.get("test") or {}).get("image") or {}).get("shot_id"),
        "uploads": [{"id": u["id"], "name": u["name"], "mime": u["mime"]} for u in d.get("attachments", [])],
        "genre": genres.get((d.get("settings") or {}).get("genre"))["label"],
        "channel": _channel_info(d),
        "voice_catalogue": _voice_catalogue((d.get("settings") or {}).get("genre")),
        "scene_sounds": {s["id"]: s.get("sound") for s in (d.get("script") or {}).get("scenes", [])},
        "sound_catalogue": [f"{c['id']}: {c['tags']}" for c in sounds.catalog()],
    }


def _voice_catalogue(genre: str) -> List[str]:
    """Top voices for this genre (both genders) + a few per other genre - keeps the prompt small."""
    from app.ai import voices
    vs = voices.data()["voices"]
    out = []
    genre = genres.main(genre)
    for g in [genre] + [x for x in genres.GENRES if x != genre]:
        n = 6 if g == genre else 2
        for gender in ("female", "male"):
            for v in sorted([v for v in vs if v["gender"] == gender and bool(v["hindi"]) != language.is_english()],
                            key=lambda v: -int(v["fit"].get(g, 0)))[:n]:
                out.append(f"{v['id']}: {voices.label(v)} [best for {g}]")
    return list(dict.fromkeys(out))


# ================================================================ uploads

def save_upload(slug: str, name: str, mime: str, data_b64: str) -> dict:
    raw = base64.b64decode(data_b64.split(",")[-1])
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise ValueError(f"File is larger than {MAX_UPLOAD_MB} MB")
    if not any(mime.startswith(p) for p in ("image/", "audio/", "video/", "application/pdf", "text/")):
        raise ValueError("Supported files: images, audio, video, PDF, text")
    uid = uuid.uuid4().hex[:8]
    ext = Path(name).suffix.lower()[:6] or "." + mime.split("/")[-1][:5]
    folder = storage.project_dir(slug) / "uploads"
    folder.mkdir(exist_ok=True)
    path = folder / f"{uid}{ext}"
    path.write_bytes(raw)
    item = {"id": uid, "name": name, "mime": mime, "path": f"uploads/{path.name}", "size": len(raw), "at": time.time()}
    storage.update(slug, lambda d: d.setdefault("attachments", []).append(item))
    storage.log(slug, f"Video Assistant: file uploaded - {name} ({len(raw) // 1024} KB)")
    return item


def _upload(d: dict, uid: str) -> dict:
    u = next((x for x in d.get("attachments", []) if x["id"] == uid), None)
    if not u:
        raise ValueError(f"No uploaded file with id {uid}")
    return u


# ================================================================ tool implementations

def _busy(d: dict) -> bool:
    return (d.get("job") or {}).get("state") == "running" or bool(d.get("queue"))


def t_update_settings(slug: str, a: dict) -> str:
    changes = []

    def fn(d):
        s = d["settings"]
        if "ambience_volume" in a:
            s["ambience_volume"] = max(0.0, min(0.8, float(a["ambience_volume"])))
            changes.append(f"background sounds level → {s['ambience_volume']}")
        if "genre" in a:
            if not genres.is_valid(a["genre"]):
                raise ValueError(f"Unknown genre {a['genre']}")
            a["genre"] = genres.normalize(a["genre"])
        if "voice" in a:
            from app.ai import voices
            if not voices.is_valid(a["voice"]):
                raise ValueError(f"Unknown voice {a['voice']}")
        for k in ("voice", "burn_subtitles", "audience", "language_style", "notes", "intro_mode", "outro_mode", "genre",
                  "title_card", "title_card_text"):
            if k in a:
                s[k] = a[k]
                changes.append(f"{k} → {a[k]}")
        if "music_volume" in a:
            s["music_volume"] = max(0.0, min(0.5, float(a["music_volume"])))
            changes.append(f"music volume → {s['music_volume']}")
        if "duration_min" in a:
            s["duration_min"] = max(0.5, min(float(config.MAX_VIDEO_MIN), float(a["duration_min"])))
            changes.append(f"target length → {s['duration_min']} min")
        if a.get("notes_append"):
            s["notes"] = (s.get("notes", "") + "\n" + a["notes_append"]).strip()
            changes.append(f"requirement added: {a['notes_append']}")
        pron = s.setdefault("pronunciations", {})
        for k, v in (a.get("pronunciations_add") or {}).items():
            pron[k] = v
            changes.append(f"pronounce '{k}' as '{v}'")
        for k in a.get("pronunciations_remove") or []:
            if pron.pop(k, None) is not None:
                changes.append(f"removed pronunciation fix for '{k}'")
    storage.update(slug, fn)
    d = storage.load(slug)
    notes = []
    if any(c.startswith(("voice", "pronounce", "removed pron")) for c in changes) and d["stage"] not in ("research", "script"):
        notes.append("Voice/pronunciation changes apply to new recordings - re-record to hear them.")
    if any(c.startswith(("target length", "audience", "language_style", "requirement", "notes")) for c in changes) \
            and d["stage"] not in ("research", "script"):
        notes.append("The script is already approved; these requirements affect a script revision only.")
    return "Changed: " + "; ".join(changes) + (". " + " ".join(notes) if notes else "") if changes else "Nothing to change."


def _kept_safe(slug: str, paths, what: str) -> Optional[str]:
    """The assistant never replaces locked or approved work by itself: it says so instead."""
    try:
        takes.require(slug, paths, what)
    except assets.Locked as e:
        return str(e)
    except takes.NeedsConfirm:
        return (f"{what} would replace work you approved, so I haven't done it. Use the redo button or the scene editor "
                "yourself and confirm there.")
    return None


def t_edit_scene(slug: str, a: dict) -> str:
    d = storage.load(slug)
    if _busy(d):
        return "Not possible now: a step is running - try again when it finishes."
    from app import pipeline
    if d.get("stage") in pipeline.EDITABLE_STAGES:
        sid = int(a["scene_id"])
        if not any(s["id"] == sid for s in d["script"]["scenes"]):
            return f"No scene {sid}"
        refused = _kept_safe(slug, pipeline.remade_by_edit(d, sid, a.get("narration_hi"), a.get("visual_en"),
                                                           beats=a.get("beats")), f"Changing scene {sid}")
        if refused:
            return refused
        pipeline.submit(slug, f"scene {sid}", pipeline.Call("edit_scene",
            slug, sid, a.get("narration_hi"), a.get("visual_en"), beats=a.get("beats")))
        return f"Scene {sid} is being updated (voice re-recorded; images redrawn if the visual changed). Re-assemble afterwards."
    if d.get("stage") != "script":
        back = {"test_image": "back_to_script", "test_video": "back_to_images"}.get(d.get("stage"))
        return (f"Scenes can't be edited at this step. Call propose_action {back}; once the creator confirms it, make this edit."
                if back else "Not possible at this step.")

    def fn(x):
        sc = next((s for s in x["script"]["scenes"] if s["id"] == int(a["scene_id"])), None)
        if not sc:
            raise ValueError(f"No scene {a['scene_id']}")
        if a.get("beats"):
            sc["beats"] = dialogue.clean(a["beats"], [c["id"] for c in x["script"].get("characters", [])])
            dialogue.sync(sc)
        elif a.get("narration_hi"):
            sc["narration_hi"] = a["narration_hi"].strip()
            sc["est_seconds"] = round(len(sc["narration_hi"].split()) / 140 * 60, 1)
            sc.pop("beats", None)
        if a.get("visual_en"):
            sc["visual_en"] = a["visual_en"].strip()
    storage.update(slug, fn)
    return f"Scene {a['scene_id']} updated."


def t_edit_style(slug: str, a: dict) -> str:
    d = storage.load(slug)
    drawn = [sh for sh in storage.all_shots(d) if sh.get("image_status") == "done" and sh.get("image")] if d.get("script") else []
    storage.update(slug, lambda x: x["script"].__setitem__("style_bible", a["style_bible"].strip()))
    if not drawn:
        return "Visual style updated. Images drawn from now on use it."
    from app.ai import picture_memory
    price = picture_memory.one_picture_price()
    return (f"Visual style updated. {len(drawn)} pictures are already drawn in the old look and stay as they are until redrawn - "
            f"redrawing all of them costs about ${len(drawn) * price:.2f} (about ${len(drawn) * price / 2:.2f} in Economy). "
            "Pictures drawn from now on use the new style.")


def t_edit_character(slug: str, a: dict) -> str:
    def fn(x):
        c = next((c for c in x["script"].get("characters", []) if c["id"] == a["character_id"]), None)
        if not c:
            raise ValueError(f"No character {a['character_id']}")
        if a.get("voice"):
            from app.ai import voices
            if not voices.is_valid(a["voice"]):
                raise ValueError(f"Unknown voice {a['voice']}")
            c["voice"], c["voice_why"] = a["voice"], "chosen in the Video Assistant"
        if a.get("description_en"):
            c["description_en"] = a["description_en"].strip()
    storage.update(slug, fn)
    return (f"Character {a['character_id']} updated."
            + (" Their new voice is used for scenes recorded from now on - propose re-recording their scenes."
               if a.get("voice") else "") + (" Redraw affected images to apply the look." if a.get("description_en") else ""))


def t_edit_shot_prompt(slug: str, a: dict) -> str:
    def fn(x):
        sh = storage.find_shot(x, a["shot_id"])
        for k in ("image_prompt_en", "motion_prompt_en"):
            if a.get(k):
                sh[k] = a[k].strip()
                if k == "motion_prompt_en":
                    sh["camera"] = None      # the new motion words decide the move
    storage.update(slug, fn)
    return f"Shot {a['shot_id']} prompt updated. Propose reject_image to redraw it with the new prompt."


def _to_png(src: Path, dst: Path, fit: bool, aspect: str = "16:9") -> None:
    img = Image.open(src).convert("RGB")
    img = _fit_frame(img, aspect) if fit else img   # what it replaces (e.g. a drawn character sheet) is preserved
    assets.write(dst, lambda part: img.save(part, "PNG"))


def t_use_upload(slug: str, a: dict) -> str:
    d = storage.load(slug)
    u = _upload(d, a["upload_id"])
    pdir = storage.project_dir(slug)
    src = pdir / u["path"]
    purpose, target = a["purpose"], a.get("target")

    if purpose in ("intro_video", "ending_video"):
        from app.studio import branding
        kind = "intro" if purpose == "intro_video" else "outro"
        if not u["mime"].startswith("video/"):
            return "That file is not a video."
        with src.open("rb") as fh:
            f = branding.save(fh, u["name"], pdir / "branding", kind)
        storage.update(slug, lambda x: x["settings"].__setitem__(f"{kind}_mode", "custom"))
        extra = ""
        if target == "default":
            branding.copy_to_default(f, kind)
            extra = " and saved as your default for new videos"
        storage.log(slug, f"Video Assistant: {kind} video set from {u['name']}{extra}")
        return f"{'Intro' if kind == 'intro' else 'Ending'} video set to {u['name']}{extra}. Re-assemble to apply it."

    if purpose == "background_music":
        if not u["mime"].startswith("audio/"):
            return "That file is not audio."
        for old in pdir.glob("music.*"):
            assets.discard(old)
        dst = pdir / f"music{Path(u['path']).suffix or '.mp3'}"
        assets.put(src, dst)
        storage.update(slug, lambda x: x["settings"].__setitem__("music_file", u["name"]))
        storage.log(slug, f"Video Assistant: background music set to {u['name']}")
        return f"Background music set to {u['name']}. It's used the next time the video is assembled."

    if purpose in ("style_reference", "character_reference", "shot_image") and not u["mime"].startswith("image/"):
        return "That file is not an image."

    if purpose == "style_reference":
        dst = pdir / "images" / f"style-upload-{u['id']}.png"
        _to_png(src, dst, fit=True, aspect=frame.aspect(d))
        storage.update(slug, lambda x: x.__setitem__("style_ref", storage.rel(dst, slug, bust=False)))
        storage.log(slug, f"Video Assistant: style reference set from {u['name']}")
        return "Style reference set. Every image drawn from now on copies its look; redraw existing images to apply it."

    if purpose == "character_reference":
        if not target:
            return "Which character? Give character_id."
        dst = pdir / "images" / f"char-{target}.png"
        refused = _kept_safe(slug, [f"images/char-{target}.png"], "Replacing this character sheet")
        if refused:
            return refused
        _to_png(src, dst, fit=False)

        def fn(x):
            c = next((c for c in x["script"].get("characters", []) if c["id"] == target), None)
            if not c:
                raise ValueError(f"No character {target}")
            c["ref_image"] = storage.rel(dst, slug, bust=False)
        storage.update(slug, fn)
        storage.log(slug, f"Video Assistant: character {target} reference set from {u['name']}")
        return f"Character {target} now uses your picture as its design reference for new images."

    if purpose == "shot_image":
        if d.get("stage") not in ("images", "clips", "review") or _busy(d):
            return "Shot images can be replaced in the images/clips/review stages while nothing is running."
        sh = storage.find_shot(d, target)
        from app import pipeline  # local import: pipeline imports a lot
        refused = _kept_safe(slug, takes.shot_slots(sh), f"Replacing the picture of shot {target}")
        if refused:
            return refused
        with assets.writing(slug, takes.shot_slots(sh)):
            pipeline.delete_rejected(slug, sh.get("image"), f"image of shot {target} (replaced by upload)")
            if sh.get("clip"):
                pipeline.delete_rejected(slug, sh["clip"], f"clip of shot {target} (its image was replaced)")
            dst = storage.image_file(slug, sh)
            _to_png(src, dst, fit=True, aspect=frame.aspect(d))

            def fn(x):
                storage.find_shot(x, target).update(image=storage.rel(dst, slug), image_status="done",
                                                    clip=None, clip_status="pending", error=None)
            storage.update(slug, fn)
        return f"Shot {target} now uses your image (cropped to {frame.aspect(d)}). Re-assemble to see it in the video."

    if purpose == "reference_material":
        data = src.read_bytes()
        resp = _retry(lambda: client().models.generate_content(
            model=config.GEMINI_TEXT_MODEL,
            contents=[types.Part.from_bytes(data=data, mime_type=u["mime"]),
                      f"Extract the key points from this file that a {language.name()} YouTube video script about "
                      f"'{d.get('topic')}' should follow (facts, requirements, tone). Max 8 short bullet points, English."]))
        points = (resp.text or "").strip()
        if not points:
            return "Couldn't read anything useful from that file."

        def fn(x):
            x["settings"]["notes"] = (x["settings"].get("notes", "") + f"\nFrom {u['name']}:\n{points}").strip()
        storage.update(slug, fn)
        storage.log(slug, f"Video Assistant: key points from {u['name']} added to requirements")
        return f"Added to requirements:\n{points}\n(Propose revise_research or revise_script to use them.)"
    return "Unknown purpose."


def t_set_scene_sound(slug: str, a: dict) -> str:
    from app import pipeline
    pipeline.set_scene_sound(slug, int(a["scene_id"]), [{"id": l["sound_id"], "volume": l.get("volume", 0.6)}
                                                       for l in a.get("layers", [])], a.get("mood", ""))
    return f"Scene {a['scene_id']} background sounds updated. Re-assemble to hear them."


def t_ask_bhim(slug: str, a: dict) -> str:
    from app.bhim import bridge
    return bridge.ask_bhim(slug, a["task"], a.get("upload_ids") or [])


def t_stop_work(slug: str, args: dict) -> str:
    from app.pipeline import jobs
    r = jobs.stop(slug)
    if not r["stopped"]:
        return "Nothing was running or queued."
    return (f"Stopped{' ' + repr(r['running']) if r['running'] else ''}"
            f"{' and dropped the queued ' + ', '.join(r['queued']) if r['queued'] else ''}. Finished work is kept; "
            "nothing more is spent. Resume continues from here.")


TOOL_FUNCS = {"set_scene_sound": t_set_scene_sound, "ask_bhim": t_ask_bhim, "stop_work": t_stop_work,
              "update_settings": t_update_settings, "edit_scene": t_edit_scene, "edit_style": t_edit_style,
              "edit_character": t_edit_character, "edit_shot_prompt": t_edit_shot_prompt, "use_upload": t_use_upload}


# ================================================================ chat

def add_upload_file(slug: str, src: Path, name: str, max_mb: int = 500) -> dict:
    """Register a file already on disk (e.g. made by BHIM) as a project upload."""
    import mimetypes
    if src.stat().st_size > max_mb * 1024 * 1024:
        raise ValueError(f"{name} is larger than {max_mb} MB")
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    uid = uuid.uuid4().hex[:8]
    folder = storage.project_dir(slug) / "uploads"
    folder.mkdir(exist_ok=True)
    dst = folder / f"{uid}{Path(name).suffix.lower()[:6]}"
    shutil.copyfile(src, dst)
    item = {"id": uid, "name": name, "mime": mime, "path": f"uploads/{dst.name}", "size": dst.stat().st_size,
            "at": time.time(), "from": "bhim"}
    storage.update(slug, lambda d: d.setdefault("attachments", []).append(item))
    return item


INLINE_MAX = 15 * 1024 * 1024   # bigger files are described, not sent to the model


def chat(slug: str, message: str, upload_ids: List[str], from_bhim: bool = False) -> dict:
    d = storage.load(slug)
    history = d.get("assistant", [])[-HISTORY_TURNS:]
    contents: List[types.Content] = []
    for h in history:
        text = (("[BHIM reported] " if h["role"] != "user" else "[BHIM asked] ") if h.get("from") == "bhim" else "") \
            + h["text"] + (f"\n[attached upload ids: {', '.join(h['uploads'])}]" if h.get("uploads") else "")
        if h.get("applied"):
            text += "\n[changes applied: " + "; ".join(h["applied"]) + "]"
        contents.append(types.Content(role="user" if h["role"] == "user" else "model", parts=[types.Part(text=text)]))

    parts = [types.Part(text=message or "(see attached files)")]
    for uid in upload_ids:
        u = _upload(d, uid)
        parts.append(types.Part(text=f"[attached file: upload_id={uid}, name={u['name']}, type={u['mime']}]"))
        fp = storage.project_dir(slug) / u["path"]
        if fp.stat().st_size <= INLINE_MAX and any(u["mime"].startswith(m) for m in
                                                   ("image/", "audio/", "video/", "application/pdf", "text/")):
            parts.append(types.Part.from_bytes(data=fp.read_bytes(), mime_type=u["mime"]))
    contents.append(types.Content(role="user", parts=parts))

    applied, proposals = [], []
    cfg = types.GenerateContentConfig(
        system_instruction=guidelines.get("studio.assistant") + "\n\nCURRENT PROJECT STATE (JSON):\n" + json.dumps(_state(d), ensure_ascii=False),
        tools=_for_language(TOOLS_FROM_BHIM if from_bhim else TOOLS), automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    reply, stopped = "", None
    try:
        for _ in range(MAX_TOOL_ROUNDS):
            resp = _retry(lambda: client().models.generate_content(model=config.GEMINI_TEXT_MODEL, contents=contents, config=cfg))
            calls = resp.function_calls or []
            if not calls:
                reply = resp.text or ""
                break
            contents.append(resp.candidates[0].content)  # keeps thought signatures for the next round
            results = []
            for fc in calls:
                args = dict(fc.args or {})
                try:
                    if fc.name == "propose_action":
                        if args.get("action") not in ACTIONS:
                            raise ValueError("unknown action")
                        p = {"id": uuid.uuid4().hex[:8], "action": args["action"], "status": "pending",
                             "label": ACTIONS[args["action"]], "reason": args.get("reason", ""),
                             "args": {k: args[k] for k in ("scene_id", "shot_id", "feedback") if args.get(k) not in (None, "")}}
                        proposals.append(p)
                        out = "Proposed - waiting for the creator to click confirm."
                    else:
                        out = TOOL_FUNCS[fc.name](slug, args)
                        applied.append(out.split("\n")[0])
                except Exception as e:  # noqa: BLE001 - tell the model, let it explain
                    out = f"Error: {e}"
                results.append(types.Part.from_function_response(name=fc.name, response={"result": out}))
            contents.append(types.Content(role="user", parts=results))
        else:
            reply = reply or "I made the changes above."
    except BudgetStop as e:      # no further call is made; what was already changed is still written down
        stopped, reply = e, str(e)

    now = time.time()

    def save(x):
        log = x.setdefault("assistant", [])
        log.append({"role": "user", "text": message, "uploads": upload_ids, "at": now,
                    **({"from": "bhim"} if from_bhim else {})})
        log.append({"role": "assistant", "text": reply.strip(), "applied": applied, "proposals": proposals, "at": now})
        if applied:
            x.setdefault("log", []).append({"at": now, "event": ("Video Assistant applied (asked by BHIM): "
                                                                  if from_bhim else "Video Assistant applied: ")
                                                                 + "; ".join(applied)})
    storage.update(slug, save)
    if stopped:
        raise stopped
    return {"reply": reply.strip(), "applied": applied, "proposals": proposals}


def mark_proposal(slug: str, pid: str, status: str) -> Dict:
    found = {}

    def fn(x):
        for m in x.get("assistant", []):
            for p in m.get("proposals", []):
                if p["id"] == pid:
                    p["status"] = status
                    found.update(p)
    storage.update(slug, fn)
    if not found:
        raise KeyError(pid)
    return found


def find_proposal(d: dict, pid: str) -> Optional[dict]:
    for m in d.get("assistant", []):
        for p in m.get("proposals", []):
            if p["id"] == pid:
                return p
    return None


def _channel_info(d: dict) -> str:
    from app.studio import channels
    return channels.brief(channels.get((d.get("settings") or {}).get("channel_id")))


def _for_language(tools: list) -> list:
    """The tools as an English video's assistant sees them (EN): fields described in English and the English script
    styles offered. A Hindi video gets the very same objects as before."""
    if not language.is_english():
        return tools
    out = []
    for f in (f for tl in tools for f in tl.function_declarations):
        schema = language.localize(f.parameters_json_schema)
        style = ((schema or {}).get("properties") or {}).get("language_style")
        if style and "enum" in style:
            style["enum"] = list(language.STYLES[language.ENGLISH])
        out.append(types.FunctionDeclaration(name=f.name, description=language.localize_description("", f.description or ""),
                                             parameters_json_schema=schema))
    return [types.Tool(function_declarations=out)]


# BHIM itself talks to the assistant through apply_to_video_project - it must not hand work back to BHIM
TOOLS_FROM_BHIM = [types.Tool(function_declarations=[f for t in TOOLS for f in t.function_declarations
                                                     if f.name != "ask_bhim"])]
