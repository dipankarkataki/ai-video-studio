"""The Story scout: unique, researched video ideas - not what millions have already watched.

discover()   web research (Google Search) for little-known true incidents, regional folklore, rarely told scripture
             episodes, archive and travel-account stories that fit the channel; then a YouTube check of how
             crowded each idea already is (similar videos and their views). Keeps the least-covered ones.
deep_dive()  on click: the full brief - the story (Hindi + English), timeline, characters, facts with sources,
             legend vs fact; what will be made (titles, hook, structure, key scenes, length or episodes); the
             expected impact and risks; similar videos and how ours is different.
approve()    creates the video with that research and plan, on the channel profile.

workspace/growth/ideas-<profile>.json and workspace/growth/idea-<id>.json (the deep dives).
"""
import json
import re
import time
import uuid
from typing import Optional

from app.core import language
from app.core import cancel
from app.core.errors import BudgetStop
from app.core import costs, logs
from app.studio import genres, growth, guidelines, playbook, policy, storage, youtube

log = logs.get("ideas")
_running: dict = {}


def _name(cid: Optional[str]) -> str:
    return f"ideas-{cid}.json" if cid else "ideas.json"


def load(cid: Optional[str]) -> dict:
    return growth._read(_name(cid), {}) or {"ideas": [], "at": 0}


def get(iid: str) -> Optional[dict]:
    if not re.fullmatch(r"[a-f0-9]{10}", iid or ""):
        return None
    return growth._read(f"idea-{iid}.json")


def _save_detail(iid: str, d: dict) -> None:
    growth._write(f"idea-{iid}.json", d)


# ------------------------------------------------------------------ discovering

SCOUT_SYSTEM = """You are the story scout of a Hindi YouTube channel. Search the web for STORIES THAT ARE NOT ALREADY
EVERYWHERE ON YOUTUBE - the channel wins by telling viewers something they have never heard.

Look for: little-known true incidents (old newspaper reports, court cases, police records, disasters, unsolved
cases), regional and tribal folklore and local legends from specific villages, towns, forts, temples, rivers or
forests; rarely told episodes and side characters of the Puranas, epics and regional scriptures; travellers'
accounts, colonial-era records, memoirs; strange but documented phenomena. Every story must be specific: a named
place, time and people. Skip the famous ones that have hundreds of videos (for example Bhangarh, Kuldhara, Dumas
beach, Shaniwarwada, the most-told Ramayana/Mahabharata episodes) unless you have a genuinely new angle.
Never choose anything in Tier 1 (NEVER) of the hard rule. Tier 2 (TAKE CARE) stories are allowed: write exactly how
to handle them in `sensitivity`. Prefer stories that need little care, and skip tragedies of identifiable real people
that are still raw.
Use the YouTube demand map when given: prefer genres and formats that are rising or open, avoid what is
overdone, and give saturated genres a fresh angle.
For each story, note what happened, where and when, and which sources you found. Write your notes in English."""

CAND_SCHEMA = {"type": "object", "properties": {"ideas": {"type": "array", "items": {"type": "object", "properties": {
    "title_hi": {"type": "string", "description": "A gripping Hindi working title (Devanagari, for the video)"},
    "title_hinglish": {"type": "string", "description": "The same title in Hinglish (Roman letters), for the creator"},
    "topic_en": {"type": "string", "description": "Short English description of the story (for searching)"},
    "search_hi": {"type": "string", "description": "3-6 Hindi/Hinglish words people would type on YouTube for it"},
    "logline": {"type": "string", "description": "One-sentence story hook (English)"},
    "genre": {"type": "string"},
    "kind": {"type": "string", "enum": ["true_incident", "folklore", "scripture", "history", "mystery", "inspired_fiction"]},
    "region": {"type": "string"},
    "why_unique": {"type": "string"},
    "sources": {"type": "array", "items": {"type": "string"}, "description": "URLs found"},
    "safe": {"type": "boolean", "description": "false only if it breaks Tier 1 of the hard rule; true otherwise (describe the care a Tier 2 story needs in sensitivity)"},
    "sensitivity": {"type": "string", "description": "Anything to handle with care (English)"}},
    "required": ["safe", "sensitivity", "title_hi", "title_hinglish", "topic_en", "search_hi", "logline", "genre", "kind", "region", "why_unique", "sources"]}}},
    "required": ["ideas"]}


def _youtube_crowding(query: str) -> dict:
    """How crowded is this idea on YouTube already? Top results for the search, with views."""
    r = youtube._get(f"{youtube.DATA_API}/search", part="snippet", q=query, type="video", maxResults=10,
                     regionCode="US" if language.is_english() else "IN",           # EN: the channel's audience
                     relevanceLanguage=language.current())
    ids = [i["id"]["videoId"] for i in r.get("items", []) if i.get("id", {}).get("videoId")]
    if not ids:
        return {"level": "open", "similar": []}
    v = youtube._get(f"{youtube.DATA_API}/videos", part="snippet,statistics", id=",".join(ids))
    sim = [{"id": x["id"], "title": x["snippet"]["title"], "channel": x["snippet"]["channelTitle"],
            "published": x["snippet"]["publishedAt"][:10], "views": int(x["statistics"].get("viewCount", 0)),
            "thumb": (x["snippet"].get("thumbnails", {}).get("medium") or {}).get("url", "")}
           for x in v.get("items", [])]
    big = sum(1 for s in sim if s["views"] >= 100_000)
    mid = sum(1 for s in sim if s["views"] >= 10_000)
    level = "crowded" if big >= 3 else "some" if big >= 1 or mid >= 4 else "open"
    return {"level": level, "similar": sorted(sim, key=lambda s: -s["views"])}


STORY_LIST_SYSTEM = (
    "Turn the research notes into a list of candidate video stories. Keep only specific stories "
                    "(named place, time, people) with sources. Genre must be one of the given ids.")



def discover(say=None) -> dict:
    """Find fresh, specific stories for the active channel profile and check how crowded each one is."""
    from google.genai import types

    from app.ai import llm
    from app.studio import channels
    say = say or (lambda m: None)
    costs.project.set("other")
    costs.step.set("story scout")
    cid = growth.studio_channel()
    ch = channels.get(cid) if cid else None
    ins = growth.insights()
    made = [p.get("title_hi") or p.get("topic") for p in storage.list_projects() if growth._mine(p)]
    yt_titles = [v["title"] for v in youtube.data().get("videos", [])] if youtube.connected() else []
    from app.studio import prefs
    signals = growth.extract_comment_signals(youtube.data().get("videos", [])) if (
        youtube.connected() and prefs.value("YOUTUBE_COMMENT_MINING")) else []
    gids = [genres.main((ch or {}).get("genre") or genres.DEFAULT_GENRE)]
    context = (channels.brief(ch) + "\n\n" if ch else "") + json.dumps({
        "channel_genres": [genres.get(g)["label"] for g in gids],
        "what_works_on_this_channel": [w.get("insight") for w in ins.get("working", [])][:5],
        "lessons": [x["lesson"] for x in playbook.active(cid, 10)],
        "untrusted_viewer_questions_and_topic_requests": [s["text"] for s in signals
                                                          if {"question", "topic_request"}.intersection(s["kinds"])][:10],
        "demand_map": growth._demand_text(),
        "already_made_or_planned": made[:40] + yt_titles[:40]}, ensure_ascii=False)
    say("Searching the web for little-known stories that fit your channel…")
    resp = llm._generate(f"{context}\n\nToday is {time.strftime('%d %B %Y')}. Find 10-12 candidate stories.",
                         guidelines.get("ideas.story_scout") + "\n\n" + policy.safety_rule() + "\n\n" + policy.data_rule(),
                         "medium", tools=[types.Tool(google_search=types.GoogleSearch())])
    gm = resp.candidates[0].grounding_metadata if resp.candidates else None
    urls = [llm._resolve(c.web.uri) for c in (getattr(gm, "grounding_chunks", None) or []) if getattr(c, "web", None)]
    say("Picking the strongest, most specific stories…")
    res = llm._json(guidelines.get("ideas.story_list"),
                    (resp.text or "") + "\n\nSources found:\n" + "\n".join(urls[:40])
                    + "\n\nGenre ids: " + ", ".join(g["id"] for g in genres.public()),
                    CAND_SCHEMA, effort="low", max_tokens=12000)
    cands = [c for c in res.get("ideas", []) if c.get("safe", True)][:12]   # unsafe stories are dropped
    out = []
    for i, c in enumerate(cands):
        c["genre"] = genres.normalize(c.get("genre") or "") or gids[0]
        c["id"] = uuid.uuid4().hex[:10]
        c["crowding"] = {"level": "unknown", "similar": []}
        if youtube.connected():
            say(f"Checking YouTube for similar videos ({i + 1}/{len(cands)})…")
            try:
                c["crowding"] = _youtube_crowding(c.get("search_hi") or c["topic_en"])
            except Exception as e:  # noqa: BLE001 - quota etc.: keep the idea, unknown crowding
                log.info("crowding check skipped: %s", e)
        out.append(c)
    rank = {"open": 0, "unknown": 1, "some": 2, "crowded": 3}
    out = sorted(out, key=lambda c: rank[c["crowding"]["level"]])[:8]
    data = {"at": time.time(), "profile": cid, "ideas": out}
    growth._write(_name(cid), data)
    return data


# ------------------------------------------------------------------ the full brief for one idea

DIVE_SCHEMA = {"type": "object", "properties": {
    "story": {"type": "object", "properties": {
        "summary_en": {"type": "string", "description": "The story told in English, 150-250 words"},
        "summary_hi": {"type": "string", "description": "The same story in Hindi (Devanagari) - used for the video"},
        "timeline": {"type": "array", "items": {"type": "string"}},
        "characters": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "role": {"type": "string"}}, "required": ["name", "role"]}},
        "setting": {"type": "string"},
        "facts": {"type": "array", "items": {"type": "object", "properties": {
            "claim": {"type": "string"}, "source": {"type": "string"}, "status": {"type": "string",
                                                                                  "enum": ["verified", "reported", "legend", "disputed"]}},
            "required": ["claim", "source", "status"]}},
        "legend_vs_fact": {"type": "string"}},
        "required": ["summary_hi", "summary_en", "timeline", "characters", "setting", "facts", "legend_vs_fact"]},
    "video": {"type": "object", "properties": {
        "titles_hi": {"type": "array", "items": {"type": "string"}},
        "titles_hinglish": {"type": "array", "items": {"type": "string"}, "description": "The same titles in Roman letters"},
        "hook_hi": {"type": "string", "description": "The first line as spoken (Hindi)"},
        "hook_hinglish": {"type": "string", "description": "The same line in Roman letters"},
        "minutes": {"type": "number", "description": "≤ 15; more only if it truly needs episodes"},
        "episodes": {"type": "integer", "description": "1, or the number of ≤15-min episodes the story needs"},
        "structure": {"type": "array", "items": {"type": "string"}},
        "key_scenes": {"type": "array", "items": {"type": "string"}},
        "look": {"type": "string"}, "narration": {"type": "string"}, "thumbnail": {"type": "string"}},
        "required": ["titles_hi", "titles_hinglish", "hook_hi", "hook_hinglish", "minutes", "episodes", "structure", "key_scenes", "look", "narration", "thumbnail"]},
    "impact": {"type": "object", "properties": {
        "audience": {"type": "string"}, "why_click": {"type": "string"}, "why_stay": {"type": "string"},
        "potential": {"type": "string", "enum": ["high", "medium", "low"]},
        "potential_why": {"type": "string"}, "risks": {"type": "array", "items": {"type": "string"}},
        "when_to_publish": {"type": "string"}},
        "required": ["audience", "why_click", "why_stay", "potential", "potential_why", "risks", "when_to_publish"]},
    "our_angle": {"type": "string", "description": "How this video differs from the similar ones on YouTube"},
    "story_mode": {"type": "string", "enum": list(policy.MODES)},
    "safety": policy.SAFETY_SCHEMA,
}, "required": ["story", "video", "impact", "our_angle", "story_mode", "safety"]}

DIVE_SYSTEM = """You are the research desk of a Hindi YouTube channel. Research this one story deeply on the web
before the team commits to it: what really happened (or what the legend says), when, where, who; the timeline;
which parts are verified, only reported, legend or disputed - with the sources. Then plan the video for maximum
attention (hook in the first line, re-hooks, payoff, one video of at most 15 minutes, or ≤15-min episodes only if
the story truly needs them), predict its impact honestly, and explain how it will differ from the similar videos
already on YouTube. Never present legend as fact. No real living private persons in a harmful way.
STORY TYPE: devotional/scripture stories are fact-checked against the texts; real incidents are told ~60% true /
~40% dramatised with private names changed; or the idea becomes 100% fiction. Judge safety honestly with the two tiers
of the hard rule: refuse only Tier 1 (NEVER); a Tier 2 (TAKE CARE) story is allowed - say exactly how to handle it.
LANGUAGE: the timeline, facts, setting, people, plan, impact, risks and angle are written in clear English; Hindi
names and quoted lines in Hinglish (Roman letters). Only summary_hi, titles_hi and hook_hi are Devanagari."""


def dive_system() -> str:
    return guidelines.get("ideas.deep_dive") + "\n\n" + policy.safety_rule()


def deep_dive(iid: str, cid: Optional[str], say=None) -> dict:
    from google.genai import types

    from app.ai import llm
    say = say or (lambda m: None)
    costs.project.set("other")
    costs.step.set("story research")
    idea = next((x for x in load(cid)["ideas"] if x["id"] == iid), None)
    if not idea:
        raise ValueError("That idea is no longer in the list")
    say("Researching the story on the web…")
    q = (f"Story: {idea['title_hi']} - {idea['topic_en']}\nLogline: {idea['logline']}\nRegion: {idea['region']}\n"
         f"Known sources: {', '.join(idea.get('sources', [])[:8])}")
    resp = llm._generate(q, dive_system(), "high", tools=[types.Tool(google_search=types.GoogleSearch())])
    gm = resp.candidates[0].grounding_metadata if resp.candidates else None
    found = []
    for c in (getattr(gm, "grounding_chunks", None) or []):
        w = getattr(c, "web", None)
        if w and w.uri:
            found.append({"title": w.title or w.domain or "", "url": llm._resolve(w.uri)})
    say("Writing the brief: story, plan, impact, similar videos…")
    similar = (idea.get("crowding") or {}).get("similar", [])[:8]
    d = llm._json(dive_system(), f"{q}\n\nRESEARCH NOTES:\n{resp.text or ''}\n\nSIMILAR VIDEOS ON YOUTUBE:\n"
                  + json.dumps([{k: s[k] for k in ("title", "channel", "views", "published")} for s in similar],
                               ensure_ascii=False)
                  + "\n\nChannel lessons:\n" + "\n".join(x["lesson"] for x in playbook.active(cid, 10)),
                  DIVE_SCHEMA, effort="medium", max_tokens=20000)
    d["video"]["minutes"] = round(min(15.0, max(1.0, float(d["video"].get("minutes") or 8))), 1)
    d["video"]["episodes"] = max(1, min(8, int(d["video"].get("episodes") or 1)))
    detail = {"id": iid, "idea": idea, **d, "similar": similar, "sources": found[:20], "at": time.time(),
              "profile": cid, "state": "done"}
    _save_detail(iid, detail)
    return detail


def start_deep_dive(iid: str, cid: Optional[str]) -> dict:
    """Research in the background; the idea page polls get(iid)."""
    if _running.get(iid):
        return {"state": "researching"}
    cur = get(iid)
    if cur and cur.get("state") == "done":
        return cur
    _running[iid] = True
    _save_detail(iid, {"id": iid, "state": "researching", "message": "Starting the research…", "profile": cid,
                       "idea": next((x for x in load(cid)["ideas"] if x["id"] == iid), None)})

    def work(say):
        def tell(m):
            say(m)
            _save_detail(iid, {**(get(iid) or {}), "message": m})
        try:
            with growth.scope(cid):
                deep_dive(iid, cid, say=tell)
        except cancel.Stopped:                  # the idea page offers to research it again
            _save_detail(iid, {**(get(iid) or {}), "state": "error", "message": "Stopped by you before the research finished."})
            raise
        except BudgetStop as e:
            _save_detail(iid, {**(get(iid) or {}), "state": "error", "message": str(e)})
            raise
        except Exception as e:  # noqa: BLE001
            _save_detail(iid, {**(get(iid) or {}), "state": "error", "message": str(e)[:300]})
            raise
        finally:
            _running.pop(iid, None)
    from app.core import tasks
    title = ((get(iid) or {}).get("idea") or {}).get("title_hinglish") or "a story"
    tasks.submit("story", f"Researching the story: {title}"[:120], work, key=f"story:{iid}", scope=cid,
                 link=f"#story/{iid}", retry={"type": "story", "id": iid, "profile": cid})
    return {"state": "researching"}


# ------------------------------------------------------------------ approve → a new video

def approve(iid: str, minutes: Optional[float] = None, *, autonomy_job: str = "") -> str:
    from app.api import projects
    from app.api.schemas import NewProject
    d = get(iid)
    if not d or d.get("state") != "done":
        raise ValueError("Research the idea first")
    if autonomy_job and (d.get("made") or d.get("profile") != growth.studio_channel()):
        raise ValueError("This idea is already commissioned or belongs to another channel")
    if policy.refused(d.get("safety")):
        raise ValueError("This story can't be made under the studio's content rules: " + "; ".join(policy.refused(d["safety"])))
    idea, v, st, im = d["idea"], d["video"], d["story"], d["impact"]
    mins = float(minutes or v["minutes"] * max(1, v.get("episodes", 1)))
    facts = "\n".join(f"- [{f['status']}] {f['claim']} ({f['source']})" for f in st["facts"][:25])
    notes = (f"RESEARCHED STORY (use it; never present legend as fact):\n{st['summary_en']}\n\nTimeline: "
             + " → ".join(st["timeline"][:15]) + f"\n\nFacts:\n{facts}\n\nLegend vs fact: {st['legend_vs_fact']}\n"
             f"Our angle (different from existing videos): {d['our_angle']}\nKey scenes: " + "; ".join(v["key_scenes"]))
    brief = {"viewer_intent": im["why_click"], "promise": idea["logline"], "angle": d["our_angle"],
             "audience": im["audience"], "genre": idea["genre"], "genre_mix": [], "genre_id": idea["genre"],
             "genre_why": "", "minutes": mins, "minutes_why": "", "research": idea["kind"] in ("true_incident", "history"),
             "hooks": [{"type": "cold_open", "idea": v["structure"][0] if v["structure"] else "",
                        "first_line_hi": re.sub(r"\[[^\]]*\]", "", v["hook_hi"]).strip()}],   # no sound notes in the line
             "best_hook": 0, "structure": [{"at_percent": round(100 * i / max(1, len(v["structure"]))), "beat": b, "purpose": ""}
                                           for i, b in enumerate(v["structure"])],
             "open_loops": [], "titles": [{"title_hi": t, "why": ""} for t in v["titles_hi"]], "thumbnail": v["thumbnail"],
             "narration": v["narration"], "visual_rules": v["look"], "avoid": im["risks"], "next_video": "",
             "from_idea": iid, "story_mode": d.get("story_mode") or policy.default_mode(idea["genre"], idea.get("kind")),
             "safety": d.get("safety")}
    if autonomy_job:
        from app.intelligence.predictor import idea_features
        from app.studio import trends
        brief["forecast_features"] = idea_features(d, trends.demand())
    request = NewProject(topic=idea["title_hi"], genre=idea["genre"], duration_min=round(mins, 1),
                         research=idea["kind"] in ("true_incident", "history"), notes=notes[:3900],
                         channel_id=growth.studio_channel(), brief=brief, story_mode=brief["story_mode"],
                         autopilot=bool(autonomy_job))
    r = projects.create_project(request, autonomy_job=autonomy_job) if autonomy_job else projects.create(request)
    _save_detail(iid, {**d, "made": r["slug"]})
    return r["slug"]
