"""Changing an approved project: characters and their voices, scenes, the title card, re-assembling."""
import time
from typing import List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.studio import dialogue
from app import pipeline
from app.studio import assets, storage, takes
from app.media import titlecard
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
        pipeline.submit(slug, "voice", lambda: pipeline.record_voice(slug, ids))
    return {"scenes": ids}


@router.post("/api/projects/{slug}/cast")
def recast(slug: str):
    d = _load(slug)
    _require_idle(d)
    pipeline.submit(slug, "casting", lambda: pipeline.cast_characters(slug, only_missing=False))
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
    pipeline.submit(slug, f"scene {scene_id}", lambda: pipeline.edit_scene(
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
    pipeline.submit(slug, f"scene {sid}", lambda: pipeline.fill_new_scene(slug, sid))
    return {"id": sid}


class TitlePreview(BaseModel):
    text: str = Field("", max_length=120)


@router.post("/api/projects/{slug}/title-card/preview")
def title_card_preview(slug: str, body: TitlePreview):
    d = _load(slug)
    if not titlecard.available():
        raise HTTPException(409, "Hindi text can't be drawn on this computer - install FriBiDi: brew install fribidi")
    sc = d.get("script") or {}
    shots = storage.all_shots(d) if sc else []
    bg = next((storage.project_dir(slug) / s["image"].split("?")[0] for s in shots if s.get("image")), None)
    out = titlecard.preview(body.text.strip() or sc.get("title_hi") or d["topic"], sc.get("title_en", ""),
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
    pipeline.submit(slug, "assemble", lambda: pipeline.assemble(slug, replace=replace))
    return {"ok": True}


class TitlesBody(BaseModel):
    target: str = Field("script", pattern="^(script|youtube)$")   # the Hindi title, or the YouTube upload title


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
                                 [t for t in shown if t], max_chars=YT_TITLE_MAX if body.target == "youtube" else 70)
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
