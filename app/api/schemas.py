"""Request bodies shared by several routers."""
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from app.core import config
from app.studio import genres
from app.studio import series


class ArtStyle(BaseModel):
    art_style: str = Field("", max_length=40)


class NewProject(BaseModel):
    topic: str = Field(min_length=3)
    channel_id: Optional[str] = None
    genre: str = genres.DEFAULT_GENRE
    art_style: str = Field("", max_length=40)  # picture style; "" = the genre's own look
    research: Optional[bool] = None  # None = genre default (facts: yes, fiction: no)
    duration_min: Optional[float] = Field(None, ge=0.5, le=series.MAX_TOTAL_MIN)  # over 30 min → made in parts   # not needed with script_text (measured from it)
    script_text: Optional[str] = Field(None, max_length=300_000)  # the creator's own finished script
    language_style: str = "conversational"
    language: Optional[str] = Field(None, pattern="^(hi|en)$")   # EN: None = the channel's, else from the style
    audience: str = ""
    notes: str = ""
    voice: str = config.DEFAULT_VOICE
    orientation: Optional[str] = Field(None, pattern="^(vertical|horizontal)$")   # None = the channel's, else Settings
    voices: Optional[str] = Field(None, pattern="^(narrator|characters)$")        # characters = no narrator
    look: Optional[str] = Field(None, pattern="^(cinematic|classic)$")            # None = the Settings default
    continue_from: Optional[str] = Field(None, max_length=80)  # the earlier episode this video continues
    still_seconds: Optional[float] = Field(None, ge=6, le=20)  # stills mode: seconds each picture stays on screen
    brief: Optional[dict] = None   # the Strategist's plan made on the New video page (kept, not made again)
    format: Optional[str] = Field(None, pattern="^micro_drama$")   # a vertical ~1 min character drama (studio/microdrama.py)
    story_mode: Optional[str] = None   # scripture | inspired | fiction | factual (None = from the genre / plan)
    disclaimer: Optional[bool] = None  # a disclaimer clip after the intro (None = the Settings default)
    autopilot: bool = False   # approve every step by itself (app/api/autopilot.py)
    approve_usd: Optional[float] = Field(None, ge=0, le=100000)   # your ceiling for this video; never filled in for you
    parts_mode: str = "episodes"   # over 15 min: "episodes" (each part its own video) | "one" (joined into one)
    character_ids: List[str] = Field(default_factory=list, max_length=6)   # from the channel's character library


class PlanRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=4000)
    genre: str = ""                 # "" = let BHIM choose
    duration_min: Optional[float] = Field(None, ge=0.5, le=120)
    notes: str = Field("", max_length=4000)
    channel_id: Optional[str] = None
    script_text: str = Field("", max_length=300_000)
    language: Optional[str] = Field(None, pattern="^(hi|en)$")   # EN: None = the channel's language


class ScriptEdit(BaseModel):
    title_hi: Optional[str] = None
    style_bible: Optional[str] = None
    characters: Optional[List[dict]] = None
    scenes: List[dict]


class Feedback(BaseModel):
    feedback: str = Field(min_length=2)
    scenes: List[int] = Field(default_factory=list, max_length=60)     # rewrite only these scenes (empty = the whole script)


class TalkClip(BaseModel):
    usd: float = Field(ge=0, description="The price that was shown; the clip is only bought at that price")


class TalkUse(BaseModel):
    use: bool


class NarratorClips(BaseModel):
    usd: float = Field(ge=0, description="The price that was shown; the clips are only bought at that price")
    which: Literal["all", "test"] = Field("all", description="all: every narrator piece not made yet; test: the first ~20 s")


class Rejection(BaseModel):
    feedback: str = ""
    prompt: Optional[str] = None  # the creator's own edited prompt (optional)


class Settings(BaseModel):
    voice: Optional[str] = None
    orientation: Optional[str] = Field(None, pattern="^(vertical|horizontal)$")   # only before any picture is drawn
    pronunciations: Optional[Dict[str, str]] = None
    burn_subtitles: Optional[bool] = None
    music_volume: Optional[float] = None
    genre: Optional[str] = None
    ambience_volume: Optional[float] = None  # background sounds level, 0 = off
    sfx_volume: Optional[float] = None       # sound effects level, 0 = off
    title_card: Optional[bool] = None        # cinematic title over the opening of the story
    title_card_text: Optional[str] = Field(None, max_length=120)  # "" = the script's Hindi title
    channel_id: Optional[str] = None
    still_seconds: Optional[float] = Field(None, ge=6, le=20)  # stills mode: seconds per picture (next images planned)
    story_mode: Optional[str] = None       # scripture | inspired | fiction | factual
    image_mode: Optional[str] = None       # economy (half price, later) | now (normal price, right away)
    disclaimer: Optional[bool] = None      # the disclaimer clip after the intro
    intro_mode: Optional[str] = None   # default | custom | channel | none
    outro_mode: Optional[str] = None   # default | custom | none | same_as_intro


class ShotEdit(BaseModel):
    image_prompt_en: Optional[str] = None
    motion_prompt_en: Optional[str] = None


class VoicePreview(BaseModel):
    voice: str
    text: str = "नमस्ते दोस्तों! आज हम एक बहुत ही दिलचस्प विषय के बारे में बात करेंगे।"
