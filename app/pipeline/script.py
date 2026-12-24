"""Step 2 - the Hindi script (written from research or adapted from the creator's own script)."""
import time
from typing import Optional

from app.core import language
from app.media import frame
from app.intelligence import predictions
from app.studio import cinema, microdrama
from app.studio import dialogue
from app.studio import fixes, part_labels
from app.studio.fixes import scene_hash
from app.studio import art_styles, genres
from app.ai import llm
from app.studio import characters, series
from app.studio import lessons
from app.studio import playbook, storage, structure
from app.core.errors import QuotaExhausted
from app.pipeline.jobs import _channel_brief, _log, _p, _progress, _set_job, delete_rejected, ensure_brief


def splice_scenes(script: dict, ids: list, blocks: list) -> dict:
    """A copy of the script where each run of the given scenes is replaced by the rewritten scenes and every other scene is
    exactly as it was (so work you did by hand elsewhere is kept). Raises ValueError when the rewrite cannot be trusted."""
    want = llm.scene_blocks(ids)
    if len(blocks) != len(want):
        raise ValueError("the rewrite did not return every section that was asked for")
    known = {c["id"] for c in script.get("characters", [])}
    by_first = {}
    for blk, new in zip(want, blocks, strict=False):
        if (new.get("first"), new.get("last")) != (blk[0], blk[-1]) or not new.get("scenes"):
            raise ValueError("the rewrite does not match the sections that were asked for")
        old_words = sum(len((sc.get("narration_hi") or "").split()) for sc in script["scenes"] if sc["id"] in blk)
        new_words = sum(len(" ".join(b.get("text_hi", "") for b in sc.get("beats", []) if b.get("kind") == "line").split())
                        for sc in new["scenes"])
        if new_words == 0 or (old_words and not 0.3 <= new_words / old_words <= 3.0):
            raise ValueError(f"scenes {blk[0]}-{blk[-1]} came back {new_words} words instead of about {old_words}")
        for sc in new["scenes"]:
            unknown = (set(sc.get("characters") or []) | {b.get("speaker") for b in sc.get("beats", []) if b.get("kind") == "line"}) \
                - known - {dialogue.NARRATOR, "", None}
            if unknown:
                raise ValueError(f"the rewrite uses characters that are not in the story: {', '.join(sorted(unknown))}")
        by_first[blk[0]] = (blk, new["scenes"])
    out, skip = [], set()
    for sc in script["scenes"]:
        if sc["id"] in skip:
            continue
        if sc["id"] in by_first:
            blk, new = by_first[sc["id"]]
            out.extend(new)
            skip.update(blk)
        else:
            out.append(sc)
    return {**script, "scenes": out}


def write_script(slug: str, feedback: str = "", scenes: Optional[list] = None) -> None:
    ensure_brief(slug)
    d = storage.load(slug)
    s = d["settings"]
    script_trials = (d.get("learning_exposure") or {}).get("script_lessons") or []
    source = _p(slug) / "script" / "source-script.md"
    art = art_styles.instruction(s.get("art_style", ""))
    scoped = bool(feedback and scenes and d.get("script")
                  and all(any(sc["id"] == i for sc in d["script"]["scenes"]) for i in scenes))
    if source.exists() and not scoped:  # the creator's own script: keep their words, add the production layer
        _progress(slug, 0, 1, "BHIM is reading your script: what to speak, what is an instruction…")
        from app.ai import intake
        und = intake.understand_cached(source)
        notes = s.get("notes", "")
        g_line = "From your script: " + " ".join(und["global"])
        if und["global"] and g_line not in notes:   # whole-video instructions → the project's instructions, not the voice
            notes = (notes + "\n" + g_line).strip()
        _record_intake(slug, und, notes)
        script = llm.adapt_script(und["text"], s["language_style"], genre=s.get("genre", ""),
                                  notes=f"{notes}\n\n{art}".strip(), channel_brief=_channel_brief(d), feedback=feedback,
                                  on_progress=lambda m: _progress(slug, 0, 1, m))
        chk = script.get("source_check") or {}
        _log(slug, f"Your script adapted: {chk.get('words_kept', 0):.1%} of your words kept"
                   + (f"; parts narrated exactly as written: {[c['part'] for c in chk.get('parts', []) if c['fallback']]}"
                      if any(c["fallback"] for c in chk.get("parts", [])) else ""))
    elif scoped:
        # only these scenes are rewritten; the others stay exactly as they are, and the new ones must join them without a seam
        _progress(slug, 0, 1, f"Gemini is rewriting scene{'s' if len(scenes) > 1 else ''} {', '.join(map(str, sorted(set(scenes))))} only…")
        blocks = llm.revise_scenes(d["script"], scenes, feedback, genre=s.get("genre", ""), language_style=s["language_style"])
        try:
            script = splice_scenes(d["script"], scenes, blocks)
        except ValueError as e:
            _log(slug, f"Section rewrite not used: {e}. The draft is unchanged - try again or ask for a whole-script rewrite")
            raise RuntimeError(f"The rewrite of those scenes could not be joined safely ({e}). Your draft is unchanged.") from e
    else:
        _progress(slug, 0, 1, f"Gemini is writing the {language.name()} script…" if not feedback else "Gemini is revising the script…")
        research = None if (d.get("research") or {}).get("skipped") else d.get("research")
        from app.studio import calibration
        asked = calibration.words_to_ask(int(s["duration_min"] * genres.get(s.get("genre"))["wpm"]), s.get("genre", ""))
        channel_brief = _channel_brief(d, "script")
        script_trials = playbook.trial_exposures(s.get("channel_id"), channel_brief)
        script = llm.generate_script(
            topic=d["topic"], duration_min=s["duration_min"], language_style=s["language_style"],
            audience=s.get("audience", ""), research_brief=research, notes=f'{s.get("notes", "")}\n\n{art}'.strip(),
            previous=_script_for_llm(d.get("script")) if feedback else None, feedback=feedback,
            genre=s.get("genre", ""), channel_brief=channel_brief,
            **_structure(d),
        )
        if not feedback:        # a fresh first draft: how many words came back for the words ASKED (the AI's own habit, so the
            calibration.record_length(s.get("genre", ""), asked,           # correction never cancels itself out)
                                      sum(len((sc.get("narration_hi") or "").split()) for sc in script.get("scenes", [])))
    script = series.inherit_script(d, script)  # a later part of a long video: same look, same characters
    if cinema.no_narrator(d) and (left := cinema.narrator_lines(script)):
        _log(slug, f"This video was to have no narrator, but {left} line(s) are still narrated. Edit them on the script "
                   "step, or ask for a rewrite, before approving.")
    script = characters.apply(d, script)       # characters you chose from the channel's library
    if art:     # the chosen picture style; a look you edited on the script step stays through later rewrites
        script["style_bible"] = (d.get("script") or {}).get("style_bible") or art_styles.bible(s["art_style"])
    if (d.get("script") or {}).get("style_auto"):       # so that choosing Auto later can still put it back
        script["style_auto"] = d["script"]["style_auto"]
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
    for added in part_labels.apply(d, script, g["wpm"]):     # released in parts: say which part, in title and voice
        _log(slug, f"Part line added to the narration: {added}")

    if feedback and d.get("script") and fixes.fingerprint(script) == fixes.fingerprint(d["script"]):
        _keep_draft(slug, d, feedback, scenes)     # nothing came of it: no new draft, and no second paid check
        return
    version = d.get("script_version", 0) + 1
    if feedback and d.get("script_version"):  # the previous draft was rejected → delete it
        delete_rejected(slug, f"script/script-draft-{d['script_version']:02}.md", f"script draft v{d['script_version']}")
    draft = _p(slug) / "script" / f"script-draft-{version:02}.md"
    draft.write_text(script_markdown(script, d.get("research")), encoding="utf-8")

    def fn(data):
        data["script"] = script
        if script_trials or data.get("learning_exposure"):
            data.setdefault("learning_exposure", {})["script_lessons"] = script_trials
        if source.exists():     # which scenes no longer carry your own words (a re-adapt starts from your script again)
            data["words_changed"] = sorted({*data.get("words_changed", []), *scenes}) if scoped else []
        data["script_version"] = version
        data["stage"] = "script"
        if feedback:     # what was asked for, so the next check knows what is already dealt with
            data["revisions"] = [*data.get("revisions", []), {"v": version, "feedback": feedback[:2500],
                                                              "scenes": sorted(set(scenes or []))}][-8:]
        data.setdefault("log", []).append({"at": time.time(), "event": f"Script draft v{version} written"
                                           + (f" (feedback: {feedback[:150]})" if feedback else "")})
    storage.update(slug, fn)
    if not source.exists():          # mistakes in your own words are not the AI's to learn from
        lessons.from_script(storage.load(slug))
    from app.studio import prefs
    if prefs.for_video(storage.load(slug), "AUTO_SCRIPT_REVIEW") and len(storage.load(slug).get("revisions") or []) < MAX_AUTO_CHECKS:
        review_script(slug)         # as when this video was created; after a few rewrites it waits to be asked (Advisor: "Check this draft")


def _keep_draft(slug: str, d: dict, feedback: str, scenes: Optional[list]) -> None:
    """A rewrite that came back the same: keep the draft and its check, and remember that this was asked."""
    said = ("The rewrite changed nothing, so your draft stays as it is and was not checked again. These points will not "
            "be offered again - change them by hand if you still want them.")

    def fn(data):
        data["revisions"] = [*data.get("revisions", []), {"v": d.get("script_version"), "feedback": feedback[:2500],
                                                          "scenes": sorted(set(scenes or [])), "unchanged": True}][-8:]
        data["stage"] = "script"
        data.setdefault("log", []).append({"at": time.time(), "event": said})
    storage.update(slug, fn)
    _set_job(slug, warnings=said)


def _record_intake(slug: str, und: dict, notes: str) -> None:
    """Keep what BHIM separated (shown on the Script step) and log it."""
    summary = {"directions": und["directions"][:200], "global": und["global"], "headings": und["headings"][:100],
               "ai": und["ai"], "source_words": und["source_words"], "spoken_words": und["spoken_words"]}

    def fn(x):
        x["script_intake"] = summary
        x["settings"]["notes"] = notes
    storage.update(slug, fn)
    n = len(und["directions"]) + len(und["global"]) + len(und["headings"])
    if n:
        _log(slug, f"BHIM read your script: {len(und['directions'])} instructions used as directions, "
                   f"{len(und['headings'])} headings, {len(und['global'])} whole-video instructions - none of them spoken"
                   + ("" if und["ai"] else " (AI unavailable: only obvious notes were separated)"))


def _structure(d: dict) -> dict:
    """The acts and turns of a long story, added to the script and review calls (nothing for short or factual videos)."""
    text = structure.brief(structure.for_project(d))
    return {"structure": text} if text else {}


def review_script(slug: str) -> None:
    """The Advisor's AI check of the current draft (one light text call). Suggestions only; never blocks."""
    d = storage.load(slug)
    _progress(slug, 1, 1, "Checking the draft for facts, safety, hook and pronunciation…")
    done = [x["feedback"] for x in d.get("revisions", [])]
    rounds = len(done)
    passed = set(d.get("passed_scenes") or [])                    # scenes a check already found fine, and nobody has changed since
    ok_ids = [sc["id"] for sc in d["script"]["scenes"] if scene_hash(sc) in passed]
    try:
        r = llm.review_script(d["script"], d["settings"].get("genre", ""), d["settings"],
                              None if (d.get("research") or {}).get("skipped") else d.get("research"),
                              channel_brief=_channel_brief(d) + _calibration(d) + fixes.locked_note(d), already_done=done, passed_scenes=ok_ids,
                              micro=microdrama.review_brief(d), **_structure(d))
    except QuotaExhausted:
        raise
    except Exception as e:  # noqa: BLE001 - a failed review must never cost the creator the draft
        _log(slug, f"Script review skipped: {str(e)[:150]}")
        return
    issues = converge(r.get("issues", []), done, (d.get("review") or {}).get("issues", []), passed_ids=ok_ids)
    fixed = fixes.fixed_by_studio(d)
    issues = fixes.stamp(d["script"], [x for x in issues if not fixes.locked(fixed, x)])
    impact = dict(r.get("impact") or {})
    if impact.get("drop_risks"):
        impact["drop_risks"] = fixes.stamp(d["script"], [x for x in impact["drop_risks"] if not fixes.locked(fixed, x)])
    flagged = {i.get("scene_id") for i in r.get("issues", [])}      # anything the checker raised is not "fine"
    newly = [scene_hash(sc) for sc in d["script"]["scenes"] if sc["id"] not in flagged]

    def remember(x):
        x["passed_scenes"] = list(dict.fromkeys([*(x.get("passed_scenes") or []), *newly]))[-600:]
    storage.update(slug, remember)
    storage.update(slug, lambda x: x.__setitem__("review", {"version": d.get("script_version"), "at": time.time(),
                                                           "summary": r.get("summary", ""), "round": rounds,
                                                           "issues": issues,
                                                           **({"release_issues": [i for i in r["issues"] if i.get("category")
                                                               in ("safety", "facts", "youtube_policy")]}
                                                              if d.get("autonomy_job") and "issues" in r else {}),
                                                           "impact": impact,
                                                           "flags": r.get("flags") or [],
                                                           **({"structure": r["structure"]} if r.get("structure") else {}),
                                                           **({"micro": r["micro"]} if r.get("micro") else {})}))
    predictions.record(slug, r.get("impact") or {})           # kept as it stands once the video is published
    _log(slug, f"Script reviewed: {len(issues)} suggestion(s)" + (f" ({len(r.get('issues', [])) - len(issues)} repeats or "
         "minor points left out)" if len(r.get("issues", [])) > len(issues) else ""))
    try:
        from app.studio import quality
        quality.remember_failures(storage.load(slug))        # free: real examples of what went wrong, for later checks
    except Exception as e:  # noqa: BLE001 - keeping examples never matters more than the draft
        _log(slug, f"Examples not kept: {str(e)[:100]}")


MAX_AUTO_CHECKS = 4          # rewrites after which the automatic check stops (a check can still be asked for)
MAX_ISSUES = (8, 5, 3)       # how many suggestions a first, second and later check may show


def _same(a: str, b: str) -> bool:
    import difflib
    a, b = a.lower().strip(), b.lower().strip()
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() > 0.6


def converge(issues: list, applied: list, earlier: list, passed_ids: Optional[list] = None) -> list:
    """Make the list shrink as the draft improves (free, no AI): leave out a point that was already applied or already
    shown for an earlier draft and not repeated verbatim as important; after the first revision only real problems
    (not "info" polish) are shown; each round shows fewer, most important first."""
    rounds = len(applied)
    seen = [x.get("problem", "") for x in earlier]
    rank = {"important": 0, "warn": 1, "info": 2}
    keep = []
    for x in sorted(issues, key=lambda i: rank.get(i.get("severity"), 2)):
        p = x.get("problem", "")
        if any(p and p[:60] in fb for fb in applied):
            continue                                              # the creator already asked for exactly this
        if x.get("severity") != "important" and any(_same(p, q) for q in seen if q):
            continue                                              # shown before for the last draft: not a new finding
        if rounds >= 1 and x.get("severity") == "info" and x.get("category") not in ("safety", "youtube_policy"):
            continue
        if x.get("scene_id") in (passed_ids or []) and not (x.get("severity") == "important"
                                                           and x.get("category") in ("safety", "facts", "youtube_policy")):
            continue                              # this exact scene was checked before and nobody changed it: not a new finding
        if rounds >= 2 and not x.get("scene_id") and x.get("severity") != "important":
            continue                              # whole-script opinions stop once the draft has been rewritten a few times
        keep.append(x)
    return keep[:MAX_ISSUES[min(rounds, len(MAX_ISSUES) - 1)]]


def _calibration(d: dict) -> str:
    """Tells the checker how far off its guesses were, measured on YouTube. It is asked to be stricter, not to lower the
    percentage itself: the studio corrects that number, and doing both would take the miss off twice."""
    try:
        from app.intelligence import calibration as outcomes
        got = outcomes.report((d.get("settings") or {}).get("channel_id"), frame.of(d))
    except Exception:  # noqa: BLE001 - a missing figure never blocks a check
        return ""
    miss = got["shift"]
    if miss is None or abs(miss) < outcomes.WORTH_RAISING:
        return ""
    way = "too high" if miss < 0 else "too low"
    text = (f"\n\nCALIBRATION: on {got['videos']} published videos your guess of the share watched was about "
            f"{abs(miss):.0f} points {way}. Still give your honest avg_view_percent (the studio corrects that number itself)")
    if miss < 0:
        text += (", but be much stricter in the scores: name every place a viewer may leave, and give an overall score of "
                 "80 or more only when no such place is left")
    return text + "."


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
        out += [f"## {language.pick('दृश्य', 'Scene')} {sc['id']}  ({int(t // 60)}:{int(t % 60):02} · ~{est:.0f}s)", "",
                dialogue.transcript(sc, names), "",
                f"> Visual: {sc['visual_en']}", ""]
        if sc.get("fact_ids"):
            out += ["Sources: " + "; ".join(f"{fid} ({', '.join(facts[fid]['source_ids'])})" if fid in facts else fid
                                           for fid in sc["fact_ids"]), ""]
        t += est
    return "\n".join(out)
