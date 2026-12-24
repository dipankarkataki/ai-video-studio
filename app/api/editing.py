"""Changing an approved project: characters and their voices, scenes, the title card, re-assembling."""
import time
from typing import List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.core import language
from app.studio import dialogue
from app import pipeline
from app.studio import assets, lines, speech_check, storage, takes
from app.media import transcribe
from app.studio import music
from app.media import titlecard
from app.media import frame
from app.ai import voices
from fastapi import APIRouter
from app.api.deps import _load, _require_idle, _require_stage, _confirm_replace
from app.core import costs
from app.core.errors import QuotaExhausted

router = APIRouter()


class CharacterEdit(BaseModel):
    voice: Optional[str] = None
    gender: Optional[str] = None
    age: Optional[str] = None
    personality: Optional[str] = Field(None, max_length=300)
    rerecord: bool = False   # re-record the scenes where this character speaks


@router.patch("/api/projects/{slug}/characters/{cid}")
def edit_character(slug: str, cid: str, body: CharacterEdit):
    d = _load(slug)
    if not any(c["id"] == cid for c in (d.get("script") or {}).get("characters", [])):
        raise HTTPException(404, "Character not found")
    if body.voice and not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    if body.rerecord:
        _require_idle(d)
        if d.get("stage") not in pipeline.EDITABLE_STAGES:
            raise HTTPException(409, "Voices can be re-recorded from the voice step on")
        held = assets.locks(slug)          # asked before anything about the character is changed
        takes.require(slug, [p for p in (takes.scene_voice(i) for i in dialogue.scenes_with(d["script"], cid))
                             if p not in held], "Re-record this character's scenes")

    def fn(x):
        c = next(c for c in x["script"]["characters"] if c["id"] == cid)
        for k, v in body.model_dump(exclude_none=True, exclude={"rerecord"}).items():
            c[k] = v
        if body.voice:
            c["voice_why"] = "chosen by you"
    storage.update(slug, fn)
    ids = dialogue.scenes_with(_load(slug)["script"], cid)
    if body.rerecord and ids:
        held = assets.locks(slug)
        ids = [i for i in ids if takes.scene_voice(i) not in held]          # locked voice-overs stay as they are
    if body.rerecord and ids:
        pipeline.submit(slug, "voice", pipeline.Call("record_voice", slug, ids))
    return {"scenes": ids}


@router.post("/api/projects/{slug}/cast")
def recast(slug: str):
    d = _load(slug)
    _require_idle(d)
    pipeline.submit(slug, "casting", pipeline.Call("cast_characters", slug, only_missing=False))
    return {"ok": True}


class SceneEdit(BaseModel):
    narration_hi: Optional[str] = Field(None, max_length=5000)
    visual_en: Optional[str] = Field(None, max_length=3000)
    redraw_images: bool = False
    beats: Optional[List[dict]] = Field(None, max_length=80)
    space: Optional[str] = None


class NewScene(BaseModel):
    after_id: Optional[int] = None   # None = at the start
    narration_hi: str = Field("", max_length=5000)
    visual_en: str = Field("", max_length=3000)
    beats: Optional[List[dict]] = Field(None, max_length=80)
    space: Optional[str] = None


def _editable(slug: str, scene_id: Optional[int] = None) -> dict:
    d = _load(slug)
    _require_idle(d)
    if d.get("stage") not in pipeline.EDITABLE_STAGES:
        raise HTTPException(409, "Scenes can be changed in the voice, images, clips and review steps "
                                 "(finish the current test step first).")
    if scene_id is not None and not any(s["id"] == scene_id for s in d["script"]["scenes"]):
        raise HTTPException(404, "Scene not found")
    return d


@router.put("/api/projects/{slug}/scenes/{scene_id}")
def change_scene(slug: str, scene_id: int, body: SceneEdit):
    d = _editable(slug, scene_id)
    if body.narration_hi is not None and not body.narration_hi.strip() and body.beats is None:
        raise HTTPException(400, "The narration can't be empty - remove the scene instead")
    if body.beats is not None and not any(b.get("kind", "line") == "line" and str(b.get("text_hi") or "").strip()
                                          for b in body.beats):
        raise HTTPException(400, "A scene needs at least one spoken line - remove the scene instead")
    takes.require(slug, pipeline.remade_by_edit(d, scene_id, body.narration_hi, body.visual_en, body.redraw_images,
                                                body.beats, body.space), f"Change scene {scene_id}")
    pipeline.submit(slug, f"scene {scene_id}", pipeline.Call("edit_scene",
        slug, scene_id, body.narration_hi, body.visual_en, body.redraw_images, body.beats, body.space))
    return {"ok": True}


@router.delete("/api/projects/{slug}/scenes/{scene_id}")
def remove_scene(slug: str, scene_id: int):
    d = _editable(slug, scene_id)
    takes.require(slug, takes.scene_slots(next(s for s in d["script"]["scenes"] if s["id"] == scene_id)),
                  f"Remove scene {scene_id}")
    try:
        pipeline.delete_scene(slug, scene_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/api/projects/{slug}/scenes")
def new_scene(slug: str, body: NewScene):
    _editable(slug, body.after_id)
    text = body.narration_hi.strip() or " ".join(str(b.get("text_hi") or "") for b in body.beats or []).strip()
    if not text:
        raise HTTPException(400, "Write at least one spoken line for the new scene")
    sid = pipeline.add_scene(slug, body.after_id, text, body.visual_en, body.beats, body.space)
    pipeline.submit(slug, f"scene {sid}", pipeline.Call("fill_new_scene", slug, sid))
    return {"id": sid}


class TitlePreview(BaseModel):
    text: str = Field("", max_length=120)


@router.post("/api/projects/{slug}/title-card/preview")
def title_card_preview(slug: str, body: TitlePreview):
    d = _load(slug)
    sc = d.get("script") or {}
    title = body.text.strip() or sc.get("title_hi") or d["topic"]
    if not titlecard.available(title):
        raise HTTPException(409, "Hindi text can't be drawn on this computer - install FriBiDi: brew install fribidi")
    shots = storage.all_shots(d) if sc else []
    bg = next((storage.project_dir(slug) / s["image"].split("?")[0] for s in shots if s.get("image")), None)
    english = language.of_settings(d.get("settings")) == language.ENGLISH       # EN: no English line under an English title
    with frame.use(frame.of(d)):
        out = titlecard.preview(title, "" if english else sc.get("title_en", ""),
                                d["settings"].get("genre", ""), bg, storage.project_dir(slug) / "work")
    return {"url": f"/files/{slug}/work/{out.name}?v={int(time.time())}",
            "font": titlecard.style(d["settings"].get("genre", ""))["font_name"]}


@router.post("/api/projects/{slug}/assemble")
def assemble(slug: str, replace: bool = False):
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "clips", "review")
    _confirm_replace(d, replace)
    if pipeline.pending_images(slug):
        raise HTTPException(409, "Some shots have no image yet - wait for them or redraw the failed ones")
    pipeline.submit(slug, "assemble", pipeline.Call("assemble", slug, replace=replace))
    return {"ok": True}


class TitlesBody(BaseModel):
    target: str = Field("script", pattern="^(script|youtube)$")   # the Hindi title, or the YouTube upload title
    wish: str = Field("", max_length=500)                          # what you want in these titles, in your words


@router.post("/api/projects/{slug}/titles")
def new_titles(slug: str, body: TitlesBody):
    """Fresh title options (one light AI call, only on request). For YouTube they're also added to the kit's
    alternatives, so they stay on the page; nothing is changed until the creator picks one and saves."""
    from app.ai import llm
    from app.pipeline.jobs import _channel_brief
    from app.pipeline.publish import YT_TITLE_MAX, _cut
    d = _load(slug)
    if not d.get("script"):
        raise HTTPException(409, "This video has no script yet")
    yt = (d.get("final") or {}).get("youtube")
    if body.target == "youtube" and not yt:
        raise HTTPException(409, "The upload kit isn't ready yet")
    shown = [d["script"].get("title_hi", "")] + ([yt.get("title", ""), *(yt.get("title_options") or [])] if yt else [])
    costs.project.set(slug)
    costs.step.set("titles")
    try:
        titles = llm.title_ideas(d["script"], _channel_brief(d), (d.get("brief") or {}).get("promise", ""),
                                 [t for t in shown if t], max_chars=YT_TITLE_MAX if body.target == "youtube" else 70,
                                 wish=body.wish)
    except QuotaExhausted as e:
        raise HTTPException(429, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't write new titles right now: {str(e)[:150]}")
    if body.target == "youtube":
        new = [_cut(t["title_hi"], YT_TITLE_MAX) for t in titles]

        def fn(x):
            k = x["final"]["youtube"]
            k["title_options"] = list(dict.fromkeys([*new, *(k.get("title_options") or [])]))[:12]
        storage.update(slug, fn)
    storage.log(slug, f"New title options written ({body.target}): {len(titles)}")
    return {"titles": titles}


# ------------------------------------------------------------------ single dialogue lines (PE5.1)

class LineEdit(BaseModel):
    emotion: Optional[str] = Field(None, max_length=40)
    pace: Optional[float] = Field(None, ge=lines.PACE[0], le=lines.PACE[1])
    say: Optional[str] = Field(None, max_length=3000)
    new_take: bool = False


class LineTake(BaseModel):
    sha: Optional[str] = Field(None, pattern="^[0-9a-f]{64}$")


def _scene(d: dict, scene_id: int) -> dict:
    sc = next((s for s in (d.get("script") or {}).get("scenes", []) if s["id"] == scene_id), None)
    if not sc:
        raise HTTPException(404, "Scene not found")
    return sc


def _line(slug: str, scene_id: int, i: int) -> tuple:
    """The line, ready to be changed: the video is idle, voiced, and its voice-over is not locked or approved unasked."""
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "voice", "test_image", "images", "test_video", "clips", "review")
    rows = lines.view(slug, d, _scene(d, scene_id))
    row = next((r for r in rows if r["i"] == i), None)
    if not row:
        raise HTTPException(404, "That line is not in this scene")
    takes.require(slug, [takes.scene_voice(scene_id)], f"Change a line of scene {scene_id}")
    return d, row


def _mix(slug: str, scene_id: int, again: frozenset = frozenset()) -> None:
    pipeline.submit(slug, "voice", pipeline.Call("record_voice", slug, [scene_id], again=sorted(again)))


@router.get("/api/projects/{slug}/voice/scene/{scene_id}/lines")
def scene_lines(slug: str, scene_id: int):
    d = _load(slug)
    return {"lines": lines.view(slug, d, _scene(d, scene_id))}


@router.post("/api/projects/{slug}/voice/scene/{scene_id}/lines/{i}")
def change_line(slug: str, scene_id: int, i: int, body: LineEdit):
    """Emotion, pace or pronunciation of one line, or a new take of it. Other lines are reused at no cost."""
    d, row = _line(slug, scene_id, i)
    if body.emotion is not None and body.emotion not in ("", *row["emotions"]):
        raise HTTPException(400, "Unknown delivery")
    if body.new_take and row["approved"]:
        raise HTTPException(409, "This line has an approved take. Remove the approval to record it again.")

    def fn(x):
        sc = _scene(x, scene_id)
        sc["beats"] = sc.get("beats") or dialogue.beats_of(sc)          # an older scene gets its one narrator line
        if body.emotion is not None:
            sc["beats"][i]["emotion"] = body.emotion
    d = storage.update(slug, fn)
    lines.set_settings(slug, _scene(d, scene_id)["beats"][i], body.pace if body.pace is not None else row["pace"],
                       body.say if body.say is not None else row["say"])
    _mix(slug, scene_id, frozenset({i}) if body.new_take else frozenset())
    return {"ok": True}


@router.post("/api/projects/{slug}/voice/scene/{scene_id}/lines/{i}/use")
def use_line_take(slug: str, scene_id: int, i: int, body: LineTake):
    d, row = _line(slug, scene_id, i)
    src = lines.take_file(slug, row["key"], body.sha)
    if not src:
        raise HTTPException(409, "That take is no longer there - reload")
    with assets.writing(slug, [takes.scene_voice(scene_id)]):
        assets.put(src, lines.cache(slug, row["key"]))
        if row["approved"]:
            lines.approve(slug, row["key"], body.sha)          # the approval follows the take you chose
    _mix(slug, scene_id)
    return {"ok": True}


@router.post("/api/projects/{slug}/voice/scene/{scene_id}/lines/{i}/approve")
def approve_line_take(slug: str, scene_id: int, i: int, body: LineTake):
    """Approve a take (or, with no take, remove the approval). An approved take is used on every re-record."""
    d = _load(slug)
    _require_idle(d)
    row = next((r for r in lines.view(slug, d, _scene(d, scene_id)) if r["i"] == i), None)
    if not row:
        raise HTTPException(404, "That line is not in this scene")
    if body.sha and body.sha != row["current"]:
        _line(slug, scene_id, i)                               # it will change the voice-over: the usual checks
        src = lines.take_file(slug, row["key"], body.sha)
        if not src:
            raise HTTPException(409, "That take is no longer there - reload")
        with assets.writing(slug, [takes.scene_voice(scene_id)]):
            assets.put(src, lines.cache(slug, row["key"]))
        lines.approve(slug, row["key"], body.sha)
        _mix(slug, scene_id)
    else:
        lines.approve(slug, row["key"], body.sha)
    return {"ok": True}


# ------------------------------------------------------------------ does the voice match the captions? (PE5.3)

@router.get("/api/projects/{slug}/speech-check")
def speech_check_status(slug: str):
    return speech_check.view(_load(slug))


@router.post("/api/projects/{slug}/speech-check")
def run_speech_check(slug: str):
    """Listen to every line with the local model. Flags only; costs nothing."""
    d = _load(slug)
    _require_idle(d)
    ok, why = transcribe.available()
    if not ok:
        raise HTTPException(409, why)
    if not any(sc.get("audio") for sc in (d.get("script") or {}).get("scenes", [])):
        raise HTTPException(409, "Record the voice first")
    pipeline.submit(slug, "speech check", pipeline.Call("app.studio.speech_check:run_job", slug))
    return {"ok": True}


class SceneMusic(BaseModel):
    file: Optional[str] = Field(None, max_length=300)   # a file in assets/music, "none", or null = by mood / the usual


@router.patch("/api/projects/{slug}/scenes/{scene_id}/music")
def scene_music(slug: str, scene_id: int, body: SceneMusic):
    """The music of one scene. Takes effect when the video is put together again."""
    d = _load(slug)
    _require_idle(d)
    _scene(d, scene_id)
    if body.file not in (None, "none") and body.file not in {r["file"] for r in music.library()}:
        raise HTTPException(404, "No such music file")

    def fn(x):
        sc = _scene(x, scene_id)
        if body.file is None:
            sc.pop("music", None)
        else:
            sc["music"] = body.file
        if x.get("final"):
            x["final"]["stale"] = True
    storage.update(slug, fn)
    return {"ok": True}

