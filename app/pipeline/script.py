"""Step 2 - the Hindi script (written from research or adapted from the creator's own script)."""
import time
from typing import Optional

from app.studio import dialogue
from app.studio import genres
from app.ai import llm
from app.studio import series
from app.studio import storage
from app.core.errors import QuotaExhausted
from app.pipeline.jobs import _channel_brief, _log, _p, _progress, delete_rejected, ensure_brief


def write_script(slug: str, feedback: str = "") -> None:
    ensure_brief(slug)
    d = storage.load(slug)
    s = d["settings"]
    source = _p(slug) / "script" / "source-script.md"
    if source.exists():  # the creator's own script: keep their words, add the production layer
        _progress(slug, 0, 1, "BHIM is reading your script: what to speak, what is an instruction…")
        from app.ai import intake
        und = intake.understand_cached(source)
        notes = s.get("notes", "")
        g_line = "From your script: " + " ".join(und["global"])
        if und["global"] and g_line not in notes:   # whole-video instructions → the project's instructions, not the voice
            notes = (notes + "\n" + g_line).strip()
        _record_intake(slug, und, notes)
        script = llm.adapt_script(und["text"], s["language_style"], genre=s.get("genre", ""),
                                  notes=notes, channel_brief=_channel_brief(d), feedback=feedback,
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
        if feedback:     # what was asked for, so the next check knows what is already dealt with
            data["revisions"] = [*data.get("revisions", []), {"v": version, "feedback": feedback[:2500]}][-8:]
        data.setdefault("log", []).append({"at": time.time(), "event": f"Script draft v{version} written"
                                           + (f" (feedback: {feedback[:150]})" if feedback else "")})
    storage.update(slug, fn)
    from app.studio import prefs
    if prefs.for_video(storage.load(slug), "AUTO_SCRIPT_REVIEW"):   # as when this video was created
        review_script(slug)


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


def review_script(slug: str) -> None:
    """The Advisor's AI check of the current draft (one light text call). Suggestions only; never blocks."""
    d = storage.load(slug)
    _progress(slug, 1, 1, "Checking the draft for facts, safety, hook and pronunciation…")
    done = [x["feedback"] for x in d.get("revisions", [])]
    rounds = len(done)
    try:
        r = llm.review_script(d["script"], d["settings"].get("genre", ""), d["settings"],
                              None if (d.get("research") or {}).get("skipped") else d.get("research"),
                              channel_brief=_channel_brief(d) + _calibration(), already_done=done)
    except QuotaExhausted:
        raise
    except Exception as e:  # noqa: BLE001 - a failed review must never cost the creator the draft
        _log(slug, f"Script review skipped: {str(e)[:150]}")
        return
    issues = converge(r.get("issues", []), done, (d.get("review") or {}).get("issues", []))
    storage.update(slug, lambda x: x.__setitem__("review", {"version": d.get("script_version"), "at": time.time(),
                                                           "summary": r.get("summary", ""), "round": rounds,
                                                           "issues": issues,
                                                           "impact": r.get("impact") or {},
                                                           "flags": r.get("flags") or []}))
    _log(slug, f"Script reviewed: {len(issues)} suggestion(s)" + (f" ({len(r.get('issues', [])) - len(issues)} repeats or "
         "minor points left out)" if len(r.get("issues", [])) > len(issues) else ""))
    try:
        from app.studio import quality
        quality.remember_failures(storage.load(slug))        # free: real examples of what went wrong, for later checks
    except Exception as e:  # noqa: BLE001 - keeping examples never matters more than the draft
        _log(slug, f"Examples not kept: {str(e)[:100]}")


MAX_ISSUES = (8, 5, 3)       # how many suggestions a first, second and later check may show


def _same(a: str, b: str) -> bool:
    import difflib
    a, b = a.lower().strip(), b.lower().strip()
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() > 0.6


def converge(issues: list, applied: list, earlier: list) -> list:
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
        keep.append(x)
    return keep[:MAX_ISSUES[min(rounds, len(MAX_ISSUES) - 1)]]


def _calibration() -> str:
    """How far off past impact predictions were, measured on YouTube - so predictions become honest."""
    try:
        from app.studio import growth
        r = growth.report_card()
    except Exception:  # noqa: BLE001
        return ""
    if not r.get("predictions_checked"):
        return ""
    b = r["prediction_bias"]
    return (f"\n\nCALIBRATION: on this channel's last {r['predictions_checked']} published videos, the real average % "
            f"watched was {abs(b)} points {'higher' if b > 0 else 'lower'} than predicted - adjust your prediction.")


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
