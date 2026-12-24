"""Background sounds: a catalogue the AI picks from for each scene.

Two free sources:
  • your library: any royalty-free audio in assets/sounds/ (sub-folders and file names become tags,
    e.g. assets/sounds/horror/creaky-door.mp3 → "horror creaky door")
  • built-in ambiences synthesised by FFmpeg (no download, no cost, no licence issues)
Built-ins are rendered once to assets/sounds/_builtin/ and looped to each scene's length.
"""
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.core.config import FFMPEG, ROOT
import hashlib
import subprocess

LIB_DIR = ROOT / "assets" / "sounds"
BUILTIN_DIR = LIB_DIR / "_builtin"
AUDIO_EXT = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac"}
LOOP_SECONDS = 30

PI2 = "2*PI"
# id → (description/tags for the AI, ffmpeg -filter_complex graph producing [out], 30 s)
BUILTIN: Dict[str, Tuple[str, str]] = {
    "wind": ("wind, gusts, outdoors, lonely, night, mountain, storm",
             f"anoisesrc=color=brown:amplitude=0.8:d={LOOP_SECONDS},bandpass=f=420:width_type=q:w=1.4,"
             f"tremolo=f=0.6:d=0.35,volume='0.04+0.96*pow(max(0\\,sin({PI2}*0.11*t)*0.7+sin({PI2}*0.047*t+1)*0.3),2)'"
             f":eval=frame[out]"),
    "rain": ("rain, rainy night, monsoon, calm or gloomy",
             f"aevalsrc='1.4*gt(random(0)\\,0.9975)*(random(1)-0.5)+0.5*gt(random(2)\\,0.9996)*sin({PI2}*900*t)"
             f"+0.012*(random(3)-0.5)':d={LOOP_SECONDS},highpass=f=900,lowpass=f=6500[out]"),
    "ocean_waves": ("ocean waves, sea shore, journey by sea, calm",
                    f"anoisesrc=color=brown:amplitude=0.8:d={LOOP_SECONDS},lowpass=f=1000,"
                    f"volume='0.15+0.85*pow(0.5+0.5*sin({PI2}*0.09*t),3)':eval=frame[out]"),
    "night_crickets": ("night crickets, insects, village or forest at night, calm or eerie",
                       f"aevalsrc='0.10*sin({PI2}*4400*t)*gt(sin({PI2}*28*t),0.3)*lt(mod(t,0.9),0.18)"
                       f"+0.07*sin({PI2}*4750*t)*gt(sin({PI2}*31*t),0.3)*lt(mod(t+0.4,1.3),0.15)':d={LOOP_SECONDS},"
                       f"highpass=f=2500[out]"),
    "fire_crackle": ("campfire, fire crackling, fireplace, torches, warm or dangerous",
                     f"aevalsrc='0.06*(random(0)-0.5)+0.9*gt(random(1),0.9993)*(random(2)-0.5)':d={LOOP_SECONDS},"
                     f"lowpass=f=3500,highpass=f=120[out]"),
    "city_hum": ("city, traffic hum, crowd murmur, urban, office",
                 f"anoisesrc=color=brown:amplitude=0.7:d={LOOP_SECONDS},lowpass=f=350,"
                 f"volume='0.7+0.3*sin({PI2}*0.05*t)':eval=frame[out]"),
    "dark_drone": ("dark ominous drone, horror, dread, evil presence, suspense",
                   f"aevalsrc='(0.22*sin({PI2}*55*t)+0.16*sin({PI2}*58.3*t)+0.10*sin({PI2}*82.4*t))"
                   f"*(0.65+0.35*sin({PI2}*0.06*t))':d={LOOP_SECONDS},lowpass=f=500,aecho=0.8:0.6:600:0.35[out]"),
    "heartbeat": ("heartbeat, fear, tension, chase, anxiety",
                  f"aevalsrc='0.9*sin({PI2}*48*t)*(exp(-22*mod(t,1))+0.7*gte(mod(t,1),0.28)*exp(-22*(mod(t,1)-0.28)))'"
                  f":d={LOOP_SECONDS},lowpass=f=160[out]"),
    "clock_tick": ("clock ticking, waiting, suspense, time running out, old house",
                   f"aevalsrc='0.5*sin({PI2}*2800*t)*exp(-180*mod(t,1))+0.35*sin({PI2}*2300*t)*exp(-180*mod(t+0.5,1))'"
                   f":d={LOOP_SECONDS},highpass=f=800[out]"),
    "tension_pulse": ("tension pulse, thriller, investigation, danger approaching",
                      f"aevalsrc='0.55*sin({PI2}*65*t)*exp(-7*mod(t,0.625))+0.08*sin({PI2}*130*t)':d={LOOP_SECONDS},"
                      f"lowpass=f=300[out]"),
    "temple_bells": ("temple bells, devotional, puja, sacred, morning",
                     f"aevalsrc='0.28*sin({PI2}*880*t)*exp(-2.2*mod(t,4))+0.18*sin({PI2}*1320*t)*exp(-3*mod(t,4))"
                     f"+0.14*sin({PI2}*660*t)*exp(-2*mod(t+2,4))':d={LOOP_SECONDS},aecho=0.8:0.7:400:0.3[out]"),
    "om_drone": ("om chant drone, meditation, divine, spiritual, sacred calm",
                 f"aevalsrc='(0.2*sin({PI2}*136.1*t)+0.1*sin({PI2}*272.2*t)+0.06*sin({PI2}*408.3*t))"
                 f"*(0.8+0.2*sin({PI2}*0.1*t))':d={LOOP_SECONDS},lowpass=f=1200[out]"),
    "pad_warm": ("warm hopeful pad, happy, peaceful, uplifting, love, resolution",
                 f"aevalsrc='(0.07*sin({PI2}*261.6*t)+0.06*sin({PI2}*329.6*t)+0.06*sin({PI2}*392*t)+0.05*sin({PI2}*130.8*t))"
                 f"*(0.75+0.25*sin({PI2}*0.12*t))':d={LOOP_SECONDS},lowpass=f=1800,aecho=0.8:0.6:300:0.25[out]"),
    "pad_tense": ("tense dissonant pad, mystery, uneasy, something is wrong",
                  f"aevalsrc='(0.08*sin({PI2}*220*t)+0.07*sin({PI2}*233.1*t)+0.06*sin({PI2}*110*t))"
                  f"*(0.6+0.4*sin({PI2}*0.5*t))':d={LOOP_SECONDS},lowpass=f=1400[out]"),
    "pad_magic": ("magical shimmer, fantasy, wonder, spell, fairy, dreamy",
                  f"aevalsrc='(0.05*sin({PI2}*523.3*t)+0.045*sin({PI2}*659.3*t)+0.04*sin({PI2}*784*t)"
                  f"+0.03*sin({PI2}*1046.5*t)*(0.5+0.5*sin({PI2}*5*t)))*(0.7+0.3*sin({PI2}*0.15*t))'"
                  f":d={LOOP_SECONDS},aecho=0.8:0.7:500|900:0.35|0.25[out]"),
    "space_hum": ("spaceship hum, space, sci-fi, machines, futuristic",
                  f"aevalsrc='0.14*sin({PI2}*60*t)+0.05*sin({PI2}*120*t)+0.025*sin({PI2}*3000*t)*(0.5+0.5*sin({PI2}*0.3*t))'"
                  f":d={LOOP_SECONDS},lowpass=f=3500[out]"),
    "playful_pluck": ("playful plucks, comedy, kids, cheerful, cartoon, fun",
                      f"aevalsrc='0.22*sin({PI2}*392*pow(2,(2*mod(floor(t*4),5)+gte(mod(floor(t*4),5),3))/12)*t)"
                      f"*exp(-11*mod(t,0.25))+0.12*sin({PI2}*196*t)*exp(-6*mod(t,1))':d={LOOP_SECONDS},"
                      f"lowpass=f=4000[out]"),
}


def _tags(path: Path) -> str:
    rel = path.relative_to(LIB_DIR).with_suffix("")
    return re.sub(r"[_\-./\\]+", " ", str(rel)).strip()


def library() -> List[dict]:
    if not LIB_DIR.exists():
        return []
    return [{"id": f"lib:{p.relative_to(LIB_DIR).as_posix()}", "tags": _tags(p), "source": "library"}
            for p in sorted(LIB_DIR.rglob("*"))
            if p.is_file() and p.suffix.lower() in AUDIO_EXT and BUILTIN_DIR not in p.parents]


def catalog() -> List[dict]:
    """Everything the AI can choose from. Your library files come first."""
    return library() + [{"id": f"builtin:{k}", "tags": v[0], "source": "built-in"} for k, v in BUILTIN.items()]


def _render_builtin(name: str) -> Path:
    recipe = hashlib.sha1(BUILTIN[name][1].encode(), usedforsecurity=False).hexdigest()[:8]
    out = BUILTIN_DIR / f"{name}-{recipe}.wav"
    if out.exists():
        return out
    BUILTIN_DIR.mkdir(parents=True, exist_ok=True)
    graph = BUILTIN[name][1]
    p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-filter_complex",
                        f"{graph.replace('[out]', '')},aformat=sample_rates=48000:channel_layouts=stereo,"
                        f"afade=t=in:d=0.5,afade=t=out:st={LOOP_SECONDS - 0.5}:d=0.5,loudnorm=I=-20:TP=-3[out]",
                        "-map", "[out]", "-t", str(LOOP_SECONDS), str(out)], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"Could not render built-in sound {name}: {p.stderr[-400:]}")
    return out


def resolve(sound_id: str) -> Optional[Path]:
    """Sound id → audio file (renders built-ins on first use). None if it doesn't exist any more."""
    if sound_id.startswith("builtin:"):
        name = sound_id.split(":", 1)[1]
        return _render_builtin(name) if name in BUILTIN else None
    if sound_id.startswith("lib:"):
        p = (LIB_DIR / sound_id.split(":", 1)[1]).resolve()
        return p if p.exists() and LIB_DIR.resolve() in p.parents else None
    return None


def areas() -> dict:
    """Where your own audio lives: background sounds (ambience), background music, sound effects."""
    from app.core.config import MUSIC_DIR
    from app.media import sfx
    return {"ambience": LIB_DIR, "music": MUSIC_DIR, "sfx": sfx.LIB}
