"""Projects: create, list, open, settings, delete (to the trash), resume; long videos made in parts."""
import time
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel

from app.ai import english
from app.studio import branding
from app.studio import channels
from app.media import frame
from app.core import config, costs, language
from app.studio import genres, microdrama
from app import pipeline
from app.studio import series
from app.studio import assets, characters, storage, world
from app.studio import continuity as continuity_check
from app.studio import structure
from app.studio import fixes as fix_gate
from app.studio import readiness
from app.ai import voices
from fastapi import APIRouter
from app.studio import advisor, art_styles, episodes, narrator, paid_steps, policy, preflight, prefs, spend_approval, talking, trash
from app.api.deps import _load, _require_idle, _require_stage, _confirm_replace
from app.api.schemas import ArtStyle, NewProject, PlanRequest, Settings

router = APIRouter()


@router.get("/api/projects")
def projects():
    return storage.list_projects()


@router.post("/api/plan")
def plan_video(body: PlanRequest):
    """The Strategist studies an idea on the New video page: genre, length, research, hooks, structure, titles."""
    from app.ai import strategist
    ch = channels.get(body.channel_id) if body.channel_id else None
    g = genres.normalize(body.genre) if body.genre else ""
    try:
        costs.step.set("content plan")   # per-request context: recorded under "other" on the spend page
        with language.using(body.language or (language.of_channel(ch) if ch else None)):     # EN
            return strategist.plan(body.topic.strip(), body.duration_min, g or "", body.notes,
                                   channels.brief(ch), body.script_text, auto_genre=not g)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"BHIM couldn't plan this right now: {str(e)[:200]}")


@router.post("/api/projects")
def create(body: NewProject):
    return create_project(body)


def create_project(body: NewProject, *, autonomy_job: str = ""):
    if body.approve_usd is not None:
        try:
            spend_approval.check_amount(body.approve_usd)
        except PermissionError as e:
            raise HTTPException(403, str(e)) from e
    fixes = []  # mistakes the studio corrects on its own (shown to the creator by the Advisor)
    ch = channels.get(body.channel_id) if body.channel_id else None
    if body.channel_id and not ch:
        fixes.append(("The chosen channel no longer exists", "The video was created without a channel."))
        body.channel_id = None
    if not genres.is_valid(body.genre):
        new = genres.normalize(body.genre) or (genres.normalize((ch or {}).get("genre")) or genres.DEFAULT_GENRE)
        fixes.append((f"Unknown genre '{body.genre}' → {genres.get(new)['label']}", ""))
        body.genre = new
    g = genres.get(body.genre)
    if not voices.is_valid(body.voice):
        new = genres.default_voice(body.genre)
        fixes.append((f"Voice '{body.voice}' isn't available → {new}", "The best voice for this genre was used."))
        body.voice = new
    # EN: the video's language - asked for, else the language of a known style, else the channel's, else Hindi
    lang = (body.language or language.style_language(body.language_style)
            or (language.of_channel(ch) if ch else language.DEFAULT))
    if lang == language.ENGLISH:
        body.language_style = language.style_for(lang, body.language_style)
        if any(v["id"] == body.voice and v.get("hindi") for v in voices.data()["voices"]):    # a native Hindi voice
            with language.using(lang):
                new = voices.best_for(body.genre) or "Charon"
            fixes.append((f"Voice '{body.voice}' speaks Hindi → {new}", "An English video needs a voice that speaks English."))
            body.voice = new
    own = (body.script_text or "").strip()
    if own and lang == language.HINDI and english.is_english_script(own):     # your own words are narrated as written
        raise HTTPException(400, "This script is in English, and your own script is spoken word for word - the video "
                                 "would be narrated in English. Paste a Hindi script, or enter a topic and put this "
                                 "text under More options → Extra instructions.")
    if own and lang == language.ENGLISH and english.has_hindi(own) and not english.is_english_script(own):
        raise HTTPException(400, "This script is in Hindi, but the video is set to English - your own script is spoken "
                                 "word for word. Paste an English script, or choose a Hindi language style.")
    if own:  # the length comes from the script itself
        from app.ai import intake   # count only what will be spoken (obvious studio notes aren't)
        with language.using(lang):
            words = intake.understand(own, use_ai=False)["spoken_words"] or len(own.split())
        est = words / g["wpm"] + len(own.split("\n\n")) * 0.02
        if est > series.MAX_TOTAL_MIN:
            raise HTTPException(400, f"Your script is about {est:.0f} minutes ({words} words at this genre's pace). "
                                     f"The longest video is {series.MAX_TOTAL_MIN} minutes - please shorten it.")
        if body.duration_min and abs(body.duration_min - est) > max(1.0, est * 0.2):
            fixes.append((f"Length set from your script: about {est:.1f} min",
                          f"You entered {body.duration_min:g} min, but your script reads in about {est:.1f} min."))
        body.duration_min = round(max(0.5, est), 1)
        if body.research is None:
            body.research = False  # your words are used as written - nothing to rewrite from research
    elif not body.duration_min and body.format == microdrama.FORMAT:
        body.duration_min = microdrama.EPISODE_MIN
    elif not body.duration_min:
        body.duration_min = float((ch or {}).get("duration_min") or 3)
        fixes.append((f"No length given → {body.duration_min:g} min", "Change it in Settings if you want another."))
    if isinstance(body.brief, dict) and policy.refused(body.brief.get("safety")):
        raise HTTPException(400, "This topic can't be made under the studio's content rules: "
                                 + "; ".join(policy.refused(body.brief["safety"])))
    mode = body.story_mode if body.story_mode in policy.MODES else (
        (body.brief or {}).get("story_mode") if (body.brief or {}).get("story_mode") in policy.MODES
        else policy.default_mode(body.genre))
    orientation = body.orientation or (ch or {}).get("orientation") or prefs.value("VIDEO_ORIENTATION")
    shot = {"look": body.look or prefs.value("VIDEO_LOOK"), "voices": body.voices or "narrator"}
    micro = body.format == microdrama.FORMAT
    disclaimer = prefs.value("DISCLAIMER_DEFAULT") if body.disclaimer is None else bool(body.disclaimer)
    do_research = policy.MODES[mode]["research"] if body.research is None else body.research
    if autonomy_job:
        do_research = policy.MODES[mode]["research"]
    episode = None
    if body.continue_from:   # a next episode: continue the story, characters and look of an earlier video
        try:
            prev = storage.load(body.continue_from)
        except FileNotFoundError:
            raise HTTPException(400, "The episode to continue from no longer exists")
        if not prev.get("script"):
            raise HTTPException(400, "That video has no script yet - continue from a video that has one")
        episode = episodes.start(prev)
        body.notes = (body.notes.strip() + "\n\n" + episode["notes"]).strip()
        carried = microdrama.carry(prev)          # a micro-drama's next episode is one too, and reads the show notes
        if carried:
            micro = True
            body.notes = (body.notes + "\n\n" + carried["notes"]).strip()
            episode["record"].update(carried["record"])
    if micro:
        md = microdrama.defaults()
        orientation = body.orientation or md["orientation"]
        shot = {"look": body.look or md["look"], "voices": body.voices or md["voices"], "format": microdrama.FORMAT}
    try:                     # checked before anything is created or paid
        cast = characters.chosen(ch["id"] if ch else None, body.character_ids)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if cast:
        body.notes = (body.notes.strip() + "\n\n" + characters.brief(cast)).strip()
    if body.duration_min > config.VIDEO_TARGET_MIN:  # over 15 min: made in parts of ≤ 15 min
        if autonomy_job:
            raise ValueError("Unattended commissioning does not support multipart videos")
        base = {"topic": body.topic.strip(), "settings": {
            "language_style": body.language_style, "language": lang, "audience": body.audience, "notes": body.notes, "voice": body.voice,
            "orientation": orientation, **shot, "pronunciations": {}, "burn_subtitles": bool(prefs.value("BURN_SUBTITLES")), "music_volume": 0.18, "title_card": True,
            "studio": prefs.snapshot(), "story_mode": mode, "disclaimer": disclaimer, "autopilot": body.autopilot,
            "intro_mode": _intro_mode(ch),
            "outro_mode": "channel" if ch and ch.get("outro") else "default",
            "genre": body.genre, "art_style": art_styles.known(body.art_style), "ambience_volume": g["bed"], "channel_id": ch["id"] if ch else None,
            "still_seconds": body.still_seconds or _learned_picture_s(body.genre, ch, orientation)}}
        if episode:
            base["episode"] = episode["record"]
        if costs.enforced() and not own:          # the outline is paid at once, so the amount must be there first
            need = preflight.Prices().hold("outline")
            if body.approve_usd is None or body.approve_usd < need:
                raise HTTPException(409, "A long video starts with a paid outline. Set the most this video may spend "
                                         f"(at least ${need:.2f}) before creating it.")
        with language.using(lang):                 # the outline is written now, in the video's language
            main_slug = series.create(base, body.duration_min, own or None, do_research, body.parts_mode,
                                      approve_usd=body.approve_usd, cast=cast)
        _record_fixes(main_slug, fixes)
        return {"slug": main_slug, "series": True}
    slug = storage.unique_slug(body.topic)
    studio = prefs.snapshot()
    if autonomy_job:
        studio.update(AUTO_SCRIPT_REVIEW=True, INSPECT_PICTURES=True, REUSE_LIBRARY=False)
    storage.create_project(slug, {
        "topic": body.topic.strip(),
        "stage": "research",
        **({"autonomy_job": autonomy_job} if autonomy_job else {}),
        "settings": {"duration_min": body.duration_min, "language_style": body.language_style, "language": lang,
                     "audience": body.audience, "notes": body.notes, "voice": body.voice, "orientation": orientation, **shot,
                     "pronunciations": {}, "burn_subtitles": micro or bool(prefs.value("BURN_SUBTITLES")), "music_volume": 0.18,
                     "studio": studio, "story_mode": mode, "disclaimer": disclaimer, "autopilot": body.autopilot,
                     "intro_mode": _intro_mode(ch),
                     "outro_mode": "channel" if ch and ch.get("outro") else "default",
                     "genre": body.genre, "art_style": art_styles.known(body.art_style), "ambience_volume": g["bed"], "channel_id": ch["id"] if ch else None,
                     "still_seconds": body.still_seconds or _learned_picture_s(body.genre, ch, orientation)},
        "approvals": {},
        "job": {"state": "idle"},
        **({"episode": episode["record"]} if episode else {}),
    })
    characters.place(slug, cast)                  # this video's own copy, before any step is queued
    world.place(slug, ch["id"] if ch else None)
    if body.approve_usd is not None:              # before any step is queued: research can't start ahead of it
        spend_approval.approve(slug, body.approve_usd, confirm=True)
    _record_fixes(slug, fixes)
    if isinstance(body.brief, dict) and body.brief.get("promise") and len(str(body.brief)) < 60_000:
        storage.update(slug, lambda x: x.__setitem__("brief", body.brief))   # planned on the New video page
    if episode:
        storage.log(slug, f"Episode {episode['record']['n']} of «{episode['record']['series_title']}» - continues from "
                          f"projects/{body.continue_from}/ (story, characters, voices and look)")
    if own:
        (storage.project_dir(slug) / "script").mkdir(exist_ok=True)
        (storage.project_dir(slug) / "script" / "source-script.md").write_text(own, encoding="utf-8")
        storage.update(slug, lambda x: x["settings"].__setitem__("own_script", True))
        storage.log(slug, f"Your own script received ({len(own.split())} words, about {body.duration_min} min) - "
                          "saved to script/source-script.md; it is used as written")
    storage.log(slug, (f"Channel: {ch['name']} (its brief, intro/ending and defaults are used)" if ch
                       else "No channel selected - content written for a broad general audience"))
    storage.log(slug, f"Requirements confirmed: genre {g['label']}, duration {body.duration_min} min, "
                      f"style {body.language_style}, voice {body.voice}, audience '{body.audience or 'general'}'")
    if not do_research:
        def fn(x):
            x["research"] = {"skipped": True, "reason": "fiction genre" if g["fiction"] else "creator's choice"}
            x.setdefault("approvals", {})["research"] = {"status": "skipped", "at": time.time(),
                                                         "note": "fiction - no factual research needed" if g["fiction"] else "by user"}
        storage.update(slug, fn)
        storage.log(slug, "Research skipped: " + ("original fiction, nothing to fact-check" if g["fiction"] else "creator's choice"))
    token = costs.autonomy_spend.set(bool(autonomy_job))
    try:
        if do_research:
            pipeline.submit(slug, "research", pipeline.Call("run_research", slug))
        else:
            pipeline.submit(slug, "script", pipeline.Call("write_script", slug))
    finally:
        costs.autonomy_spend.reset(token)
    return {"slug": slug}


def _learned_picture_s(genre: str, ch: Optional[dict], orientation: str) -> float:
    """How long each picture stays on screen: the attention model for this genre and channel (else the default)."""
    if not prefs.value("USE_ATTENTION_MODEL"):
        return float(prefs.value("STILL_SECONDS"))
    try:
        from app.studio import attention
        return float(attention.cached(genre, (ch or {}).get("id") or "", orientation)["picture_s"])
    except Exception:  # noqa: BLE001
        return config.STILL_SECONDS


def _record_fixes(slug: str, fixes: list) -> None:
    if fixes:
        def fn(x):
            for title, detail in fixes:
                advisor.note_autofix(x, title, detail)
        storage.update(slug, fn)
        for title, _ in fixes:
            storage.log(slug, f"Fixed automatically: {title}")


@router.get("/api/projects/{slug}")
def get(slug: str):
    d = _load(slug)
    if storage.all_shots(d) and not d.get("cleaned"):
        d["cost"] = pipeline.cost_estimate(d)
    d["branding"] = branding.project_status(d)
    d["spend_gate"] = spend_approval.brief(slug)
    d["paid_steps"] = paid_steps.brief(d)
    d["advice"] = advisor.review(d)
    if d.get("review"):
        d["review"] = fix_gate.review(d)
    d["locks"] = sorted(assets.locks(slug))
    shown = talking.brief(slug, d) if d.get("script") else None
    if shown:
        d["talking"] = shown
    circle = narrator.brief(slug, d)
    if circle:
        d["narrator_circle"] = circle
    return d


@router.get("/api/projects/{slug}/continuity")
def continuity(slug: str):
    """What a next episode of this video would carry over (shown before you create it)."""
    d = _load(slug)
    if not d.get("script"):
        raise HTTPException(409, "This video has no script yet")
    return episodes.info(d)


@router.get("/api/projects/{slug}/continuity-report")
def continuity_report(slug: str):
    """Mismatches by shot, character and place. Reads only."""
    return continuity_check.report(_load(slug))


@router.get("/api/projects/{slug}/structure")
def screenplay_structure(slug: str):
    """The acts and turns of a long story and what the draft does with them. Reads only."""
    return structure.view(_load(slug))


@router.get("/api/projects/{slug}/microdrama")
def microdrama_view(slug: str):
    """The five-rule story check, the beat table and the show notes of a micro-drama."""
    return microdrama.view(_load(slug))


@router.get("/api/projects/{slug}/storyboard")
def storyboard(slug: str):
    """Every shot's picture with its camera, action and line, to approve before any video is bought."""
    return microdrama.board(slug, _load(slug))


@router.post("/api/projects/{slug}/storyboard/approve")
def approve_storyboard(slug: str, body: dict):
    _load(slug)
    try:
        return microdrama.approve_board(slug, str(body.get("mark") or ""))
    except ValueError as e:
        raise HTTPException(409, str(e))



@router.get("/api/projects/{slug}/readiness")
def production_report(slug: str):
    """Every check and open problem before final approval. Reads only."""
    return readiness.report(_load(slug))


@router.get("/api/projects/{slug}/queue")
def queue(slug: str):
    _load(slug)
    return pipeline.queue_of(slug)


@router.post("/api/projects/{slug}/queue/pause")
def pause_queue(slug: str):
    _load(slug)
    pipeline.pause_queue(slug)
    return pipeline.queue_of(slug)


@router.post("/api/projects/{slug}/queue/continue")
def continue_queue(slug: str):
    _load(slug)
    return {"queued": pipeline.continue_queue(slug), **pipeline.queue_of(slug)}


@router.delete("/api/projects/{slug}/queue/{entry_id}")
def cancel_queued(slug: str, entry_id: str):
    _load(slug)
    if not pipeline.cancel_queued(slug, entry_id):
        raise HTTPException(409, "That step has already started, or is no longer waiting")
    return pipeline.queue_of(slug)


@router.get("/api/projects/{slug}/advice")
def advice(slug: str):
    return {"tips": advisor.review(_load(slug))}


@router.post("/api/projects/{slug}/review-script")
def review_script_now(slug: str):
    """Run the AI check of the current draft again (e.g. after you edited it)."""
    d = _load(slug)
    _require_idle(d)
    _require_stage(d, "script")
    pipeline.submit(slug, "script review", pipeline.Call("review_script", slug))
    return {"ok": True}


@router.delete("/api/projects/{slug}")
def delete(slug: str):
    d = _load(slug)
    _require_idle(d)
    if d.get("part_of") and storage.project_dir(d["part_of"]["id"]).exists():
        raise HTTPException(409, "This is one part of a long video - delete the whole video from its main project.")
    parts = [p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug")]
    waiting = [s for s in [slug, *parts] if storage.project_dir(s).exists() and storage.load(s).get("image_batch")]
    if waiting:
        raise HTTPException(409, "An economy picture batch is still outstanding for this video. Collect it first (Resume), "
                                 "or choose Draw now, so its charge isn't left open.")
    tid = trash.move(slug, parts=parts)  # recoverable for trash.TRASH_DAYS days
    return {"ok": True, "trash_id": tid, "restore_days": trash.TRASH_DAYS}


@router.get("/api/trash")
def trash_list():
    return {"items": trash.items(), "days": trash.TRASH_DAYS}


@router.post("/api/trash/{tid}/restore")
def trash_restore(tid: str):
    try:
        return {"slug": trash.restore(tid)}
    except FileNotFoundError:
        raise HTTPException(404, "Not in the trash")


@router.delete("/api/trash/{tid}")
def trash_purge(tid: str):
    try:
        trash.purge(tid)
    except FileNotFoundError:
        raise HTTPException(404, "Not in the trash")
    return {"ok": True}


@router.post("/api/projects/{slug}/art-style")
def choose_art_style(slug: str, body: ArtStyle):
    """The picture style of this video - of every part, for a long one. Draws nothing; pictures already made stay."""
    d = _load(slug)
    if body.art_style and not art_styles.known(body.art_style):
        raise HTTPException(400, "Unknown picture style")
    main = d["part_of"]["id"] if d.get("part_of") and storage.project_dir(d["part_of"]["id"]).exists() else slug
    parts = [p["slug"] for p in (_load(main).get("series") or {}).get("parts", []) if p.get("slug")]
    slugs = [s for s in [main, *parts] if storage.project_dir(s).exists()]
    for s in slugs:
        _require_idle(_load(s))
    drawn = 0
    for s in slugs:
        storage.update(s, lambda x: art_styles.apply(x, body.art_style))
        drawn += art_styles.drawn(_load(s))
    storage.log(slug, f"Picture style: {art_styles.STYLES[body.art_style][0] if body.art_style else 'Auto'}")
    return {"ok": True, "drawn": drawn}


def _intro_mode(ch: Optional[dict]) -> str:
    if not prefs.value("PLAY_INTRO"):
        return "none"
    return "channel" if ch and ch.get("intro") else "default"


@router.patch("/api/projects/{slug}/settings")
def update_settings(slug: str, body: Settings):
    _load(slug)

    vals = body.model_dump(exclude_none=True)
    if "orientation" in vals:
        cur = _load(slug)
        if vals["orientation"] == frame.of(cur):
            del vals["orientation"]
        elif (cur.get("series") or cur.get("part_of") or cur.get("test") or cur.get("image_batch")
              or any(s.get("image") or s.get("image_status") == "running" for s in storage.all_shots(cur))
              or (cur.get("job") or {}).get("state") == "running" or cur.get("queue")):
            raise HTTPException(409, "The orientation can only change before any picture is drawn (and not on a long "
                                     "video in parts). Make a new video to get the other shape.")
    if "voice" in vals and not voices.is_valid(vals["voice"]):
        raise HTTPException(400, "Unknown voice")
    if "genre" in vals:
        if not genres.is_valid(vals["genre"]):
            raise HTTPException(400, "Unknown genre")
        vals["genre"] = genres.normalize(vals["genre"])
    if "ambience_volume" in vals:
        vals["ambience_volume"] = max(0.0, min(0.8, vals["ambience_volume"]))
    if "music_volume" in vals:
        vals["music_volume"] = max(0.0, min(1.0, vals["music_volume"]))
    if "pronunciations" in vals:  # tidy: no empty or blank entries
        vals["pronunciations"] = {k.strip(): v.strip() for k, v in vals["pronunciations"].items()
                                  if k.strip() and v.strip()}
    if "title_card" in vals or "title_card_text" in vals:
        cur = _load(slug)["settings"]
        if any(cur.get(k, True if k == "title_card" else "") != vals[k] for k in ("title_card", "title_card_text") if k in vals):
            storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    if "image_mode" in vals and vals["image_mode"] not in ("economy", "now"):
        raise HTTPException(400, "Pictures: economy or now")
    if vals.get("image_mode") == "economy" and not config.ECONOMY_BATCHES:
        raise HTTPException(409, config.ECONOMY_OFF)
    if "story_mode" in vals and vals["story_mode"] not in policy.MODES:
        raise HTTPException(400, "Unknown story type")
    if "disclaimer" in vals:   # the finished video must be re-assembled to add or drop the clip
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    if "sfx_volume" in vals:
        vals["sfx_volume"] = max(0.0, min(1.5, vals["sfx_volume"]))
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    if "channel_id" in vals:
        ch = channels.get(vals["channel_id"]) if vals["channel_id"] else None
        if vals["channel_id"] and not ch:
            raise HTTPException(400, "Unknown channel")
        vals["channel_id"] = ch["id"] if ch else None   # "" = no channel
        cur = _load(slug)["settings"]
        for k in ("intro", "outro"):  # the channel's intro/ending replace the previous choice
            if f"{k}_mode" in vals or _joined_part(slug):   # a joined part's stay off: added once to the whole video
                continue
            if ch and ch.get(k):
                vals[f"{k}_mode"] = "channel"
            elif cur.get(f"{k}_mode") == "channel":
                vals[f"{k}_mode"] = "default"
    if vals.get("intro_mode") not in (None, "default", "custom", "channel", "none") or \
            vals.get("outro_mode") not in (None, "default", "custom", "channel", "none", "same_as_intro"):
        raise HTTPException(400, "Invalid intro/ending option")

    def fn(d):
        for k, v in vals.items():
            d["settings"][k] = v
    if "channel_id" in vals:
        _channel_to_long_video(slug, vals["channel_id"])
    if "still_seconds" in vals:   # one picture pace for a whole long video (used by images not drawn yet)
        for other in _long_video_slugs(slug):
            storage.update(other, lambda x: x["settings"].__setitem__("still_seconds", vals["still_seconds"]))
    return storage.update(slug, fn)["settings"]


def _long_video_slugs(slug: str) -> list:
    """The other projects of the same long video (main project and parts), without `slug`."""
    d = _load(slug)
    main = d["part_of"]["id"] if d.get("part_of") else slug if d.get("kind") == "series" else None
    if not main or not storage.project_dir(main).exists():
        return []
    slugs = [main] + [p["slug"] for p in storage.load(main).get("series", {}).get("parts", []) if p.get("slug")]
    return [s for s in slugs if s != slug and storage.project_dir(s).exists()]


def _channel_to_long_video(slug: str, channel_id: Optional[str]) -> None:
    """A long video has ONE channel: chosen on the whole video or any part, it goes to the main project (with the
    channel's intro/ending, added once to the complete video) and to every part (whose intro/ending stay off)."""
    d = _load(slug)
    main = d["part_of"]["id"] if d.get("part_of") else slug if d.get("kind") == "series" else None
    if not main or not storage.project_dir(main).exists():
        return
    m = storage.load(main)
    ch = channels.get(channel_id) if channel_id else None
    if main != slug:
        def fm(x):
            x["settings"]["channel_id"] = channel_id
            for k in ("intro", "outro"):
                if ch and ch.get(k):
                    x["settings"][f"{k}_mode"] = "channel"
                elif x["settings"].get(f"{k}_mode") == "channel":
                    x["settings"][f"{k}_mode"] = "default"
        storage.update(main, fm)
    own_videos = series.is_episodes(m.get("series"))        # episodes: every part has the channel's intro/ending
    for p in (m.get("series") or {}).get("parts", []):
        if p.get("slug") and p["slug"] != slug and storage.project_dir(p["slug"]).exists():
            def fp(x):
                x["settings"]["channel_id"] = channel_id
                if own_videos:
                    for k in ("intro", "outro"):
                        if ch and ch.get(k):
                            x["settings"][f"{k}_mode"] = "channel"
                        elif x["settings"].get(f"{k}_mode") == "channel":
                            x["settings"][f"{k}_mode"] = "default"
            storage.update(p["slug"], fp)


def _joined_part(slug: str) -> bool:
    """A part of a long video that is joined into one video (its intro/ending are added once, to the whole)."""
    d = _load(slug)
    if not d.get("part_of") or not storage.project_dir(d["part_of"]["id"]).exists():
        return False
    return not series.is_episodes(storage.load(d["part_of"]["id"]).get("series"))


@router.post("/api/projects/{slug}/stop")
def stop(slug: str):
    """Stop the running step and anything queued (for a long video: in every part). Nothing more is spent;
    finished work is kept and Resume continues from the same point."""
    d = _load(slug)
    slugs = [slug] + [p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug")]
    out = {s: pipeline.stop(s) for s in slugs if s == slug or (storage.PROJECTS_DIR / s / 'project.json').exists()}
    return {"stopped": any(r["stopped"] for r in out.values()), "projects": out}


def resume(slug: str, paid: bool = False):
    """Resume for chat and BHIM: free work only."""
    d = _load(slug)
    _require_idle(d)
    return {"resumed": pipeline.resume(slug, paid=paid)}


def _clip_price(slug: str, d: dict) -> str:
    cost = pipeline.cost_estimate(d) if storage.all_shots(d) else {"usd": 0, "clips_to_make": 0}
    text = (f"Resume makes paid AI video: {cost['clips_to_make']} clip(s), about ${cost['usd']:.2f} "
            "(more if a clip has to be made again).")
    brief = spend_approval.brief(slug)
    if brief:
        text += (" You have not approved an amount for this video." if brief["approved_usd"] is None else
                 f" Approved for this video: ${brief['approved_usd']:.2f}, of which ${costs.video_counted(costs.video_of(slug)):.2f} "
                 "is counted.")
    return text


@router.post("/api/projects/{slug}/resume")
def resume_button(slug: str, confirm: bool = False):
    """Your own Resume. Where the next step buys AI video, the price is shown first and nothing starts until you agree."""
    d = _load(slug)
    if d.get("stage") in ("test_video", "clips") and not config.STILLS_MODE and not confirm:
        raise HTTPException(409, _clip_price(slug, d))
    return resume(slug, paid=True)


class PublishAs(BaseModel):
    mode: str


@router.post("/api/projects/{slug}/publish-as")
def publish_as(slug: str, body: PublishAs):
    """A long video: each part as its own episode, or all parts joined into one video."""
    d = _load(slug)
    if d.get("kind") != "series":
        raise HTTPException(409, "Only a video made in parts can change this")
    try:
        series.set_publish_as(slug, body.mode)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@router.post("/api/projects/{slug}/reopen")
def reopen(slug: str):
    """Re-open an approved video for editing: back to the review step with every working file in place. Edit scenes,
    voice or images, re-assemble and approve again (the YouTube kit and thumbnails are then made again).
    A part of a long video re-opens the long video too: merge again once the part is approved."""
    d = _load(slug)
    _require_idle(d)
    if d.get("kind") == "series":
        raise HTTPException(409, "A long video is edited part by part - open the part you want to change and re-open "
                                 "it; after approving it, merge the parts again.")
    if d.get("stage") != "done":
        raise HTTPException(409, "This video isn't approved yet - it can already be edited.")
    if d.get("cleaned"):
        raise HTTPException(409, "This video was approved before working files were kept: its images, clips and voice "
                                 "were deleted then, so it can't be re-opened. Make it again, or make the next episode.")

    def fn(x):
        x["stage"] = "review"
        x["settings"]["autopilot"] = False        # re-opened to edit by hand
        (x.get("approvals") or {}).pop("final", None)
    storage.update(slug, fn)
    storage.log(slug, "Re-opened for editing by the creator (back to review; approve again when done)")
    part = d.get("part_of")
    if part and storage.project_dir(part["id"]).exists():
        def fm(m):
            for p in m["series"]["parts"]:
                if p["k"] == part["k"]:
                    p["status"] = "making"
                elif p["status"] == "joined":
                    p["status"] = "done"
            if m.get("stage") in ("review", "done"):
                m["stage"] = "parts"                      # merge again after the part is approved
                m["series"].pop("full_video", None)
                (m.get("approvals") or {}).pop("final", None)
        storage.update(part["id"], fm)
        storage.log(part["id"], f"Part {part['k']} re-opened for editing - merge the parts again after approving it")
    return {"ok": True}


@router.post("/api/projects/{slug}/parts/{k}/start")
def start_part(slug: str, k: int):
    d = _load(slug)
    if d.get("kind") != "series":
        raise HTTPException(409, "This video is not made in parts.")
    why = series.can_start(d, k)
    if why:
        raise HTTPException(409, why)
    return {"slug": series.start_part(slug, k)}


@router.post("/api/projects/{slug}/parts/no-full-video")
def no_full_video(slug: str):
    """"No long video needed": the long video is complete with its parts. Free, and it can be undone."""
    d = _load(slug)
    _require_idle(d)
    if d.get("kind") != "series":
        raise HTTPException(409, "This video is not made in parts.")
    try:
        series.skip_full_video(slug)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"ok": True}


@router.post("/api/projects/{slug}/parts/want-full-video")
def want_full_video(slug: str):
    d = _load(slug)
    _require_idle(d)
    if d.get("kind") != "series":
        raise HTTPException(409, "This video is not made in parts.")
    try:
        series.want_full_video(slug)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"ok": True}


@router.post("/api/projects/{slug}/parts/merge")
def merge_parts(slug: str, replace: bool = False):
    d = _load(slug)
    _require_idle(d)
    if d.get("kind") != "series":
        raise HTTPException(409, "This video is not made in parts.")
    why = series.can_merge(d)
    if why:
        raise HTTPException(409, why)
    _confirm_replace(d, replace)            # Autopilot and BHIM never pass replace, so they can't replace one
    pipeline.submit(slug, "complete video", pipeline.Call("app.studio.series:build_complete", slug, replace=replace))
    return {"ok": True}
