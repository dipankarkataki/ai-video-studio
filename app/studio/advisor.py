"""The Advisor: looks at a project and tells the creator what they may have missed, what looks wrong, and how to
fix it - with a one-click action where there is one.

- Rule checks are free (no AI calls) and run every time a project is opened.
- The AI script review (pipeline.script.review_script) runs once per draft; its findings are shown here too.
- Safe, mechanical problems are fixed automatically (recorded in project["autofixes"] and shown here).
- Nothing here approves, blocks or spends anything: the approval flow stays with the creator.
"""
import re
import shutil
import time
from typing import List, Optional

from app.core import language
from app.core import config, costs
from app.studio import fixes, genres, storage

LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]{2,}")
LONG_SCENE_WORDS = 130          # longer than this → one picture on screen for ~1 minute
MIN_FREE_GB = 5


def _a(label: str, method: str, url: str, body: Optional[dict] = None, confirm: str = "") -> dict:
    return {"label": label, "method": method, "url": url, "body": body, "confirm": confirm}


def _tip(tips: list, level: str, title: str, detail: str = "", action: Optional[dict] = None, key: str = "") -> None:
    tips.append({"key": key or title, "level": level, "title": title, "detail": detail, "action": action})


def _fix_request(issues: List[dict]) -> str:
    """The script check's suggestions as revision feedback: apply these, keep everything else."""
    lines = [f"- {'Scene ' + str(x['scene_id']) if x.get('scene_id') else 'Whole script'}: {x['problem']} "
             f"-> {x['suggestion']}" for x in issues]
    return ("Apply these fixes from the script check, and keep everything else as it is:\n" + "\n".join(lines))[:4000]


def _scoped(feedback: str, scenes) -> dict:
    """The body of a script fix: only `scenes` are rewritten (empty = the whole script)."""
    return {"feedback": feedback, "scenes": sorted({int(i) for i in scenes if i}) if all(scenes) else []}


def _spoken_words(d: dict) -> int:
    return sum(len((sc.get("narration_hi") or "").split()) for sc in (d.get("script") or {}).get("scenes", []))


def _protect_own_words(tips: list) -> None:
    """For your own script: a fix that names scenes says it will change your words there; a point about the whole
    script gets no button (a whole-script pass keeps your words, so it could never apply it)."""
    for t in tips:
        a = t["action"]
        if not a or not a["url"].endswith("/script/revise"):
            continue
        ids = (a["body"] or {}).get("scenes")
        if ids:
            a["confirm"] = (f"This changes YOUR OWN WORDS in scene{'s' if len(ids) > 1 else ''} "
                            f"{', '.join(map(str, ids))}. Every other scene stays exactly as it is. Continue?")
        else:
            t["action"] = None
            t["detail"] = f"{t['detail']} This is about your whole script: edit it by hand if you agree.".strip()


def _drop_asked(tips: list, d: dict) -> None:
    """One paid attempt per point, for every button that asks for a rewrite (the rule checks too)."""
    revisions = d.get("revisions") or []
    for t in tips:
        a = t["action"]
        if not a or not a["url"].endswith("/script/revise"):
            continue
        asked = fixes.points((a["body"] or {}).get("feedback", ""))
        if all(fixes.tried(revisions, scene, text) for scene, text in asked):
            t["action"] = None
            t["detail"] = f"{t['detail']} {fixes.TRIED}".strip()


def review(d: dict) -> List[dict]:
    """All current suggestions for this project, most important first."""
    slug, s, stage = d["slug"], d.get("settings") or {}, d.get("stage")
    P = f"/api/projects/{slug}"
    g = genres.get(s.get("genre"))
    script = d.get("script") or {}
    scenes = script.get("scenes", [])
    job = d.get("job") or {}
    tips: list = []
    own = bool(s.get("own_script"))       # your own words: only a fix that names its scenes can change them

    # ---- paid video requests that may have been charged: nothing is sent again until the creator has checked
    for r in costs.unresolved(slug):
        url, rid = f"/api/video-requests/{r['request_id']}/resolve", r["request_id"]
        what = f"shot {r['shot']}" if r.get("shot") else "a clip"
        _tip(tips, "error", f"AI video for {what} may have been charged (about ${r.get('est_usd', 0):.2f})",
             "Look at your Google billing. It will not be sent again until you say what you found.",
             _a("It was charged - allow a new try", "POST", url, {"charged": True},
                "This only unlocks the shot. Making the clip again is a second paid request. Continue?"), f"video-{rid}")
        _tip(tips, "info", f"…or, if Google did not charge for {what}", "This removes its estimate from your spend.",
             _a("It was not charged - allow a new try", "POST", url, {"charged": False},
                "Only choose this if your billing shows no charge. Continue?"), f"video-free-{rid}")

    # ---- something failed or paused
    if job.get("state") == "error":
        _tip(tips, "error", "The last step stopped with an error", job.get("message", ""),
             _a("Resume", "POST", f"{P}/resume"), "job")
    elif job.get("state") == "paused":
        _tip(tips, "warn", "Paused: the AI quota or rate limit was reached", job.get("message", ""),
             _a("Resume", "POST", f"{P}/resume"), "job")
    elif job.get("state") == "stopped":
        _tip(tips, "info", f"You stopped '{job.get('name', 'a step')}'", "Finished work is kept. Resume continues "
             "from the same point; nothing is spent until then.", _a("Resume", "POST", f"{P}/resume"), "job")

    # ---- long video: what the creator can do next
    if d.get("kind") == "series" and stage != "done":
        from app.studio import series
        nxt = next((p["k"] for p in d["series"]["parts"] if not p.get("slug")), None)
        if nxt and series.can_start(d, nxt) is None:
            _tip(tips, "info", f"Part {nxt} can be started now",
                 "It continues from the previous part and keeps the same voices, characters and look.",
                 _a(f"▶ Start part {nxt}", "POST", f"{P}/parts/{nxt}/start"), "series-next")
        if series.can_merge(d) is None and not series.is_episodes(d.get("series")):
            _tip(tips, "info", "All parts are approved - you can create the full video", "",
                 series.merge_action(d, "🔗 Create full video", "Create the full video? The parts are joined on your computer. Its upload title, description and thumbnail use a small paid AI call."),
                 "series-merge")

    # ---- research
    if g.get("fiction") is False and (d.get("research") or {}).get("skipped") and stage not in ("done",):
        _tip(tips, "warn", f"Facts are not web-checked ({g['label']} is a factual genre)",
             "Research was skipped, so names, dates and numbers in the script come from the AI's memory. "
             "Read them carefully, or ask the Video Assistant to check specific claims.", key="research")

    # ---- script length vs the target
    if scenes and stage == "script" and not s.get("own_script"):
        est = _spoken_words(d) / max(1, g["wpm"])
        target = float(s.get("duration_min") or 0)
        if target and not 0.75 <= est / target <= 1.3:
            longer = est < target
            _tip(tips, "warn", f"The script is about {est:.1f} min, but you asked for {target:g} min",
                 "The final video will be noticeably " + ("shorter" if longer else "longer") + " than planned.",
                 _a("Ask for a " + ("longer" if longer else "shorter") + " draft", "POST", f"{P}/script/revise",
                    {"feedback": f"Make the script about {target:g} minutes long "
                                 f"(≈{int(target * g['wpm'])} {language.NAMES[language.of_settings(s)]} words); it is about {est:.1f} minutes now."}),
                 "length")

    # ---- words the Hindi voice may say wrong (an English voice reads them as they are)
    if scenes and stage in ("script", "voice") and language.of_settings(s) != "en":
        latin = sorted({w for sc in scenes for w in LATIN_WORD.findall(sc.get("narration_hi") or "")}
                       - set((s.get("pronunciations") or {}).keys()))
        if latin:
            _tip(tips, "info", f"{len(latin)} English word(s) in the Hindi script",
                 "The Hindi voice may mispronounce them: " + ", ".join(latin[:12])
                 + ". Add a Devanagari spelling under Settings → Pronunciations if one sounds wrong.", key="latin")

    # ---- free script lint: the mistakes the writer is told not to make
    if scenes and stage == "script":
        from app.studio import quality
        lint = [x for x in quality.script_lint(script, language.of_settings(s)) if x["kind"] != "latin_in_speech"
                and not (x["kind"] == "scene_length" and "long time" in x["detail"])]   # "Split them" covers long scenes
        if lint:
            lines = [f"{'Scene ' + str(x['scene']) + ': ' if x['scene'] else ''}{x['detail']}" for x in lint[:8]]
            _tip(tips, "info", f"Script check: {len(lint)} thing(s) to tidy", " · ".join(lines),
                 _a("Fix these", "POST", f"{P}/script/revise",
                    _scoped("Fix these problems and keep everything else as it is: " + "; ".join(lines),
                            [x["scene"] for x in lint if x["scene"] or not own]),
                    confirm="Rewrite only the scenes named, leaving the rest exactly as it is?"), "script-lint")

    # ---- is it a copy of the channel's own recent videos? (local text comparison, free)
    if scenes and stage == "script":
        from app.studio import variation
        found = variation.check(d)
        for x in found:
            _tip(tips, x["level"], x["title"], x["detail"],
                 _a("Ask for a different version", "POST", f"{P}/script/revise", {"feedback": variation.revision_request([x])},
                    confirm="Revise the script to be clearly different from your earlier videos?")
                 if x["level"] == "warn" else None, x["key"])

    # ---- how many characters for this length (more characters = more chances for a face to change between pictures)
    chars_n = len(script.get("characters") or [])
    minutes = float(s.get("duration_min") or 0)
    most = 2 if minutes <= 2 else 3 if minutes <= 6 else 5 if minutes <= 15 else 7
    if scenes and stage == "script" and minutes and chars_n > most:
        _tip(tips, "info", f"{chars_n} characters in a {minutes:g}-minute video",
             f"Videos of this length usually hold {most} or fewer: every extra character is another face that must stay "
             "the same in every picture, and viewers need time to know each one. Merge or cut the minor ones if the "
             "pictures start to drift.", key="character-count")

    # ---- very long scenes (one picture for too long)
    long_ = [sc["id"] for sc in scenes if len((sc.get("narration_hi") or "").split()) > LONG_SCENE_WORDS]
    if long_ and stage in ("script",):
        _tip(tips, "info", f"Scene(s) {', '.join(map(str, long_))} are very long",
             "Long scenes keep the same few pictures on screen for a long time. Splitting them at natural breaks "
             "keeps the story moving.",
             _a("Split them", "POST", f"{P}/script/revise",
                _scoped(f"Split scene(s) {', '.join(map(str, long_))} into shorter scenes of at most "
                        f"{LONG_SCENE_WORDS} words each, at natural breaks. Keep the words and everything else the same.", long_)),
             "long-scenes")

    # ---- voices
    chars = script.get("characters", [])
    speaking = {b["speaker"] for sc in scenes for b in sc.get("beats") or [] if b.get("kind") == "line"}
    if stage not in ("research", "script", "done") and chars:
        no_voice = [c["name"] for c in chars if c["id"] in speaking and not c.get("voice")]
        same = [c["name"] for c in chars if c["id"] in speaking and c.get("voice") == s.get("voice")]
        if no_voice:
            _tip(tips, "warn", "Some speaking characters have no voice yet: " + ", ".join(no_voice), "",
                 _a("Cast voices", "POST", f"{P}/cast"), "cast")
        if same:
            _tip(tips, "info", "Same voice as the narrator: " + ", ".join(same),
                 "Viewers may not hear who is speaking. Pick another voice in the cast list.", key="same-voice")

    # ---- images and clips
    shots = storage.all_shots(d)
    failed = [x["id"] for x in shots if x.get("image_status") == "failed"]
    if failed and stage in ("images", "test_video", "clips", "review"):
        _tip(tips, "error", f"{len(failed)} image(s) failed", "Shots: " + ", ".join(map(str, failed[:20])),
             _a("Retry failed images", "POST", f"{P}/images/retry-failed"), "images-failed")
    if not config.STILLS_MODE and shots and stage in ("images", "test_video", "clips"):
        from app import pipeline
        c = pipeline.cost_estimate(d)
        if c.get("usd"):
            _tip(tips, "info", f"AI video clips will cost about ${c['usd']:.2f}",
                 "You can still use free stills (smooth zoom/pan) for this video at the review step.",
                 key="veo-cost")

    # ---- the final video
    final = d.get("final") or {}
    if final.get("stale") and stage == "review":
        _tip(tips, "warn", "The video is out of date", "You changed scenes, voices or sounds after it was made.",
             _a("Re-make the video (free)", "POST", f"{P}/assemble?replace=true",
                None, "This replaces your finished video. A copy of the old one is kept. Continue?"), "stale")
    for c in final.get("checks") or []:
        if not c.get("ok") and stage == "review":
            _tip(tips, "warn", f"Quality check: {c['name']}", c.get("detail", ""), key=f"check-{c['name']}")
    if stage == "review" and not config.CAN_BURN_SUBTITLES:
        _tip(tips, "info", "Subtitles are a separate .srt file",
             f"This computer's FFmpeg can't burn {language.NAMES[language.of_settings(s)]} subtitles into the picture. Upload the .srt to YouTube "
             "with the video (YouTube shows it as captions).", key="srt")
    yt = final.get("youtube") or {}
    if genres.has(s.get("genre"), "kids") and stage in ("review", "done"):
        _tip(tips, "info", "Mark the video as \"Made for kids\" when you upload it",
             "YouTube requires it for children's content (COPPA).", key="kids")
    if yt and len(yt.get("thumbnail_text_hi", "")) > 28:
        _tip(tips, "info", "The thumbnail text is long", "Short text (2-4 words) reads better on phones.",
             key="thumb-text")

    # ---- AI review of the current draft
    r = fixes.review(d)
    if r and r.get("version") == d.get("script_version") and stage in ("script", "voice"):
        issues = r.get("issues", [])
        fixable = stage == "script"          # a draft can be revised until it is approved
        for i, x in enumerate(issues):
            where = f"Scene {x['scene_id']}: " if x.get("scene_id") else ""
            note = fixes.STALE if x["stale"] else fixes.TRIED if x["tried"] else ""
            _tip(tips, {"important": "warn", "warn": "warn"}.get(x["severity"], "info"),
                 f"{where}{x['problem']}", f"Suggestion: {x['suggestion']} {note}".strip(),
                 _a("Apply", "POST", f"{P}/script/revise", _scoped(_fix_request([x]), [x.get("scene_id")]),
                    confirm="Rewrite only " + (f"scene {x['scene_id']}" if x.get("scene_id") else "the script as a whole")
                    + " with this suggestion? Everything else stays as it is.")
                 if fixable and not note else None, key=f"ai-{i}")
        rounds = len(d.get("revisions") or [])
        if fixable and not any(x["severity"] != "info" for x in issues):
            _tip(tips, "fixed", "The check found nothing that needs fixing",
                 (f"Checked after {rounds} revision(s). " if rounds else "") + "Anything left is a matter of taste: "
                 "approve the script, or tell BHIM what you would still change.", key="review-clean")
        elif rounds >= 3:
            _tip(tips, "info", f"This is draft {d.get('script_version')} after {rounds} rewrites",
                 "Each rewrite can change things that were already right. If the draft is close, approve it and fix "
                 "the last points by hand or with the Video Assistant.", key="diminishing")
        pool = [x for x in issues if (x.get("scene_id") or not own) and not x["stale"] and not x["tried"]]
        if fixable and any(x["stale"] for x in issues):
            _tip(tips, "info", "You changed the draft after this check", "Check it again to see what still applies.",
                 _a("Check this draft", "POST", f"{P}/review-script"), "recheck")
        if fixable and len(pool) > 1:
            _tip(tips, "warn" if any(x["severity"] != "info" for x in pool) else "info",
                 f"Apply all {len(pool)} suggestions in one revision",
                 "One rewrite fixes them all - cheaper and more consistent than applying them one by one.",
                 _a(f"Apply all {len(pool)}", "POST", f"{P}/script/revise",
                    _scoped(_fix_request(pool), [x.get("scene_id") for x in pool]),
                    confirm=f"Apply all {len(pool)} suggestions? Only the scenes involved are rewritten."),
                 "ai-all")

    # ---- good news is news too: everything about the finished video passed
    if stage == "review" and final.get("checks") and all(c.get("ok") for c in final["checks"]) and not final.get("stale"):
        _tip(tips, "fixed", f"All {len(final['checks'])} quality checks passed",
             "Before approving: watch it once in full on your phone, and listen once without looking.", key="checks-passed")

    # ---- the draft changed after its last check (the automatic check stops after a few rewrites)
    if scenes and stage == "script" and r and r.get("version") != d.get("script_version") and (d.get("revisions") or []):
        _tip(tips, "info", "This draft has not been checked since its last rewrite",
             "The automatic check pauses after a few rewrites so it does not keep finding new things. Check once more "
             "when you are ready, or approve the script if it reads well.",
             _a("Check this draft", "POST", f"{P}/review-script"), "recheck")

    # ---- account-wide: spend, disk, channel
    from app.studio import prefs
    budget = prefs.budget()
    if budget:
        spent = costs.month_total()
        if spent > budget * 0.8:
            _tip(tips, "warn" if spent > budget else "info",
                 f"This month's AI spend is ${spent:.2f} of your ${budget:.0f} budget",
                 ("Paid calls that could pass it are stopped. " if prefs.value("BUDGET_STOP")
                  else "This is only a reminder - nothing is stopped. ") + "See the Spend page for details.", key="budget")
    free_gb = shutil.disk_usage(storage.PROJECTS_DIR).free / 1e9
    if free_gb < MIN_FREE_GB:
        _tip(tips, "warn", f"Only {free_gb:.1f} GB of disk space left",
             "Long videos need several GB while they are being made. Empty the trash or delete old videos.",
             key="disk")
    if not s.get("channel_id") and stage in ("research", "script"):
        from app.studio import channels
        if channels.list_all():
            _tip(tips, "info", "No channel chosen for this video",
                 "Choosing one applies its voice, audience, style and intro/ending automatically.", key="channel")

    for f in d.get("autofixes") or []:
        _tip(tips, "fixed", f["title"], f.get("detail", ""), key=f"fix-{f['at']}")

    if own:
        _protect_own_words(tips)
    _drop_asked(tips, d)

    revise = [t for t in tips if t["action"] and t["action"]["url"].endswith("/script/revise")
              and not (t["key"].startswith("ai-") and t["key"] != "ai-all" and any(x["key"] == "ai-all" for x in tips))]
    if len(revise) >= 2:        # each rewrite changes the whole draft: do all the fixes in one, not one after another
        parts = []
        for t in revise:
            fb = t["action"]["body"]["feedback"]
            body = fb.split("\n", 1)[1] if "\n" in fb and fb.startswith("Apply") else fb.split(":", 1)[-1]
            parts += [ln.strip().lstrip("- ").strip() for ln in body.split("\n") if ln.strip()]
        _tip(tips, "warn", "Fix all of these in one rewrite",
             "One rewrite for everything above is cheaper and safer than rewriting once per point: every rewrite can "
             "change parts that were already right.",
             _a("Fix everything", "POST", f"{P}/script/revise",
                {"feedback": ("Make all of these changes in one revision and keep everything else exactly as it is:\n- "
                              + "\n- ".join(parts))[:4000],
                 "scenes": sorted({i for t in revise for i in t["action"]["body"].get("scenes", [])})
                 if all(t["action"]["body"].get("scenes") for t in revise) else []},
                confirm="Make all these fixes in one go? Only the scenes involved are rewritten (the whole script if one "
                        "point is about the story as a whole)."), "fix-everything")
        if own:
            _protect_own_words(tips)
    order = {"error": 0, "warn": 1, "info": 2, "fixed": 3}
    return sorted(tips, key=lambda t: order[t["level"]])


def note_autofix(data: dict, title: str, detail: str = "") -> None:
    """Record a change the studio made on its own (inside a storage.update callback or a new project's data)."""
    data.setdefault("autofixes", []).append({"at": round(time.time(), 3), "title": title, "detail": detail})
    data["autofixes"] = data["autofixes"][-10:]
