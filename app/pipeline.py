"""Background pipeline with approval gates.

research → script → voice → TEST IMAGE → images → TEST VIDEO → clips → review → done

Each project gets a single-worker queue so steps never collide, and every step saves progress
to project.json (and PROGRESS.md), so a crash, restart or quota stop never loses finished work.
Rejected images/videos are deleted as soon as they are rejected; after the final video is
approved, all intermediate files are deleted."""
import json
import math
import shutil
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import branding, channels, dialogue, gemini, genres, llm, media, series, sfx, sounds, storage, titlecard
from .config import (IMAGE_CONCURRENCY, MUSIC_DIR, SCENE_TAIL_PAD, STILLS_MODE, VEO_CONCURRENCY, VEO_DURATIONS,
                     VEO_MAX_SECONDS, VEO_PRICE_PER_SECOND, VEO_USE_LAST_FRAME)
from .config import GEMINI_TEXT_MODEL
from .errors import GenerationBlocked, QuotaExhausted

_queues: Dict[str, ThreadPoolExecutor] = {}


def _queue(slug: str) -> ThreadPoolExecutor:
    if slug not in _queues:
        _queues[slug] = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"job-{slug}")
    return _queues[slug]


def _set_job(slug: str, **kw) -> None:
    def fn(d):
        job = d.setdefault("job", {})
        job.update(kw)
        job["updated_at"] = time.time()
    storage.update(slug, fn)


def _progress(slug: str, done: int, total: int, message: str) -> None:
    _set_job(slug, message=message, done=done, total=total)


def _log(slug: str, event: str) -> None:
    storage.log(slug, event)


def submit(slug: str, name: str, fn: Callable[[], None]) -> None:
    storage.update(slug, lambda d: d.setdefault("queue", []).append(name))

    def wrapper():
        def start(d):
            q = d.get("queue", [])
            if name in q:
                q.remove(name)
        storage.update(slug, start)
        _set_job(slug, name=name, state="running", message="Starting…", done=0, total=0, error=None, warnings=None)
        try:
            fn()
            _set_job(slug, state="done", message="Finished")
        except QuotaExhausted as e:
            _set_job(slug, state="paused", message=f"{e} - paused here. Click Resume when quota is available.",
                     error=None)
            _log(slug, f"PAUSED during '{name}': {e.provider} quota/rate limit. No other provider can produce "
                       f"this output at the same quality, so no substitution was made.")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            _set_job(slug, state="error", message=str(e)[:600], error=traceback.format_exc()[-3000:])
            _log(slug, f"FAILED during '{name}': {str(e)[:200]}")

    _queue(slug).submit(wrapper)


def _channel_brief(d: dict) -> str:
    return channels.brief(channels.get((d.get("settings") or {}).get("channel_id")))


def _p(slug: str) -> Path:
    return storage.project_dir(slug)


def approve(slug: str, key: str, note: str = "") -> None:
    def fn(d):
        d.setdefault("approvals", {})[key] = {"status": "approved", "at": time.time(), "note": note}
        d.setdefault("log", []).append({"at": time.time(), "event": f"USER APPROVED: {key.replace('_', ' ')} {note}".strip()})
    storage.update(slug, fn)


def set_stage(slug: str, stage: str) -> None:
    storage.update(slug, lambda d: d.__setitem__("stage", stage))


def delete_rejected(slug: str, rel_path: Optional[str], what: str) -> None:
    """Delete a rejected file right away and record it."""
    if not rel_path:
        return
    f = _p(slug) / rel_path.split("?")[0]
    if f.exists():
        f.unlink()
        _log(slug, f"Rejected {what} deleted: {f.relative_to(_p(slug))}")


# ======================================================================= 1. research

def run_research(slug: str, feedback: str = "") -> None:
    d = storage.load(slug)
    s = d["settings"]
    _progress(slug, 0, 2, "Gemini is researching the topic on the web…" if not feedback
              else "Gemini is doing the extra research you asked for…")
    brief = llm.research(d["topic"], s["duration_min"], s.get("audience", ""),
                         (s.get("notes", "") + "\n" + _channel_brief(d)).strip(),
                         previous=d.get("research") if feedback else None, feedback=feedback)
    if storage.load(slug).get("research_skip"):  # the creator skipped research while it was running
        _log(slug, "Research result discarded - the creator skipped research")
        return
    _progress(slug, 1, 2, "Saving sources and notes…")
    _write_research_files(slug, brief)

    def fn(data):
        data["research"] = brief
        data["stage"] = "research"
    storage.update(slug, fn)
    bad = [x["id"] for x in brief["sources"] if not x.get("seen_in_search")]
    _log(slug, f"Research {'revised' if feedback else 'completed'}: {len(brief['facts'])} facts, "
               f"{len(brief['sources'])} sources ({brief['search_result_count']} search results)"
         + (f"; sources NOT found in search results (check them): {', '.join(bad)}" if bad else "")
         + ("" if brief["sufficient"] else "; Gemini says evidence is NOT sufficient"))


def _write_research_files(slug: str, b: dict) -> None:
    today = time.strftime("%Y-%m-%d")
    src = ["# Sources", "", f"Accessed: {today}", ""]
    for s in b["sources"]:
        src += [f"## {s['id']}. {s['title']}",
                f"- Publisher/author: {s['publisher']}", f"- Date: {s['date'] or 'unknown'}",
                f"- URL: {s['url']}", f"- Supports: {s['supports']}",
                f"- Found in actual search results: {'yes' if s.get('seen_in_search') else 'NO - verify manually'}", ""]
    (_p(slug) / "research" / "sources.md").write_text("\n".join(src), encoding="utf-8")
    notes = ["# Research notes", "", b["summary_md"], "", "## Facts", ""]
    notes += [f"- **{f['id']}** ({f['status'].replace('_', ' ')}; {', '.join(f['source_ids'])}): {f['claim']}"
              for f in b["facts"]]
    for title, key in [("Caveats", "caveats"), ("Conflicting evidence", "conflicts"),
                       ("Could not be verified", "unverified")]:
        notes += ["", f"## {title}", ""] + [f"- {x}" for x in b[key]] + ([] if b[key] else ["- none"])
    notes += ["", "## Note to creator", "", b["note_to_user"],
              "", f"Evidence sufficient for the script: {'yes' if b['sufficient'] else 'NO'}", ""]
    (_p(slug) / "research" / "research-notes.md").write_text("\n".join(notes), encoding="utf-8")


# ======================================================================= 2. script

def write_script(slug: str, feedback: str = "") -> None:
    d = storage.load(slug)
    s = d["settings"]
    source = _p(slug) / "script" / "source-script.md"
    if source.exists():  # the creator's own script: keep their words, add the production layer
        _progress(slug, 0, 1, "Reading your script…")
        script = llm.adapt_script(source.read_text(encoding="utf-8"), s["language_style"], genre=s.get("genre", ""),
                                  notes=s.get("notes", ""), channel_brief=_channel_brief(d), feedback=feedback,
                                  on_progress=lambda m: _progress(slug, 0, 1, m))
        chk = script.get("source_check") or {}
        _log(slug, f"Your script adapted: {chk.get('words_kept', 0):.1%} of your words kept"
                   + (f"; parts narrated exactly as written: {[c['part'] for c in chk.get('parts', []) if c['fallback']]}"
                      if any(c["fallback"] for c in chk.get("parts", [])) else ""))
    else:
        _progress(slug, 0, 1, "Gemini is writing the Hindi script…" if not feedback else "Gemini is revising the script…")
        research = None if (d.get("research") or {}).get("skipped") else d.get("research")
        script = llm.generate_script(
            topic=d["topic"], duration_min=s["duration_min"], language_style=s["language_style"],
            audience=s.get("audience", ""), research_brief=research, notes=s.get("notes", ""),
            previous=_script_for_llm(d.get("script")) if feedback else None, feedback=feedback,
            genre=s.get("genre", ""), channel_brief=_channel_brief(d),
        )
    script = series.inherit_script(d, script)  # a later part of a long video: same look, same characters
    char_ids = [c["id"] for c in script.get("characters", [])]
    g = genres.get(s.get("genre"))
    for i, sc in enumerate(script["scenes"], 1):
        sc["id"] = i
        sc["beats"] = dialogue.clean(sc.get("beats"), char_ids)
        sc["space"] = sc.get("space") if sc.get("space") in dialogue.SPACES else "none"
        if not sc["beats"]:  # a model that ignored the format → plain narration
            sc["beats"] = [{"kind": "line", "speaker": dialogue.NARRATOR, "text_hi": sc.get("narration_hi", ""), "emotion": ""}]
        dialogue.sync(sc, g["wpm"])
    script["scenes"] = [sc for sc in script["scenes"] if sc.get("narration_hi")]

    version = d.get("script_version", 0) + 1
    if feedback and d.get("script_version"):  # the previous draft was rejected → delete it
        delete_rejected(slug, f"script/script-draft-{d['script_version']:02}.md", f"script draft v{d['script_version']}")
    draft = _p(slug) / "script" / f"script-draft-{version:02}.md"
    draft.write_text(script_markdown(script, d.get("research")), encoding="utf-8")

    def fn(data):
        data["script"] = script
        data["script_version"] = version
        data["stage"] = "script"
        data.setdefault("log", []).append({"at": time.time(), "event": f"Script draft v{version} written"
                                           + (f" (feedback: {feedback[:150]})" if feedback else "")})
    storage.update(slug, fn)


def _script_for_llm(script: dict) -> dict:
    if not script:
        return {}
    keep = {k: script[k] for k in ("title_hi", "title_en", "slug_en", "style_bible") if k in script}
    keep["characters"] = [{k: c.get(k) for k in ("id", "name", "description_en", "gender", "age", "personality")}
                          for c in script.get("characters", [])]
    keep["scenes"] = [{**{k: sc.get(k) for k in ("visual_en", "characters", "est_seconds", "fact_ids")},
                       "beats": [{k: v for k, v in b.items() if k != "resolved"} for b in dialogue.beats_of(sc)]}
                      for sc in script["scenes"]]
    return keep


def script_markdown(script: dict, research: Optional[dict]) -> str:
    facts = {f["id"]: f for f in (research or {}).get("facts", [])}
    names = {c["id"]: c["name"] for c in script.get("characters", [])}
    total = sum(sc.get("est_seconds") or 0 for sc in script["scenes"])
    out = [f"# {script['title_hi']}", "", f"_{script['title_en']}_", "",
           f"**Estimated runtime:** {total / 60:.1f} min ({total:.0f}s)", "",
           f"**Visual style:** {script['style_bible']}", ""]
    t = 0.0
    for sc in script["scenes"]:
        est = sc.get("est_seconds") or 0
        out += [f"## दृश्य {sc['id']}  ({int(t // 60)}:{int(t % 60):02} · ~{est:.0f}s)", "",
                dialogue.transcript(sc, names), "",
                f"> Visual: {sc['visual_en']}", ""]
        if sc.get("fact_ids"):
            out += ["Sources: " + "; ".join(f"{fid} ({', '.join(facts[fid]['source_ids'])})" if fid in facts else fid
                                           for fid in sc["fact_ids"]), ""]
        t += est
    return "\n".join(out)


# ======================================================================= 3. voice (recorded first: it sets the timing)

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

    def fn(x):
        for sc in x["script"]["scenes"]:
            for b in sc.get("beats") or []:
                if b["kind"] == "sfx" and b["sound_en"].strip() in found:
                    b["resolved"] = found[b["sound_en"].strip()] or {"missing": True}
    storage.update(slug, fn)
    ok = sum(1 for v in found.values() if v)
    _log(slug, f"Sound effects: {ok}/{len(found)} found")


def _record_beats(slug: str, d: dict, sc: dict, wav: Path, g: dict, fixes: dict) -> dict:
    """Narrator and character lines (each in their own voice and delivery) on one timeline, plus the sound
    effects track. Returns the fields to store on the scene."""
    work = _p(slug) / "work" / f"beats-{sc['id']:03}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    speech, effects, timeline, spoken_all = [], [], [], []
    t, prev, held = 0.0, None, False
    for i, b in enumerate(sc["beats"]):
        if b["kind"] == "line":
            if prev is not None and not held:
                t += dialogue.GAP_SAME if prev == b["speaker"] else dialogue.GAP_CHANGE
            spoken = media.apply_pronunciations(b["text_hi"], fixes)
            seg = work / f"l{i:02}.wav"
            gemini.tts(dialogue.tts_text(b, spoken), dialogue.voice_for(d, b["speaker"]), seg)
            media.change_tempo(seg, g["tempo"])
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
    tagged = [(k, e) for k, e in enumerate(timeline) if e["kind"] == "line" and sc["beats"][e["i"]].get("emotion")]
    if tagged:
        bad = _spoken_tags(slug, [(speech[[x for x, y in enumerate(timeline) if y["kind"] == "line"].index(k)][0],
                                   sc["beats"][e["i"]]["emotion"]) for k, e in tagged])
        if bad:
            return _record_beats(slug, d, _without_tags(sc, [tagged[j][1]["i"] for j in bad]), wav, g, fixes)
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
    return {"audio_duration": round(total, 3), "spoken_text": " ".join(spoken_all), "timeline": timeline,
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
            model=GEMINI_TEXT_MODEL,
            contents=[*parts, "These are Hindi voice lines. Each was given an English acting direction that must be "
                              "PERFORMED, never pronounced. List the clips where the speaker actually SAYS the direction "
                              "word (or any English word like it) aloud."],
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


def record_voice(slug: str, scene_ids: Optional[List[int]] = None) -> None:
    d = storage.load(slug)
    voice = d["settings"].get("voice") or "Kore"
    fixes = d["settings"].get("pronunciations") or {}
    g = genres.get(d["settings"].get("genre"))
    ids = [sc["id"] for sc in d["script"]["scenes"] if scene_ids is None or sc["id"] in scene_ids]
    if any(sc.get("beats") for sc in d["script"]["scenes"]):
        _progress(slug, 0, max(1, len(ids)), "Casting character voices and finding sound effects…")
        cast_characters(slug)
        _resolve_sfx(slug, ids)
        d = storage.load(slug)
    scenes = [sc for sc in d["script"]["scenes"] if sc["id"] in ids]
    for i, sc in enumerate(scenes):
        _progress(slug, i, len(scenes), f"Recording Hindi voice-over: scene {sc['id']} ({i + 1}/{len(scenes)})")
        wav = _p(slug) / "audio" / f"scene-{sc['id']:03}.wav"
        wav.parent.mkdir(exist_ok=True)
        if sc.get("audio") and scene_ids is not None:
            delete_rejected(slug, sc["audio"], f"voice-over of scene {sc['id']}")
        delete_rejected(slug, sc.get("sfx_audio"), f"sound effects of scene {sc['id']}")
        if sc.get("beats"):
            fields = _record_beats(slug, d, sc, wav, g, fixes)
        else:
            spoken = media.apply_pronunciations(sc["narration_hi"], fixes)
            gemini.tts(spoken, voice, wav)
            media.change_tempo(wav, g["tempo"])  # genre pacing (e.g. slower horror, faster comedy)
            fields = {"audio_duration": round(media.duration(wav), 3), "spoken_text": spoken, "timeline": None,
                      "sfx_audio": None}

        def fn(data, sid=sc["id"], wav=wav, fields=fields):
            s = next(x for x in data["script"]["scenes"] if x["id"] == sid)
            s.update(audio=f"audio/{wav.name}", audio_v=int(time.time()), voice=voice, **fields,
                     scene_duration=round(fields["audio_duration"] + g["pause"], 3))
        storage.update(slug, fn)
    if scene_ids is not None:
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    _log(slug, f"Voice-over recorded ({voice}): " + (f"scenes {scene_ids}" if scene_ids else "all scenes"))


# ======================================================================= 4. scene plan + TEST image

def plan_and_test_image(slug: str) -> None:
    d = storage.load(slug)
    pdir = _p(slug)

    # --- 4a. shot count from the measured narration, then Gemini writes the shots
    specs = []
    for sc in d["script"]["scenes"]:
        n = max(1, math.ceil(sc["scene_duration"] / VEO_MAX_SECONDS))
        per = sc["scene_duration"] / n
        clip_len = next((x for x in VEO_DURATIONS if x >= per), VEO_MAX_SECONDS)
        specs.append({"scene_id": sc["id"], "narration_hi": sc["narration_hi"], "visual_en": sc["visual_en"],
                      "characters": sc.get("characters", []), "duration_seconds": round(sc["audio_duration"], 1),
                      "n_shots": n, "_clip_len": clip_len})
    _progress(slug, 0, 3, "Gemini is planning the scenes and shots…")
    planned = llm.plan_shots(d["script"], [{k: v for k, v in s.items() if not k.startswith("_")} for s in specs],
                             genre=d["settings"].get("genre", ""), channel_brief=_channel_brief(d))

    def fn_shots(data):
        for spec in specs:
            sc = next(x for x in data["script"]["scenes"] if x["id"] == spec["scene_id"])
            sc["shots"] = [{
                "id": f"{sc['id']}{chr(97 + j)}", "scene": sc["id"], "part": j + 1,
                "image_prompt_en": sh["image_prompt_en"], "motion_prompt_en": sh["motion_prompt_en"],
                "narration_part": sh.get("narration_part", ""), "continuity": sh.get("continuity", ""),
                "duration": spec["_clip_len"],
                "image": None, "image_status": "pending", "clip": None, "clip_status": "pending", "error": None,
            } for j, sh in enumerate(planned[spec["scene_id"]])]
        data["stage"] = "test_image"
    storage.update(slug, fn_shots)
    design_sound(slug)
    d = storage.load(slug)
    write_scene_plan(slug, d)
    _log(slug, f"Scene plan written: {len(storage.all_shots(d))} shots → production/scene-plan.md")

    # --- 4b. character reference sheets (keep characters consistent)
    chars = d["script"].get("characters", [])
    style = series.asset(d, "style")
    if style and not d.get("style_ref"):  # a later part: the look approved in part 1
        dst = pdir / "images" / f"style-ref{style.suffix}"
        shutil.copyfile(style, dst)
        storage.update(slug, lambda x: x.__setitem__("style_ref", storage.rel(dst, slug, bust=False)))
    for i, ch in enumerate(chars):
        _progress(slug, 1, 3, f"Designing character {i + 1}/{len(chars)}: {ch['name']}")
        out = pdir / "images" / f"char-{ch['id']}.png"
        sheet = series.asset(d, f"char-{ch['id']}")
        if sheet:  # drawn in an earlier part - reuse it so the character looks the same
            shutil.copyfile(sheet, out)
        else:
            gemini.image(
                f"{d['script']['style_bible']}\n\nCharacter design reference sheet of {ch['description_en']}. "
                f"Full body, front view and three-quarter view side by side, neutral pose, plain light background.",
                out)
            series.save_asset(d, f"char-{ch['id']}", out)

        def fn_c(data, cid=ch["id"], out=out):
            c = next(x for x in data["script"]["characters"] if x["id"] == cid)
            c["ref_image"] = storage.rel(out, slug, bust=False)
        storage.update(slug, fn_c)

    # --- 4c. one representative test image (first shot that shows a character, else the first shot)
    shots = storage.all_shots(storage.load(slug))
    test = next((s for s in shots if storage.find_scene_of_shot(d, s["id"]).get("characters")), shots[0])
    storage.update(slug, lambda x: x.__setitem__("test", {"image": {"shot_id": test["id"], "n": 0}}))
    make_test_image(slug)


def write_scene_plan(slug: str, d: dict) -> None:
    from .config import FPS, HEIGHT, WIDTH
    sc_ = d["script"]
    out = ["# Scene plan", "", f"Video: {sc_['title_hi']} ({sc_['title_en']})",
           f"Aspect ratio / resolution: 16:9, {WIDTH}x{HEIGHT} @ {FPS}fps", f"Visual style: {sc_['style_bible']}", ""]
    chars = {c["id"]: c for c in sc_.get("characters", [])}
    for sc in sc_["scenes"]:
        snd = sc.get("sound") or {}
        out += [f"## Scene {sc['id']:03} - {sc.get('audio_duration', 0):.1f}s narration "
                f"(+{sc.get('scene_duration', 0) - sc.get('audio_duration', 0):.1f}s pause)", "",
                f"Background sound: {snd.get('mood', '-')} - "
                + (", ".join(f"{l['id']} ({l['volume']:.1f})" for l in snd.get("layers", [])) or "none"), "",
                f"Narration: {sc['narration_hi']}", "", f"Visual: {sc['visual_en']}",
                f"Characters: {', '.join(chars[c]['name'] for c in sc.get('characters', []) if c in chars) or 'none'}", ""]
        for sh in sc.get("shots", []):
            out += [f"### {storage.shot_stem(sh)} (shot {sh['id']}, {sh['duration']}s clip) - still image + generated video",
                    f"- Narration covered: {sh.get('narration_part', '')}",
                    f"- First frame: {sh['image_prompt_en']}", f"- Motion / camera: {sh['motion_prompt_en']}",
                    f"- Continuity: {sh.get('continuity', '')}", ""]
    (_p(slug) / "production" / "scene-plan.md").write_text("\n".join(out), encoding="utf-8")


def _scene_context(d: dict, shot: dict) -> str:
    scene = storage.find_scene_of_shot(d, shot["id"])
    return (f"Style: {d['script']['style_bible']}\nScene visual: {scene['visual_en']}\n"
            f"Narration for this shot: {shot.get('narration_part') or scene['narration_hi']}")


def _image_refs(d: dict, slug: str, shot: dict, out: Path) -> List[Path]:
    pdir = _p(slug)
    scene = storage.find_scene_of_shot(d, shot["id"])
    refs = [pdir / c["ref_image"] for c in d["script"].get("characters", [])
            if c["id"] in scene.get("characters", []) and c.get("ref_image")]
    style = d.get("style_ref")
    if style and (pdir / style) != out and (pdir / style).exists():
        refs.append(pdir / style)  # the approved test image sets the look for every other image
    return refs


def _draw(slug: str, shot_id: str, out: Path) -> None:
    """Draw one shot's first frame to `out` (safety-rewrites the prompt once if blocked)."""
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    refs = _image_refs(d, slug, shot, out)
    try:
        gemini.image(f"{d['script']['style_bible']}\n\n{shot['image_prompt_en']}", out, refs=refs)
    except GenerationBlocked as e:
        safer = llm.rewrite_prompt_safe(shot["image_prompt_en"], str(e))
        gemini.image(f"{d['script']['style_bible']}\n\n{safer}", out, refs=refs)
        _update_shot(slug, shot_id, image_prompt_en=safer)
        _log(slug, f"Shot {shot_id}: image prompt rewritten after a safety block")


def _maybe_revise(slug: str, shot_id: str, kind: str, feedback: str, prompt: Optional[str]) -> None:
    """Apply the creator's edited prompt and/or let Gemini revise it from their feedback."""
    key = "image_prompt_en" if kind == "image" else "motion_prompt_en"
    if prompt:
        _update_shot(slug, shot_id, **{key: prompt.strip()})
    if feedback:
        d = storage.load(slug)
        shot = storage.find_shot(d, shot_id)
        new = llm.revise_prompt(kind, shot[key], feedback, _scene_context(d, shot))
        _update_shot(slug, shot_id, **{key: new})
        _log(slug, f"Shot {shot_id}: Gemini revised the {kind} prompt from feedback: {feedback[:150]}")


def make_test_image(slug: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    d = storage.load(slug)
    t = d["test"]["image"]
    if t.get("file"):  # previous attempt was rejected
        delete_rejected(slug, t["file"], f"test image #{t['n']}")
    _maybe_revise(slug, t["shot_id"], "image", feedback, prompt)
    n = t["n"] + 1
    out = _p(slug) / "images" / f"image-test-{n:02}.png"
    storage.update(slug, lambda x: x["test"]["image"].update(n=n, file=None, status="running"))
    _progress(slug, 2, 3, f"Drawing test image #{n} (shot {t['shot_id']})…")
    try:
        _draw(slug, t["shot_id"], out)
    except Exception:
        storage.update(slug, lambda x: x["test"]["image"].update(status="failed"))
        raise
    storage.update(slug, lambda x: x["test"]["image"].update(file=storage.rel(out, slug), status="ready"))
    _log(slug, f"Test image #{n} generated for shot {t['shot_id']}: images/{out.name}")


def approve_test_image(slug: str) -> List[str]:
    """Test image becomes that shot's image and the style reference. Returns the remaining shot ids."""
    d = storage.load(slug)
    t = d["test"]["image"]
    shot = storage.find_shot(d, t["shot_id"])
    dst = storage.image_file(slug, shot)
    (_p(slug) / t["file"].split("?")[0]).replace(dst)
    _update_shot(slug, shot["id"], image=storage.rel(dst, slug), image_status="done", error=None)

    def fn(x):
        if not (x.get("style_ref") and "style-ref" in x["style_ref"]):  # later parts keep part 1's look
            x["style_ref"] = storage.rel(dst, slug, bust=False)
        x["test"]["image"].update(status="approved", file=None)
        x["stage"] = "images"
    storage.update(slug, fn)
    if not series.asset(d, "style"):
        series.save_asset(d, "style", dst)
    approve(slug, "test_image", f"(shot {shot['id']}, attempt #{t['n']})")
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s["id"] != shot["id"]]


# ======================================================================= 5. all images

def _render_image(slug: str, shot_id: str) -> None:
    shot = storage.find_shot(storage.load(slug), shot_id)
    out = storage.image_file(slug, shot)
    _draw(slug, shot_id, out)
    _update_shot(slug, shot_id, image=storage.rel(out, slug), image_status="done", error=None)


def generate_images(slug: str, shot_ids: List[str]) -> None:
    for sid in shot_ids:
        _update_shot(slug, sid, image_status="running")
    _parallel(slug, shot_ids, _render_image, IMAGE_CONCURRENCY, "Drawing images", "image_status")
    _log(slug, f"Images generated for {len(shot_ids)} shot(s)")


def reject_image_now(slug: str, shot_id: str) -> None:
    """Delete the rejected image (and the clip made from it) immediately."""
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    delete_rejected(slug, shot.get("image"), f"image of shot {shot_id}")
    if shot.get("clip"):
        delete_rejected(slug, shot["clip"], f"clip of shot {shot_id} (its image was rejected)")
    _update_shot(slug, shot_id, image=None, image_status="running", clip=None, clip_status="pending", error=None)


def regenerate_image(slug: str, shot_id: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    try:
        _maybe_revise(slug, shot_id, "image", feedback, prompt)
        _render_image(slug, shot_id)
    except Exception as e:
        _update_shot(slug, shot_id, image_status="failed", error=str(e)[:400])
        raise
    _log(slug, f"Shot {shot_id}: image regenerated")


# ======================================================================= 6. TEST video

def start_test_video(slug: str) -> None:
    d = storage.load(slug)
    sid = (d.get("test") or {}).get("image", {}).get("shot_id") or storage.all_shots(d)[0]["id"]
    storage.update(slug, lambda x: x.setdefault("test", {}).__setitem__("video", {"shot_id": sid, "n": 0}))
    make_test_video(slug)


def make_test_video(slug: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    d = storage.load(slug)
    t = d["test"]["video"]
    if t.get("file"):
        delete_rejected(slug, t["file"], f"test video #{t['n']}")
    _maybe_revise(slug, t["shot_id"], "video", feedback, prompt)
    n = t["n"] + 1
    out = _p(slug) / "video" / f"video-test-{n:02}.mp4"
    storage.update(slug, lambda x: x["test"]["video"].update(n=n, file=None, status="running"))
    _progress(slug, 0, 1, f"Veo is animating test video #{n} (shot {t['shot_id']}) - takes a few minutes…")
    try:
        _animate(slug, t["shot_id"], out)
    except Exception:
        storage.update(slug, lambda x: x["test"]["video"].update(status="failed"))
        raise
    storage.update(slug, lambda x: x["test"]["video"].update(file=storage.rel(out, slug), status="ready",
                                                              seconds=round(media.duration(out), 2)))
    _log(slug, f"Test video #{n} generated for shot {t['shot_id']}: video/{out.name}")


def approve_test_video(slug: str) -> List[str]:
    d = storage.load(slug)
    t = d["test"]["video"]
    shot = storage.find_shot(d, t["shot_id"])
    dst = storage.clip_file(slug, shot)
    (_p(slug) / t["file"].split("?")[0]).replace(dst)
    _update_shot(slug, shot["id"], clip=storage.rel(dst, slug), clip_status="done", error=None,
                 clip_seconds=t.get("seconds"))

    def fn(x):
        x["test"]["video"].update(status="approved", file=None)
        x["stage"] = "clips"
    storage.update(slug, fn)
    approve(slug, "test_video", f"(shot {shot['id']}, attempt #{t['n']})")
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s.get("clip_status") != "done"]


# ======================================================================= 7. all clips

def _animate(slug: str, shot_id: str, out: Path) -> None:
    d = storage.load(slug)
    shot = storage.find_shot(d, shot_id)
    scene = storage.find_scene_of_shot(d, shot_id)
    start = storage.image_file(slug, shot)
    if not start.exists():
        raise RuntimeError(f"Shot {shot_id} has no approved image")
    last = None
    if VEO_USE_LAST_FRAME:
        ids = [s["id"] for s in scene["shots"]]
        k = ids.index(shot_id)
        if k + 1 < len(ids):
            nxt = storage.image_file(slug, scene["shots"][k + 1])
            last = nxt if nxt.exists() else None
    motion = shot["motion_prompt_en"]
    try:
        gemini.video(motion, start, shot["duration"], out, last_frame=last)
    except GenerationBlocked as e:
        motion = llm.rewrite_prompt_safe(motion, str(e))
        _update_shot(slug, shot_id, motion_prompt_en=motion)
        _log(slug, f"Shot {shot_id}: motion prompt rewritten after a safety block")
        gemini.video(motion, start, shot["duration"], out, last_frame=last)


def _render_clip(slug: str, shot_id: str) -> None:
    shot = storage.find_shot(storage.load(slug), shot_id)
    out = storage.clip_file(slug, shot)
    _animate(slug, shot_id, out)
    _update_shot(slug, shot_id, clip=storage.rel(out, slug), clip_status="done", error=None,
                 clip_seconds=round(media.duration(out), 2))


def generate_clips(slug: str, shot_ids: List[str], then_assemble: bool = True) -> None:
    for sid in shot_ids:
        _update_shot(slug, sid, clip_status="running")
    _parallel(slug, shot_ids, _render_clip, VEO_CONCURRENCY, "Animating clips with Veo", "clip_status")
    _log(slug, f"Clips generated for {len(shot_ids)} shot(s)")
    if then_assemble:
        assemble(slug)


def reject_clip_now(slug: str, shot_id: str) -> None:
    shot = storage.find_shot(storage.load(slug), shot_id)
    delete_rejected(slug, shot.get("clip"), f"clip of shot {shot_id}")
    _update_shot(slug, shot_id, clip=None, clip_status="running", clip_seconds=None, error=None)


def regenerate_clip(slug: str, shot_id: str, feedback: str = "", prompt: Optional[str] = None) -> None:
    try:
        _maybe_revise(slug, shot_id, "video", feedback, prompt)
        _render_clip(slug, shot_id)
    except Exception as e:
        _update_shot(slug, shot_id, clip_status="failed", error=str(e)[:400])
        raise
    _log(slug, f"Shot {shot_id}: clip regenerated")


def pending_clips(slug: str) -> List[str]:
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s.get("clip_status") != "done"]


def pending_images(slug: str) -> List[str]:
    return [s["id"] for s in storage.all_shots(storage.load(slug)) if s.get("image_status") != "done"]


def cost_estimate(data: dict) -> dict:
    shots = storage.all_shots(data)
    todo = [s for s in shots if s.get("clip_status") != "done"]
    secs = sum(s["duration"] for s in todo)
    t = (data.get("test") or {})
    tid = ((t.get("video") or t.get("image")) or {}).get("shot_id")
    test = next((s for s in shots if s["id"] == tid), None)
    if STILLS_MODE:
        return {"shots": len(shots), "clips_to_make": 0, "veo_seconds": 0, "price_per_second": 0,
                "usd": 0, "test_usd": 0, "stills": True}
    return {"shots": len(shots), "clips_to_make": len(todo), "veo_seconds": secs,
            "price_per_second": VEO_PRICE_PER_SECOND, "usd": round(secs * VEO_PRICE_PER_SECOND, 2),
            "test_usd": round((test["duration"] if test else VEO_MAX_SECONDS) * VEO_PRICE_PER_SECOND, 2)}


# ======================================================================= 8. assembly + review copy

def assemble(slug: str, preview: bool = False) -> None:
    """preview=True builds a free animatic from the still images (no Veo needed)."""
    d = storage.load(slug)
    pdir = _p(slug)
    work = pdir / "work"
    work.mkdir(exist_ok=True)
    scenes = d["script"]["scenes"]
    scene_files, srt_scenes, t = [], [], 0.0
    total = len(scenes)
    fallbacks = []
    order = {x["id"]: k for k, x in enumerate(storage.all_shots(d))}
    g = genres.get(d["settings"].get("genre"))
    bed_volume = float(d["settings"].get("ambience_volume", g["bed"]))
    suffix_tag = "p" if preview else "f"
    if bed_volume > 0 and any("sound" not in sc for sc in scenes):
        _progress(slug, 0, total, "Choosing background sounds for each scene…")
        design_sound(slug)
        d = storage.load(slug)
        scenes = d["script"]["scenes"]

    for i, sc in enumerate(scenes):
        _progress(slug, i, total, f"Assembling scene {i + 1}/{total}")
        parts = []
        for sh in sc["shots"]:
            norm = work / f"norm_{storage.shot_stem(sh)}.mp4"
            clip = pdir / sh["clip"].split("?")[0] if sh.get("clip") else None
            if not preview and not STILLS_MODE and clip and clip.exists() and sh.get("clip_status") == "done":
                media.normalize_clip(clip, norm)
            else:
                if not preview and not STILLS_MODE:
                    fallbacks.append(sh["id"])
                # stills: the shot is exactly as long as its share of the narration (no 4/6/8s clip rounding)
                secs = sh["duration"] if not STILLS_MODE else sc["scene_duration"] / len(sc["shots"]) + 0.1
                media.still_to_clip(storage.image_file(slug, sh), secs, norm,
                                    motion=media.kb_motion(sh.get("motion_prompt_en", ""), order[sh["id"]]),
                                    amount=g["kb"])
            parts.append(norm)
        scene_out = work / f"scene_{sc['id']:03}.mp4"
        bed = _scene_bed(sc, work, f"{suffix_tag}{sc['id']:03}") if bed_volume > 0 else None
        fx = pdir / sc["sfx_audio"] if sc.get("sfx_audio") and (pdir / sc["sfx_audio"]).exists() else None
        media.build_scene(parts, pdir / sc["audio"], sc["scene_duration"], scene_out, fade=g["fade"],
                          bed=bed, bed_volume=bed_volume, sfx=fx,
                          sfx_volume=float(d["settings"].get("sfx_volume", 1.0)))
        if i == 0 and d["settings"].get("title_card", True):  # cinematic title over the opening, then it fades
            _progress(slug, i, total, "Adding the cinematic title…")
            sc_ = d["script"]
            if not titlecard.apply(scene_out, d["settings"].get("title_card_text") or sc_["title_hi"],
                                   sc_.get("title_en", ""), d["settings"].get("genre", ""), work):
                _log(slug, "Title card skipped: Hindi text can't be drawn on this computer (brew install fribidi)")
        scene_files.append(scene_out)
        if sc.get("timeline"):  # one subtitle cue group per spoken line, timed exactly
            srt_scenes += [{"narration_hi": e["text_hi"], "start": t + e["start"], "speech": e["end"] - e["start"]}
                           for e in sc["timeline"] if e["kind"] == "line"]
        else:
            srt_scenes.append({"narration_hi": sc["narration_hi"], "start": t, "speech": sc["audio_duration"]})
        t += sc["scene_duration"]

    _progress(slug, total, total, "Joining all scenes…")
    name = d["script"].get("slug_en") or slug
    suffix = "_preview" if preview else ""
    joined = work / f"joined{suffix}.mp4"
    media.concat_scenes(scene_files, joined)

    music = _pick_music(pdir)
    current = joined
    if music:
        _progress(slug, total, total, "Mixing background music…")
        mixed = work / f"mixed{suffix}.mp4"
        media.mix_music(joined, music, mixed, d["settings"].get("music_volume", 0.18))
        current = mixed

    out_dir = work if preview else pdir / "publish"
    intro = None if preview else branding.resolve(d, "intro")
    outro = None if preview else branding.resolve(d, "outro")
    intro_s = round(media.duration(intro), 3) if intro else 0.0
    outro_s = round(media.duration(outro), 3) if outro else 0.0

    main_srt = work / f"main{suffix}.hi.srt"  # timed for the generated part (burned into it)
    media.make_srt(srt_scenes, main_srt)
    srt = out_dir / f"{name}.hi.srt"           # timed for the full video (for YouTube captions)
    media.make_srt(srt_scenes, srt, offset=intro_s)
    final = out_dir / f"{name}{suffix}.mp4"
    main_out = work / f"main{suffix}.mp4" if (intro or outro) else final
    burned = False
    if d["settings"].get("burn_subtitles", True):
        _progress(slug, total, total, "Burning Hindi subtitles…")
        burned = media.burn_subtitles(current, main_srt, main_out)
    if not burned:
        shutil.copyfile(current, main_out)
    if intro or outro:
        _progress(slug, total, total, "Adding intro and ending videos…")
        media.join_with_bumpers(intro, main_out, outro, final)

    result = {"video": storage.rel(final, slug), "srt": storage.rel(srt, slug, bust=False),
              "duration": round(media.duration(final), 1), "subtitles_burned": burned,
              "music": music.name if music else None, "fallback_shots": fallbacks,
              "intro": intro.name if intro else None, "intro_seconds": intro_s,
              "outro": outro.name if outro else None, "outro_seconds": outro_s}

    if not preview:
        _progress(slug, total, total, "Running quality checks…")
        checks = media.quality_check(final, t + intro_s + outro_s, d["settings"]["duration_min"] * 60 + intro_s + outro_s,
                                     stills=STILLS_MODE)
        if STILLS_MODE:
            checks.insert(0, {"name": "All scenes present, in order", "ok": True,
                              "detail": f"{len(scenes)} scenes, {len(storage.all_shots(d))} images with zoom/pan "
                                        "(free stills mode - no AI video)"})
        else:
            checks.insert(0, {"name": "All scenes present, in order, every shot animated", "ok": not fallbacks,
                              "detail": (f"{len(scenes)} scenes; still-image fallback used for: {', '.join(fallbacks)}"
                                         if fallbacks else f"{len(scenes)} scenes, {len(storage.all_shots(d))} clips")})
        checks.append({"name": "Subtitles match approved narration", "ok": True,
                       "detail": "generated directly from the approved script text"
                                 + (f"; .srt shifted {intro_s:.1f}s for the intro" if intro_s else "")})
        checks.append({"name": "Intro / ending", "ok": True,
                       "detail": (f"intro {intro.name} ({intro_s:.1f}s)" if intro else "no intro") + " · "
                                 + (f"ending {outro.name} ({outro_s:.1f}s)" if outro else "no ending")})
        result["checks"] = checks
        _write_quality_report(slug, checks, result)

    def fn(data):
        data["preview" if preview else "final"] = result
        if not preview:
            data["stage"] = "review"
    storage.update(slug, fn)
    if not preview:
        failed = [c["name"] for c in result["checks"] if not c["ok"]]
        _log(slug, f"Review copy assembled: publish/{final.name} ({result['duration']}s). "
                   + (f"Checks needing attention: {', '.join(failed)}" if failed else "All quality checks passed."))


def design_sound(slug: str) -> None:
    """AI sound designer: pick background layers for every scene (never fails the step)."""
    d = storage.load(slug)
    try:
        picks = llm.design_sound(d["script"], d["settings"].get("genre", ""), sounds.catalog())
    except Exception as e:  # noqa: BLE001 - background sound is a bonus
        _log(slug, f"Background sound design failed ({str(e)[:120]}) - video will have no background sounds")
        picks = {}

    def fn(x):
        for sc in x["script"]["scenes"]:
            sc["sound"] = picks.get(sc["id"], {"layers": [], "mood": ""})
    storage.update(slug, fn)
    used = sorted({l["id"] for p in picks.values() for l in p["layers"]})
    _log(slug, f"Background sounds chosen: {', '.join(used) or 'none'}")


def set_scene_sound(slug: str, scene_id: int, layers: List[dict], mood: str = "") -> None:
    ids = {c["id"] for c in sounds.catalog()}
    bad = [l["id"] for l in layers if l["id"] not in ids]
    if bad:
        raise ValueError(f"Unknown sound(s): {', '.join(bad)}")

    def fn(x):
        sc = next(s for s in x["script"]["scenes"] if s["id"] == scene_id)
        sc["sound"] = {"layers": [{"id": l["id"], "volume": max(0.1, min(1.0, float(l.get("volume", 0.6))))}
                                  for l in layers][:3], "mood": mood or (sc.get("sound") or {}).get("mood", "")}
        if x.get("final"):
            x["final"]["stale"] = True
    storage.update(slug, fn)


def _scene_bed(sc: dict, work: Path, tag: str) -> Optional[Path]:
    layers = []
    tonal = ("pad_", "om_drone", "playful_pluck", "tension_pulse", "dark_drone")
    for l in (sc.get("sound") or {}).get("layers", []):
        f = sounds.resolve(l["id"])
        if f:  # tonal layers compete with voices (same frequencies) → quieter
            layers.append((f, l["volume"] * (0.4 if any(t in l["id"] for t in tonal) else 1.0)))
    if not layers:
        return None
    out = work / f"bed_{tag}.wav"
    media.make_bed(layers, sc["scene_duration"], out)
    return out


def _write_quality_report(slug: str, checks: List[dict], result: dict) -> None:
    lines = ["# Quality checks", "", f"Checked: {time.strftime('%Y-%m-%d %H:%M')}",
             f"Video: {result['video'].split('?')[0]} ({result['duration']}s)", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {c['name']} | {'PASS' if c['ok'] else 'CHECK'} | {c['detail']} |" for c in checks]
    (_p(slug) / "production" / "quality-checks.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _pick_music(pdir: Path):
    for folder in (pdir, MUSIC_DIR):
        for ext in ("mp3", "m4a", "wav", "aac", "ogg"):
            found = sorted(folder.glob(f"*.{ext}"))
            if found:
                return found[0]
    return None


# ======================================================================= 9. publish kit + cleanup (after final approval)

def _finalize_part(slug: str, d: dict) -> None:
    """A part of a long video: keep its video for joining, delete the intermediates, tell the series."""
    pdir = _p(slug)
    final = pdir / d["final"]["video"].split("?")[0]
    if not final.exists() or media.duration(final) < 1:
        raise RuntimeError("The part's video failed verification - nothing was deleted")
    deleted = []
    for sub in ("images", "video", "audio", "work", "uploads", "branding"):
        folder = pdir / sub
        if folder.exists():
            deleted.append(f"{sub}/ ({sum(1 for f in folder.rglob('*') if f.is_file())} files)")
            shutil.rmtree(folder)

    def fn(x):
        x["stage"] = "done"
        x["cleaned"] = True
        x["cleanup"] = {"at": time.time(), "deleted": deleted, "kept": ["publish/ (for joining)", "script/", "research/"]}
    storage.update(slug, fn)
    _log(slug, "Part approved - kept for the complete video. Deleted: " + ", ".join(deleted))
    series.on_part_done(slug)


def finalize(slug: str) -> None:
    d = storage.load(slug)
    if (d.get("approvals") or {}).get("final", {}).get("status") != "approved":
        raise RuntimeError("The final video has not been approved")
    if d.get("part_of"):
        return _finalize_part(slug, d)
    pdir = _p(slug)
    pub = pdir / "publish"
    final = pdir / d["final"]["video"].split("?")[0]

    # --- YouTube kit
    _progress(slug, 0, 3, "Writing YouTube title, description, chapters & tags…")
    starts, t = [], float(d["final"].get("intro_seconds") or 0)
    for sc in d["script"]["scenes"]:
        starts.append(f"{int(t // 60)}:{int(t % 60):02}")
        t += sc["scene_duration"]
    research = None if (d.get("research") or {}).get("skipped") else d.get("research")
    meta = llm.youtube_metadata(d["script"], starts, research, _channel_brief(d))
    meta["sources"] = [{"title": s["title"], "url": s["url"]} for s in (research or {}).get("sources", [])
                       if s.get("seen_in_search")]
    meta["credits"] = sfx.credits(d["script"]["scenes"])
    if meta["credits"]:
        (pdir / "production" / "credits.md").write_text(
            "# Credits\n\nSound effects (Creative Commons Attribution):\n\n"
            + "\n".join(f"- {c}" for c in meta["credits"]) + "\n", encoding="utf-8")
    meta = fit_youtube(meta)
    write_youtube_files(slug, meta)

    _progress(slug, 1, 3, "Drawing the thumbnails…")
    thumbs = make_thumbnails(slug, d, meta)
    _log(slug, "Publishing materials saved: publish/youtube-metadata.md, publish/thumbnail.jpg, "
               f"publish/thumbnail-title.jpg (title text check: {'passed' if thumbs['title_ok'] else 'NEEDS A LOOK'}), "
               f"social: {', '.join(s['label'] for s in thumbs['social'].values()) or 'none'} in publish/social/")

    # --- verify before deleting anything
    _progress(slug, 2, 3, "Verifying final files, then cleaning up…")
    info = media.probe(final)
    if float(info["format"]["duration"]) < 1:
        raise RuntimeError("Final video failed verification - nothing was deleted")
    for f in (pub / "thumbnail.jpg", pub / "thumbnail-title.jpg", pub / "youtube-metadata.md"):
        if not f.exists() or f.stat().st_size == 0:
            raise RuntimeError(f"{f.name} is missing - nothing was deleted")

    # --- cleanup: intermediate images, clips, audio, test assets, temp files, old drafts
    deleted = []
    for sub in ("images", "video", "audio", "work", "uploads", "branding", "assets"):
        folder = pdir / sub
        if folder.exists():
            n = sum(1 for _ in folder.rglob("*") if _.is_file())
            shutil.rmtree(folder)
            deleted.append(f"{sub}/ ({n} files)")
    for draft in (pdir / "script").glob("script-draft-*.md"):
        draft.unlink()
        deleted.append(f"script/{draft.name}")

    def fn(x):
        x["final"]["youtube"] = meta
        x["final"].update(thumbs)
        x["stage"] = "done"
        x["cleaned"] = True
        x["cleanup"] = {"at": time.time(), "deleted": deleted,
                        "kept": ["publish/", "research/", "script/script-approved.md", "production/"]}
        x.setdefault("log", []).append({"at": time.time(), "event": "Cleanup completed. Deleted: " + ", ".join(deleted)
                                        + ". PROGRESS.md deleted (all completion conditions met)."})
    storage.update(slug, fn)
    (pdir / "PROGRESS.md").unlink(missing_ok=True)


YT_TITLE_MAX = 100
YT_DESC_MAX = 5000


def _yt_clean(t: str) -> str:
    """YouTube rejects < and > in titles/descriptions."""
    return t.replace("<", "‹").replace(">", "›").strip()


def _cut(t: str, limit: int) -> str:
    """Shorten to `limit` characters at a word boundary, ending with …"""
    t = " ".join(_yt_clean(t).split()) if "\n" not in t else _yt_clean(t)
    if len(t) <= limit:
        return t
    cut = t[:limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit * 0.6 else cut).rstrip(" ,।|-") + "…"


def fit_youtube(meta: dict) -> dict:
    """Titles ≤ 100 characters, full description ≤ 5000 (YouTube's limits).
    The description keeps its main text, chapters and hashtags first; sources are dropped from the end
    of the list only if needed (all sources stay in research/sources.md)."""
    meta["title_options"] = [_cut(t, YT_TITLE_MAX) for t in meta.get("title_options", [])]
    meta["title"] = _cut(meta.get("title", ""), YT_TITLE_MAX)
    body = _yt_clean(meta.get("description", ""))
    chapters = ("⏱️ Chapters\n" + "\n".join(f"{c['time']} {_yt_clean(c['title'])}" for c in meta["chapters"])
                if meta.get("chapters") else "")
    tags_line = " ".join(meta.get("hashtags", []))
    sources = [f"- {_yt_clean(x['title'])}: {x['url']}" for x in meta.get("sources", [])]

    credits = ("🔊 Sound effects\n" + "\n".join(f"- {c}" for c in meta["credits"])) if meta.get("credits") else ""

    def build(src_lines, desc):
        parts = [desc, chapters]
        if src_lines:
            more = len(sources) - len(src_lines)
            parts.append("📚 स्रोत / Sources\n" + "\n".join(src_lines)
                         + (f"\n(+{more} more in the video's research notes)" if more else ""))
        parts += [credits, tags_line]  # attribution is required by the licence - never dropped
        return "\n\n".join(p for p in parts if p)

    shown = list(sources)
    full = build(shown, body)
    while len(full) > YT_DESC_MAX and shown:
        shown.pop()
        full = build(shown, body)
    if len(full) > YT_DESC_MAX:  # still too long without sources → shorten the main text
        room = YT_DESC_MAX - (len(full) - len(body))
        body = _cut(body, max(200, room))
        full = build(shown, body)
    meta["full_description"] = full[:YT_DESC_MAX]
    meta["sources_shown"] = len(shown)
    meta["limits"] = {"title_max": YT_TITLE_MAX, "description_max": YT_DESC_MAX,
                      "description_chars": len(meta["full_description"])}
    return meta


def write_youtube_files(slug: str, meta: dict) -> None:
    pub = _p(slug) / "publish"
    full_desc = meta["full_description"]
    (pub / "youtube-metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (pub / "youtube-metadata.md").write_text("\n".join([
        "# YouTube publishing materials", "",
        f"Limits: title ≤ {YT_TITLE_MAX} characters, description ≤ {YT_DESC_MAX} characters "
        f"(this one: {len(full_desc)}).", "",
        "## Title options", *[f"- {x} ({len(x)} chars)" for x in meta["title_options"]],
        "", f"**Recommended:** {meta['title']}", "", "## Description", "", full_desc, "",
        "## Tags", "", ", ".join(meta["tags"]), "", f"## Category\n\n{meta['category']}", "",
        f"## Pinned comment\n\n{meta['pinned_comment']}", "",
        "## Notes", "", "- Upload the .hi.srt file as Hindi captions if subtitles are not burned in.",
        "- Set YouTube's \"Altered or synthetic content\" option to Yes.", ""]), encoding="utf-8")


def _norm_text(t: str) -> str:
    return "".join(ch for ch in t if ch.isalnum())


def _save_jpg(src: Path, dst: Path) -> None:
    from PIL import Image
    Image.open(src).convert("RGB").resize((1280, 720)).save(dst, "JPEG", quality=90)  # YouTube: 1280x720, <2MB


def _fit_jpg(src: Path, dst: Path, size) -> None:
    """Centre-crop to the target shape, then resize (no stretching, no borders)."""
    from PIL import Image
    img = Image.open(src).convert("RGB")
    W, H = size
    w, h = img.size
    if w / h > W / H:
        nw = int(h * W / H)
        img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w * H / W)
        img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    img.resize(size, Image.LANCZOS).save(dst, "JPEG", quality=92, optimize=True)


def add_title(slug: str, text: str, tries: int = 3, base: Optional[Path] = None, out: Optional[Path] = None,
              size=(1280, 720), where: str = "YouTube thumbnail") -> bool:
    """Draw `text` onto a no-title thumbnail (default: the YouTube one → publish/thumbnail-title.jpg).
    Re-reads the result and retries until the spelling matches. Returns True if the text was verified."""
    pub = _p(slug) / "publish"
    base = base or pub / "thumbnail.jpg"
    out = out or pub / "thumbnail-title.jpg"
    out_png = out.parent / f".{out.stem}.png"
    portrait = size[1] > size[0]
    place = ("centred, in the lower-middle of the picture - keep it out of the top 15% and bottom 20%, where "
             "Instagram/WhatsApp show their buttons" if portrait else "placed on the emptier side")
    ok = False
    for attempt in range(1, tries + 1):
        try:
            gemini.image(
                f"Add this exact title text to this {where}: \"" + text + "\". Copy every letter and "
                "matra exactly as given (it is Hindi in Devanagari script - do not translate, transliterate or "
                "change it). Make it large, bold and readable on a phone: bright yellow or white letters with a "
                f"thick dark outline, {place}. Keep the rest of the picture and its shape unchanged. No other text.",
                out_png, edit=base, aspect=f"{size[0] // _gcd(*size)}:{size[1] // _gcd(*size)}")
        except Exception as e:  # noqa: BLE001  - fall back to drawing the text locally
            _log(slug, f"{where} title: AI drawing failed ({str(e)[:80]})")
            out_png.unlink(missing_ok=True)
            break
        seen = gemini.read_text_in_image(out_png)
        ok = _norm_text(seen) == _norm_text(text)
        if ok:
            break
        _log(slug, f"{where} title attempt {attempt}: text read back as '{seen[:60]}' - retrying" if attempt < tries
             else f"{where} title: text still reads '{seen[:60]}' after {tries} tries - please check it")
    if not ok and media.thumbnail_with_text(base, text, out_png.with_suffix(".jpg"), size):
        out_png.with_suffix(".jpg").replace(out)  # exact local text rendering
        out_png.unlink(missing_ok=True)
        return True
    if not out_png.exists():
        raise RuntimeError("couldn't draw the title (AI failed and no local Hindi text rendering available)")
    _fit_jpg(out_png, out, size)
    out_png.unlink(missing_ok=True)
    return ok


def _gcd(a: int, b: int) -> int:
    import math
    return math.gcd(a, b)


# Sizes per the platforms' own guidance: Instagram feed portrait 1080x1350 (4:5); Instagram Story/Reel cover and
# WhatsApp Status 1080x1920 (9:16), with the top ~14% and bottom ~20% covered by the apps' buttons.
SOCIAL = {
    "instagram_post": {"label": "Instagram post", "file": "instagram-post", "size": (1080, 1350), "aspect": "4:5",
                       "use": "Instagram feed post (portrait 4:5)"},
    "story_status": {"label": "WhatsApp Status / Instagram Story", "file": "story-status", "size": (1080, 1920),
                     "aspect": "9:16", "use": "WhatsApp Status, Instagram Story and Reel cover (vertical 9:16)"},
}


def _social_plain(src: Path, dst: Path, spec: dict, slug: str) -> None:
    """Recompose the YouTube thumbnail for a portrait format with the AI (extends the scene instead of cropping);
    if the AI fails, fall back to the picture over a blurred copy of itself."""
    tmp = dst.parent / f".{dst.stem}.png"
    try:
        gemini.image(
            f"Recompose this YouTube thumbnail as a {spec['use']} image. Keep the same subject, characters, art "
            "style, colours and lighting. Extend the scene naturally above and below - do not stretch, squash, "
            "add borders or blur. Keep the main subject large and centred, with nothing important in the top 15% "
            "or bottom 20% (the apps put buttons there). Remove all text, letters, logos and watermarks.",
            tmp, edit=src, aspect=spec["aspect"])
        from PIL import Image
        w, h = Image.open(tmp).size
        if w >= h:  # the model ignored the shape - a centre crop would lose most of the picture
            raise ValueError("image came back landscape")
        _fit_jpg(tmp, dst, spec["size"])
    except Exception as e:  # noqa: BLE001
        _log(slug, f"{spec['label']}: AI recompose failed ({str(e)[:80]}) - used the thumbnail over a blurred background")
        from PIL import Image, ImageFilter
        W, H = spec["size"]
        img = Image.open(src).convert("RGB")
        bgw = int(img.width * H / img.height)
        bg = img.resize((bgw, H)).crop(((bgw - W) // 2, 0, (bgw - W) // 2 + W, H)).filter(ImageFilter.GaussianBlur(40))
        fg = img.resize((W, int(img.height * W / img.width)), Image.LANCZOS)
        bg.paste(fg, (0, int(H * 0.42) - fg.height // 2))
        bg.save(dst, "JPEG", quality=92, optimize=True)
    finally:
        tmp.unlink(missing_ok=True)


def make_social(slug: str, title: str, redo_plain: bool = True) -> dict:
    """Instagram post + WhatsApp Status/Instagram Story versions, each with and without the title.
    publish/social/<name>.jpg and <name>-title.jpg. A failure here never blocks the YouTube kit."""
    pub = _p(slug) / "publish"
    src = pub / "thumbnail.jpg"
    sdir = pub / "social"
    sdir.mkdir(parents=True, exist_ok=True)
    v = int(time.time())
    out = {}
    for key, spec in SOCIAL.items():
        plain, titled = sdir / f"{spec['file']}.jpg", sdir / f"{spec['file']}-title.jpg"
        try:
            if redo_plain or not plain.exists():
                _social_plain(src, plain, spec, slug)
            ok = add_title(slug, title, base=plain, out=titled, size=spec["size"], where=spec["use"] + " image")
            out[key] = {"label": spec["label"], "size": f"{spec['size'][0]}×{spec['size'][1]}",
                        "plain": f"publish/social/{plain.name}?v={v}", "title": f"publish/social/{titled.name}?v={v}",
                        "title_ok": ok}
        except Exception as e:  # noqa: BLE001
            _log(slug, f"{spec['label']} thumbnail failed: {str(e)[:150]}")
    return out


def make_thumbnails(slug: str, d: dict, meta: dict) -> dict:
    """Two copies: publish/thumbnail.jpg (no text) and publish/thumbnail-title.jpg (with the video title)."""
    pub = _p(slug) / "publish"
    raw = pub / ".thumbnail.png"
    gemini.image(f"{d['script']['style_bible']}\n\nYouTube thumbnail, bold, high contrast, dramatic lighting. "
                 f"{meta['thumbnail_prompt_en']}", raw)
    _save_jpg(raw, pub / "thumbnail.jpg")
    raw.unlink(missing_ok=True)
    title = d["settings"].get("thumbnail_title") or d["script"]["title_hi"]
    ok = add_title(slug, title)
    social = make_social(slug, title)
    v = int(time.time())
    return {"thumbnail": f"publish/thumbnail.jpg?v={v}", "thumbnail_title": f"publish/thumbnail-title.jpg?v={v}",
            "thumbnail_title_text": title, "title_ok": ok, "social": social}


def redo_title_thumbnail(slug: str, text: str) -> None:
    _progress(slug, 0, 2, "Redrawing the thumbnail title…")
    ok = add_title(slug, text)
    _progress(slug, 1, 2, "Redrawing the Instagram & WhatsApp Status titles…")
    social = make_social(slug, text, redo_plain=False)
    v = int(time.time())

    def fn(x):
        x["settings"]["thumbnail_title"] = text
        x["final"].update(thumbnail_title=f"publish/thumbnail-title.jpg?v={v}", thumbnail_title_text=text, title_ok=ok)
        x["final"]["social"] = {**(x["final"].get("social") or {}), **social}
    storage.update(slug, fn)
    _log(slug, f"Titled thumbnail redrawn with '{text}' (check: {'passed' if ok else 'NEEDS A LOOK'})")


def redo_social(slug: str) -> None:
    d = storage.load(slug)
    title = d["settings"].get("thumbnail_title") or (d.get("final") or {}).get("thumbnail_title_text") \
        or d["script"]["title_hi"]
    _progress(slug, 0, 1, "Making Instagram & WhatsApp Status thumbnails…")
    social = make_social(slug, title)
    storage.update(slug, lambda x: x["final"].update(social=social))
    _log(slug, f"Social thumbnails made: {', '.join(s['label'] for s in social.values()) or 'none'}")


# ======================================================================= scene editor (after the script is approved)

EDITABLE_STAGES = ("voice", "images", "clips", "review")


def _keep_style_ref(slug: str, sc: dict) -> None:
    """The approved test image is the style reference for every image. If it belongs to a scene that is being
    removed or redrawn, keep a copy so new images still match the look."""
    d = storage.load(slug)
    ref = d.get("style_ref")
    if not ref or not any(sh.get("image") and sh["image"].split("?")[0] == ref for sh in sc.get("shots") or []):
        return
    src = _p(slug) / ref
    if src.exists():
        dst = _p(slug) / "images" / f"style-ref{src.suffix}"
        shutil.copyfile(src, dst)
        storage.update(slug, lambda x: x.__setitem__("style_ref", storage.rel(dst, slug, bust=False)))


def _delete_scene_media(slug: str, sc: dict, why: str, audio: bool = True) -> None:
    _keep_style_ref(slug, sc)
    if audio:
        delete_rejected(slug, sc.get("audio"), f"voice-over of scene {sc['id']} ({why})")
    for sh in sc.get("shots") or []:
        delete_rejected(slug, sh.get("image"), f"image of shot {sh['id']} ({why})")
        delete_rejected(slug, sh.get("clip"), f"clip of shot {sh['id']} ({why})")


def _after_scene_change(slug: str) -> None:
    """Keep the record, the approved script and the scene plan in step, and mark the review copy out of date."""
    def fn(x):
        if x.get("final"):
            x["final"]["stale"] = True
        x.pop("preview", None)
    storage.update(slug, fn)
    d = storage.load(slug)
    (_p(slug) / "script").mkdir(exist_ok=True)
    (_p(slug) / "script" / "script-approved.md").write_text(script_markdown(d["script"], d.get("research")),
                                                            encoding="utf-8")
    if any(sc.get("shots") for sc in d["script"]["scenes"]):
        write_scene_plan(slug, d)


def _replan_scene(slug: str, scene_id: int) -> None:
    """New shots for one scene (from its measured voice length), its background sound, then its images."""
    d = storage.load(slug)
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    _delete_scene_media(slug, sc, "scene re-planned", audio=False)
    n = max(1, math.ceil(sc["scene_duration"] / VEO_MAX_SECONDS))
    per = sc["scene_duration"] / n
    clip_len = next((x for x in VEO_DURATIONS if x >= per), VEO_MAX_SECONDS)
    spec = {"scene_id": sc["id"], "narration_hi": sc["narration_hi"], "visual_en": sc["visual_en"],
            "characters": sc.get("characters", []), "duration_seconds": round(sc["audio_duration"], 1), "n_shots": n}
    _set_job(slug, message=f"Planning the shots for scene {scene_id}…")
    planned = llm.plan_shots(d["script"], [spec], genre=d["settings"].get("genre", ""),
                             channel_brief=_channel_brief(d))[sc["id"]]
    try:
        snd = llm.design_sound({**d["script"], "scenes": [sc]}, d["settings"].get("genre", ""),
                               sounds.catalog()).get(sc["id"])
    except Exception:  # noqa: BLE001 - background sound is a bonus
        snd = None

    def fn(x):
        s = next(y for y in x["script"]["scenes"] if y["id"] == scene_id)
        s["shots"] = [{
            "id": f"{scene_id}{chr(97 + j)}", "scene": scene_id, "part": j + 1,
            "image_prompt_en": sh["image_prompt_en"], "motion_prompt_en": sh["motion_prompt_en"],
            "narration_part": sh.get("narration_part", ""), "continuity": sh.get("continuity", ""),
            "duration": clip_len, "image": None, "image_status": "pending", "clip": None, "clip_status": "pending",
            "error": None} for j, sh in enumerate(planned)]
        s["sound"] = snd or s.get("sound") or {"layers": [], "mood": ""}
    storage.update(slug, fn)
    ids = [f"{scene_id}{chr(97 + j)}" for j in range(len(planned))]
    generate_images(slug, ids)
    if not STILLS_MODE:
        _log(slug, f"Scene {scene_id}: new shots need video clips - use 'Make missing clips' (paid) or they "
                   "fall back to a zoom/pan on the image")


def _beat_key(beats: List[dict]) -> str:
    return json.dumps([{k: v for k, v in b.items() if k != "resolved"} for b in beats or []], ensure_ascii=False,
                      sort_keys=True)


def _merge_resolved(old: List[dict], new: List[dict]) -> List[dict]:
    """Keep the sound files already found for effects that didn't change."""
    found = {b["sound_en"]: b.get("resolved") for b in old or [] if b.get("kind") == "sfx" and b.get("resolved")}
    for b in new:
        if b["kind"] == "sfx" and b["sound_en"] in found:
            b["resolved"] = found[b["sound_en"]]
    return new


def edit_scene(slug: str, scene_id: int, narration_hi: Optional[str], visual_en: Optional[str],
               redraw_images: bool = False, beats: Optional[List[dict]] = None,
               space: Optional[str] = None) -> None:
    d = storage.load(slug)
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    char_ids = [c["id"] for c in d["script"].get("characters", [])]
    wpm = genres.get(d["settings"].get("genre"))["wpm"]
    if beats is not None:
        beats = dialogue.clean(beats, char_ids)
    elif narration_hi is not None and narration_hi.strip() and narration_hi.strip() != sc["narration_hi"]:
        beats = [{"kind": "line", "speaker": dialogue.NARRATOR, "text_hi": narration_hi.strip(), "emotion": ""}]
    new_space = space in dialogue.SPACES and space != (sc.get("space") or "none")
    if new_space and not beats:
        beats = dialogue.beats_of(sc)
    new_text = bool(beats) and (_beat_key(beats) != _beat_key(dialogue.beats_of(sc)) or new_space)
    new_visual = visual_en is not None and visual_en.strip() != sc.get("visual_en", "")

    def fn(x):
        s = next(y for y in x["script"]["scenes"] if y["id"] == scene_id)
        if new_text:
            s["beats"] = _merge_resolved(s.get("beats"), beats)
            dialogue.sync(s, wpm)
        if new_space:
            s["space"] = space
        if new_visual:
            s["visual_en"] = visual_en.strip()
    storage.update(slug, fn)
    _log(slug, f"USER edited scene {scene_id}: " + ", ".join(
        k for k, v in (("narration", new_text), ("visual", new_visual), ("redraw images", redraw_images)) if v))
    if new_text or not sc.get("audio"):
        record_voice(slug, [scene_id])
    d = storage.load(slug)
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    if d["stage"] != "voice":
        # the AI-video path needs the right number of clips for the new length; stills just stretch to fit
        n_needed = max(1, math.ceil(sc["scene_duration"] / VEO_MAX_SECONDS))
        if redraw_images or new_visual or not sc.get("shots") or (not STILLS_MODE and n_needed != len(sc["shots"])):
            _replan_scene(slug, scene_id)
    _after_scene_change(slug)


def delete_scene(slug: str, scene_id: int) -> None:
    d = storage.load(slug)
    if len(d["script"]["scenes"]) <= 1:
        raise ValueError("A video needs at least one scene")
    sc = next(x for x in d["script"]["scenes"] if x["id"] == scene_id)
    _delete_scene_media(slug, sc, "scene removed")
    storage.update(slug, lambda x: x["script"].__setitem__(
        "scenes", [y for y in x["script"]["scenes"] if y["id"] != scene_id]))
    _log(slug, f"USER removed scene {scene_id}")
    _after_scene_change(slug)


def add_scene(slug: str, after_id: Optional[int], narration_hi: str, visual_en: str,
              beats: Optional[List[dict]] = None, space: Optional[str] = None) -> int:
    """Insert a new scene (after `after_id`, or at the start when None). Returns its id; the voice-over and,
    past the voice stage, its shots and images are made by `fill_new_scene`."""
    holder = {}

    def fn(x):
        scenes = x["script"]["scenes"]
        new_id = max((s["id"] for s in scenes), default=0) + 1
        pos = 0 if after_id is None else next(i for i, s in enumerate(scenes) if s["id"] == after_id) + 1
        b = dialogue.clean(beats, [c["id"] for c in x["script"].get("characters", [])]) if beats else [
            {"kind": "line", "speaker": dialogue.NARRATOR, "text_hi": narration_hi.strip(), "emotion": ""}]
        new = {"id": new_id, "narration_hi": narration_hi.strip(), "visual_en": visual_en.strip(),
               "characters": [], "fact_ids": [], "beats": b,
               "space": space if space in dialogue.SPACES else "none"}
        dialogue.sync(new, genres.get(x["settings"].get("genre"))["wpm"])
        scenes.insert(pos, new)
        holder["id"] = new_id
    storage.update(slug, fn)
    _log(slug, f"USER added scene {holder['id']}" + (f" after scene {after_id}" if after_id else " at the start"))
    return holder["id"]


def fill_new_scene(slug: str, scene_id: int) -> None:
    record_voice(slug, [scene_id])
    if storage.load(slug)["stage"] != "voice":
        _replan_scene(slug, scene_id)
    _after_scene_change(slug)


# ======================================================================= resume

def resume(slug: str) -> str:
    """Pick up at the recorded checkpoint, after reconciling the record with the files on disk."""
    changes = []
    storage.update(slug, lambda d: changes.extend(storage.reconcile(d, slug)))
    if changes:
        _log(slug, "Resume: record reconciled with files - " + "; ".join(changes))
    d = storage.load(slug)
    stage = d.get("stage")
    test = d.get("test") or {}
    if stage == "research":
        name, fn = "research", lambda: run_research(slug)
    elif stage == "script" or not d.get("script"):
        name, fn = "script", lambda: write_script(slug)
    elif stage == "voice":
        missing = [sc["id"] for sc in d["script"]["scenes"] if not sc.get("audio")]
        name, fn = "voice", lambda: record_voice(slug, missing or None)
    elif stage == "test_image":
        if not storage.all_shots(d):
            name, fn = "test image", lambda: plan_and_test_image(slug)
        else:
            name, fn = "test image", lambda: _resume_test_image(slug)
    elif stage in ("test_video", "clips") and STILLS_MODE:
        name, fn = "assemble", lambda: assemble(slug)
    elif stage == "images":
        name, fn = "images", lambda: generate_images(slug, pending_images(slug))
    elif stage == "test_video":
        name, fn = "test video", lambda: (make_test_video(slug) if test.get("video") else start_test_video(slug))
    elif stage == "clips":
        name, fn = "videos", lambda: generate_clips(slug, pending_clips(slug))
    elif stage == "review":
        if (d.get("approvals") or {}).get("final", {}).get("status") == "approved":
            name, fn = "finalize", lambda: finalize(slug)
        else:
            name, fn = "assemble", lambda: assemble(slug)
    else:
        return "nothing to resume"
    _log(slug, f"Resumed at checkpoint: stage '{stage}' → {name}")
    submit(slug, name, fn)
    return name


def _resume_test_image(slug: str) -> None:
    d = storage.load(slug)
    t = (d.get("test") or {}).get("image")
    if not t:
        shots = storage.all_shots(d)
        storage.update(slug, lambda x: x.__setitem__("test", {"image": {"shot_id": shots[0]["id"], "n": 0}}))
    chars = [c for c in d["script"].get("characters", []) if not c.get("ref_image")]
    if chars:  # interrupted while drawing character sheets
        plan_chars_only(slug, chars)
    make_test_image(slug)


def plan_chars_only(slug: str, chars: List[dict]) -> None:
    d = storage.load(slug)
    for ch in chars:
        out = _p(slug) / "images" / f"char-{ch['id']}.png"
        gemini.image(f"{d['script']['style_bible']}\n\nCharacter design reference sheet of {ch['description_en']}. "
                     f"Full body, front view and three-quarter view side by side, neutral pose, plain light background.",
                     out)

        def fn_c(data, cid=ch["id"], out=out):
            next(x for x in data["script"]["characters"] if x["id"] == cid)["ref_image"] = storage.rel(out, slug, bust=False)
        storage.update(slug, fn_c)


# ======================================================================= helpers

def _update_shot(slug: str, shot_id: str, **kw) -> None:
    def fn(d):
        storage.find_shot(d, shot_id).update(kw)
    storage.update(slug, fn)


def _parallel(slug: str, ids: List[str], fn, workers: int, label: str, status_key: str) -> None:
    total, done, errors, quota = len(ids), 0, [], None
    _progress(slug, 0, total, f"{label}: 0/{total}")
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(fn, slug, sid): sid for sid in ids}
        for fut in futures:
            sid = futures[fut]
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001 - one failed shot must not kill the rest
                traceback.print_exc()
                errors.append(sid)
                if isinstance(e, QuotaExhausted):
                    quota = e
                _update_shot(slug, sid, **{status_key: "failed", "error": str(e)[:400]})
            done += 1
            _progress(slug, done, total, f"{label}: {done}/{total}")
    if quota:
        raise quota
    if errors:
        _set_job(slug, warnings=f"{len(errors)} failed: {', '.join(errors)} - use Retry on those shots")
