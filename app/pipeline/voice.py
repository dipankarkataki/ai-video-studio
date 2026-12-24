"""Step 3 - casting character voices and recording narration, dialogue and sound effects."""
import re
import json
import shutil
import time
from pathlib import Path
from typing import List, Optional

from app.core import language
from app.core.errors import GenerationBlocked
from app.studio import assets, takes
from app.studio import dialogue
from app.ai import gemini
from app.studio import genres
from app.media import ffmpeg as media
from app.studio import series
from app.media import sfx
from app.studio import lines
from app.studio import storage
from app.core.config import GEMINI_FAST_MODEL, GEMINI_TTS_MODEL, ROOT
from app.pipeline.jobs import _log, _p, _progress


def cast_characters(slug: str, only_missing: bool = True) -> None:
    """AI casting: a voice for every speaking character (gender, age, personality, genre mood)."""
    d = storage.load(slug)
    known = series.known_voices(d)  # characters cast in earlier parts keep their voice
    if known and only_missing:
        def keep(x):
            for c in x["script"].get("characters", []):
                if not c.get("voice") and known.get(c["id"]):
                    c["voice"], c["voice_why"] = known[c["id"]], "same voice as in the earlier parts"
        d = storage.update(slug, keep)
    try:
        picks = dialogue.cast(d["script"], d["settings"].get("genre", ""), d["settings"].get("voice") or "Kore",
                              only_missing)
    except Exception as e:  # noqa: BLE001 - characters then speak in the narrator's voice
        _log(slug, f"Voice casting failed ({str(e)[:120]}) - characters use the narrator's voice for now")
        return
    if not picks:
        return

    def fn(x):
        for c in x["script"].get("characters", []):
            if c["id"] in picks:
                c["voice"], c["voice_why"] = picks[c["id"]]["voice"], picks[c["id"]]["why"]
    d = storage.update(slug, fn)
    series.remember_voices(d, {c["id"]: c["voice"] for c in d["script"].get("characters", []) if c.get("voice")})
    _log(slug, "Voices cast: " + ", ".join(f"{k} → {v['voice']}" for k, v in picks.items()))


def _speed(d: dict) -> float:
    from app.studio import prefs
    return float(prefs.for_video(d, "NARRATION_SPEED") or 1.0)


_PLAIN = set("sound sounds soft heavy deep loud slow quiet gentle subtle sharp low high with from into onto over".split())


def _closest(wanted: str, library: list) -> Optional[dict]:
    """A free last resort for an effect the search didn't find: a sound you already have that shares at least two
    telling words with it. One shared word is not enough - a wrong sound is worse than none."""
    def words(text: str) -> set:
        return {w for w in re.findall(r"[a-z]{4,}", str(text).lower()) if w not in _PLAIN}
    want = words(wanted)
    best = max(library, key=lambda i: len(want & words(i["desc"])), default=None)
    if not best or len(want & words(best["desc"])) < 2:
        return None
    return {"path": str(best["file"]), "licence": best.get("licence", ""), "source": best.get("source", ""),
            "title": best["desc"], "credit": best.get("credit", ""), "similar": True, "heard": best["desc"]}


def _resolve_sfx(slug: str, scene_ids: List[int]) -> None:
    """Find every sound effect these scenes need (your library → free online libraries, checked by listening)."""
    d = storage.load(slug)
    need = []
    for sc in d["script"]["scenes"]:
        if sc["id"] not in scene_ids:
            continue
        for b in sc.get("beats") or []:
            r = b.get("resolved") or {}
            if b["kind"] == "sfx" and not (r.get("path") and Path(r["path"]).exists()):
                need.append(b["sound_en"])
    if not need:
        return
    found = sfx.resolve_many(need, log=lambda m: _log(slug, m))
    lost = [k for k, v in found.items() if not v]
    if lost:
        have = sfx.library()
        found.update({k: got for k in lost if (got := _closest(k, have))})

    def fn(x):
        for sc in x["script"]["scenes"]:
            for b in sc.get("beats") or []:
                if b["kind"] == "sfx" and b["sound_en"].strip() in found:
                    b["resolved"] = found[b["sound_en"].strip()] or {"missing": True}
    storage.update(slug, fn)
    ok = sum(1 for v in found.values() if v)
    _log(slug, f"Sound effects: {ok}/{len(found)} found")


def _line_cache(slug: str, text: str, voice: str) -> Path:
    """Where the raw recording of exactly this text in this voice is kept (audio/lines/<hash>.wav)."""
    return lines.cache(slug, lines.key(voice, text))


SHARED_LINES = ROOT / "workspace" / "voice-memory"


def _shared_line(text: str, voice: str) -> Path:
    return SHARED_LINES / f"{lines.key(voice, text)}.wav"


def _tts(slug: str, text: str, voice: str, out: Path, fresh: bool) -> bool:
    """Text → speech, reusing an earlier recording of the very same line and voice unless `fresh` is asked for.
    Editing one line of a scene, recasting one character or adding a scene then only pays for the lines that
    changed. An explicit "re-record" passes fresh=True and gets new takes. A take you approved is always used.
    Returns True when a new recording was made (and so should be listened to)."""
    cached = _line_cache(slug, text, voice)
    k = lines.key(voice, text)
    approved = lines.take_file(slug, k, (storage.load(slug).get("line_takes") or {}).get(k))
    if approved:
        assets.put(approved, cached)
        assets.put(cached, out)
        return False
    if not fresh and cached.exists() and cached.stat().st_size > 1000:
        assets.put(cached, out)
        return False
    shared = _shared_line(text, voice)           # the same line in the same voice from any earlier video
    if not fresh and shared.exists() and shared.stat().st_size > 1000:
        assets.put(shared, out)
        assets.put(shared, cached)
        assets.reused("voice", cached, "voice memory", text, GEMINI_TTS_MODEL)
        from app.ai import picture_memory
        picture_memory.count_saving(0.005, "voice line")
        return False
    else:
        try:
            with assets.about(file=cached):          # the take that stays is the cached line
                gemini.tts(text, voice, out)
        except GenerationBlocked:    # no audio came back: once more, the same words without the delivery tag
            with assets.about(file=cached):
                gemini.tts(re.sub(r"^\[[^\]]*\]\s*", "", text), voice, out)
            _log(slug, "A voice line was recorded on the second try, without its delivery tag")
        shared.parent.mkdir(parents=True, exist_ok=True)
        assets.put(out, shared, aside=True)  # whole; an earlier recording of these words is set aside
    assets.put(out, cached)
    return True


def _record_beats(slug: str, d: dict, sc: dict, wav: Path, g: dict, fixes: dict, fresh: bool = False,
                  again: frozenset = frozenset()) -> dict:
    """Narrator and character lines (each in their own voice and delivery) on one timeline, plus the sound
    effects track. Returns the fields to store on the scene."""
    work = _p(slug) / "work" / f"beats-{sc['id']:03}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    speech, effects, timeline, spoken_all, keys = [], [], [], [], []
    made: set = set()          # beats recorded just now: only these are worth listening to
    t, prev, held = 0.0, None, False
    for i, b in enumerate(sc["beats"]):
        if b["kind"] == "line":
            if prev is not None and not held:
                t += dialogue.GAP_SAME if prev == b["speaker"] else dialogue.GAP_CHANGE
            spoken = lines.texts(d, b)[0]
            seg = work / f"l{i:02}.wav"
            line_text, line_voice = lines.sent(d, b) if b.get("emotion") else spoken, dialogue.voice_for(d, b["speaker"])
            with assets.about(scene=sc["id"], purpose=f"voice line {i + 1} ({b['speaker']})"):
                if _tts(slug, line_text, line_voice, seg, fresh or i in again):
                    made.add(i)
            keys.append(_line_cache(slug, line_text, line_voice))
            media.change_tempo(seg, g["tempo"] * lines.settings(d, b)["pace"] * _speed(d))
            if b["speaker"] != dialogue.NARRATOR and dialogue.reverb(sc):  # characters sound inside the scene
                media.apply_filter(seg, dialogue.reverb(sc) + ",apad=pad_dur=0.4")
            dur = media.duration(seg)
            speech.append((seg, t, 1.0))
            timeline.append({"i": i, "kind": "line", "speaker": b["speaker"], "start": round(t, 3),
                             "end": round(t + dur, 3), "text_hi": b["text_hi"]})
            spoken_all.append(spoken)
            t += dur
            prev, held = b["speaker"], False
        else:
            r = b.get("resolved") or {}
            if not (r.get("path") and Path(r["path"]).exists()):
                continue  # not found - skipped (logged when searching)
            sdur = media.duration(Path(r["path"]))
            start = t + (0.05 if prev is not None else 0.0)
            effects.append((Path(r["path"]), start, float(b.get("volume") or 0.7)))
            timeline.append({"i": i, "kind": "sfx", "sound_en": b["sound_en"], "start": round(start, 3),
                             "end": round(start + sdur, 3)})
            if b.get("pause"):
                t = start + float(b["pause"])
                held = True
    if not speech:
        raise RuntimeError(f"Scene {sc['id']} has no spoken lines")
    # the TTS model sometimes SAYS a delivery tag ("excited…") instead of performing it: listen and redo those
    tagged = [(k, e) for k, e in enumerate(timeline)
              if e["kind"] == "line" and sc["beats"][e["i"]].get("emotion") and e["i"] in made]
    if tagged:
        bad = _spoken_tags(slug, [(speech[[x for x, y in enumerate(timeline) if y["kind"] == "line"].index(k)][0],
                                   sc["beats"][e["i"]]["emotion"]) for k, e in tagged])
        if bad:
            for j in bad:  # never reuse a take where the tag was read out
                take = keys[[x for x, y in enumerate(timeline) if y["kind"] == "line"].index(tagged[j][0])]
                assets.rejected(take, by="studio: the delivery tag was read aloud")
                assets.discard(take)
                untagged = take.stem          # remembered, so this line is not paid for with the tag again
                storage.update(slug, lambda x, k=untagged: x.__setitem__("line_untagged", sorted({*x.get("line_untagged", []), k})))
            plain = frozenset(tagged[j][1]["i"] for j in bad)          # the others just recorded are reused
            return _record_beats(slug, storage.load(slug), _without_tags(sc, sorted(plain)), wav, g, fixes, False, again & plain)
    # effects: level-matched (your files and downloads differ a lot), then the beat's volume
    for j, (p, start, vol) in enumerate(effects):
        norm = work / f"fx{j:02}.wav"
        media.run(["-i", str(p), "-af", "loudnorm=I=-24:TP=-4:LRA=11,aresample=48000", "-ac", "2", str(norm)])
        effects[j] = (norm, start, vol)
    last_fx = max((e["end"] for e in timeline if e["kind"] == "sfx"), default=0.0)
    total = max(t, min(last_fx, t + 2.0))  # let a final effect ring out a little
    media.mix_at(speech, wav, total)
    fx_path = None
    if effects:
        fx_path = wav.with_name(wav.stem + "-sfx.wav")
        media.mix_at(effects, fx_path, total)
    shutil.rmtree(work, ignore_errors=True)
    return {"_lines": keys, "audio_duration": round(total, 3), "spoken_text": " ".join(spoken_all), "timeline": timeline,
            "sfx_audio": f"audio/{fx_path.name}" if fx_path else None}


def _spoken_tags(slug: str, items: List[tuple]) -> List[int]:
    """Listen to lines recorded with a delivery tag; return the indexes where the tag word was SPOKEN."""
    from google.genai import types
    parts = []
    for k, (seg, tag) in enumerate(items):
        parts += [f"Clip {k} (direction given: {tag}):", types.Part.from_bytes(data=Path(seg).read_bytes(), mime_type="audio/wav")]
    schema = {"type": "object", "properties": {"spoken_direction_clips": {"type": "array", "items": {"type": "integer"}}},
              "required": ["spoken_direction_clips"]}
    try:
        r = gemini._retry(lambda: gemini.client().models.generate_content(
            model=GEMINI_FAST_MODEL,   # a yes/no listening check: the fast model is plenty
            contents=[*parts, language.pick(
                "These are Hindi voice lines. Each was given an English acting direction that must be "
                "PERFORMED, never pronounced. List the clips where the speaker actually SAYS the direction "
                "word (or any English word like it) aloud.",
                "These are English voice lines. Each was given an acting direction (in brackets) that must be "
                "PERFORMED, never pronounced. List the clips where the speaker actually SAYS the direction word "
                "aloud as part of the line.")],
            config=types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=schema)))
        bad = [k for k in json.loads(r.text).get("spoken_direction_clips", []) if 0 <= k < len(items)]
    except Exception:  # noqa: BLE001 - can't check → keep the take
        return []
    if bad:
        _log(slug, f"Delivery tag spoken aloud in {len(bad)} line(s) - re-recorded without the tag")
    return bad


def _without_tags(sc: dict, beat_idx: List[int]) -> dict:
    sc = json.loads(json.dumps(sc))
    for i in beat_idx:
        sc["beats"][i]["emotion"] = ""
    return sc


def _record_scene(slug: str, d: dict, sc: dict, voice: str, g: dict, fixes: dict, fresh: bool,
                  again: frozenset = frozenset()) -> None:
    """One scene. It is mixed aside and only then put in place, so a kill leaves the earlier recording whole; its
    timing is written down first, so a kill between the two is repaired at startup."""
    wav = _p(slug) / "audio" / f"scene-{sc['id']:03}.wav"
    wav.parent.mkdir(exist_ok=True)
    effects = wav.with_name(wav.stem + "-sfx.wav")
    if sc.get("audio"):
        takes.note_voice(slug, sc, sc.get("voice") or voice)   # its timing and words, so it can be used again
    mixing = _p(slug) / "work" / f"mix-{sc['id']:03}"
    shutil.rmtree(mixing, ignore_errors=True)
    mixing.mkdir(parents=True)
    mixed = mixing / wav.name
    if sc.get("beats"):
        fields = _record_beats(slug, d, sc, mixed, g, fixes, fresh, again)
    else:
        spoken = media.apply_pronunciations(sc["narration_hi"], fixes)
        _tts(slug, spoken, voice, mixed, fresh)
        media.change_tempo(mixed, g["tempo"] * _speed(d))  # genre pacing and your narration speed
        fields = {"audio_duration": round(media.duration(mixed), 3), "spoken_text": spoken, "timeline": None,
                  "sfx_audio": None, "_lines": [_line_cache(slug, spoken, voice)]}
    lines = [assets._sha(p) for p in fields.pop("_lines", []) if p.is_file()]
    mixed_effects = mixing / effects.name
    takes.note_mix(slug, sc["id"], mixed, mixed_effects if fields.get("sfx_audio") else None, fields, voice, lines)
    assets.put(mixed, wav)
    if fields.get("sfx_audio"):
        assets.put(mixed_effects, effects)
    else:
        assets.discard(effects)

    def fn(data):
        s = next(x for x in data["script"]["scenes"] if x["id"] == sc["id"])
        s.update(audio=f"audio/{wav.name}", audio_v=int(time.time()), voice=voice, **fields,
                 scene_duration=round(fields["audio_duration"] + g["pause"], 3))
    storage.update(slug, fn)
    shutil.rmtree(mixing, ignore_errors=True)


def record_voice(slug: str, scene_ids: Optional[List[int]] = None, fresh: bool = False,
                 again: frozenset = frozenset()) -> None:
    """Record the voice of all scenes (or `scene_ids`). Unchanged lines reuse their recording unless `fresh`, or unless
    their beat number is in `again` (a new take of single lines)."""
    again = frozenset(again)          # a queued step stores it as a list
    d = storage.load(slug)
    voice = d["settings"].get("voice") or "Kore"
    fixes = d["settings"].get("pronunciations") or {}
    g = genres.get(d["settings"].get("genre"))
    ids = [sc["id"] for sc in d["script"]["scenes"] if scene_ids is None or sc["id"] in scene_ids]
    held = assets.locks(slug)
    locked = [i for i in ids if takes.scene_voice(i) in held]
    if locked:                              # a locked voice-over is never recorded again
        _log(slug, f"Voice-over of scene(s) {', '.join(map(str, locked))} is locked - left as it is")
        ids = [i for i in ids if i not in locked]
    if any(sc.get("beats") for sc in d["script"]["scenes"]):
        _progress(slug, 0, max(1, len(ids)), "Casting character voices and finding sound effects…")
        cast_characters(slug)
        _resolve_sfx(slug, ids)
        d = storage.load(slug)
    scenes = [sc for sc in d["script"]["scenes"] if sc["id"] in ids]
    for i, sc in enumerate(scenes):
        _progress(slug, i, len(scenes), f"Recording {language.name()} voice-over: scene {sc['id']} ({i + 1}/{len(scenes)})")
        with assets.writing(slug, [takes.scene_voice(sc["id"])]):       # one recording of a scene at a time
            _record_scene(slug, d, sc, voice, g, fixes, fresh, again)
    if scene_ids is not None:
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    _log(slug, f"Voice-over recorded ({voice}): " + (f"scenes {scene_ids}" if scene_ids else "all scenes"))
