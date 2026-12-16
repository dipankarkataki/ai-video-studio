"""Step 1 - web research with sources."""
import time

from app.ai import llm
from app.studio import storage
from app.pipeline.jobs import _channel_brief, _log, _p, _progress


def run_research(slug: str, feedback: str = "") -> None:
    from app.pipeline.jobs import ensure_brief
    ensure_brief(slug)
    d = storage.load(slug)
    s = d["settings"]
    _progress(slug, 0, 2, "Gemini is researching the topic on the web…" if not feedback
              else "Gemini is doing the extra research you asked for…")
    brief = llm.research(d["topic"], s["duration_min"], s.get("audience", ""),
                         (s.get("notes", "") + "\n" + _channel_brief(d)).strip(),
                         previous=d.get("research") if feedback else None, feedback=feedback)
    _progress(slug, 1, 2, "Saving sources and notes…")
    kept = []

    def fn(data):
        # checked and saved in one step under the project's lock: a Skip pressed at any moment either lands
        # before (the late result is discarded) or after (it replaces a finished result) - never in between
        if data.get("research_skip"):
            return
        _write_research_files(slug, brief)
        data["research"] = brief
        data["stage"] = "research"
        kept.append(True)
    storage.update(slug, fn)
    if not kept:
        _log(slug, "Research result discarded - the creator skipped research")
        return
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
                f"- Found in actual search results: {'saved in your library' if s.get('from_library') else 'yes' if s.get('seen_in_search') else 'NO - verify manually'}", ""]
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
