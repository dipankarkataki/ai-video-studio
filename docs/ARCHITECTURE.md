# Architecture

A FastAPI app with a no-build JavaScript front end. It runs on one computer, for one creator, and listens only on 127.0.0.1. All AI work goes to Google Gemini; all audio and video work is done locally with FFmpeg and Pillow.

## Layout

```
app/
  main.py          FastAPI app: lifespan (startup/shutdown), middleware, routers, static files
  core/            no studio knowledge - usable from anywhere
    config.py        settings from .env (models, prices, limits, paths)
    security.py      local-only + cross-site guard (middleware), project-id validation
    logs.py          rotating log file, error ids, last-resort error handler
    costs.py         spend ledger (every Gemini call), summaries, soft budget
    instance.py      one running studio per projects folder (file lock)
    errors.py        QuotaExhausted, GenerationBlocked
  intelligence/    reasoning in code over what the studio already stores (no second store): context for AI calls,
                   predictions and calibration, production learning, topic scores, evidence per genre, evaluation,
                   instruction proposals, search and the knowledge graph, advisor, calendar, autopsy, packaging
  ai/              Google Gemini
    gemini.py        client (key guard, spend recording, global call limit, retries), TTS, images, video
    llm.py           structured text calls: research, script, adaptation, shot plans, sound, YouTube kit, review
    shape.py         answers checked against the schema they were asked for
    voices.py        the voice library
  media/           local audio/video work
    ffmpeg.py        mixing, encoding, concatenation, quality checks, thumbnails
    sfx.py           sound effects (your library → Freesound → Wikimedia), licence-checked
    sounds.py        background ambience
    titlecard.py     the cinematic title
  studio/          the studio's own data and rules
    storage.py       projects on disk (project.json with per-project locks, atomic writes)
    genres.py, dialogue.py, channels.py, branding.py, progress.py
    series.py        long videos: parts, inheritance between parts, merging
    assets.py, takes.py, lines.py          every generated file: records, takes, locks, approval
    characters.py, world.py, continuity.py library, outfits/places/props, mismatch report
    structure.py, framing.py, readiness.py, monitor.py   checks and views before and during production
    guidelines.py    every instruction given to an AI, versioned
    advisor.py       suggestions, one-click fixes, automatic fixes
    assistant.py     the Video Assistant (chat with tools)
    trash.py, backup.py
  pipeline/        the production steps; each runs in the project's background queue
    jobs.py          queue per project, progress, log, approvals, parallel workers
    research.py → script.py → voice.py → images.py → clips.py → assemble.py → publish.py
    scenes.py        edit / add / remove scenes after approval
    resume.py        continue interrupted work
  api/             HTTP routes, one router per area (projects, approvals, editing, assistant, sounds,
                   channels, branding, files, spend, health, system, bhim) + deps.py, schemas.py
  bhim/            BHIM Studio: orchestrator, agents, tools, sandbox, packages, documents, Video Studio bridge
static/
  index.html, style.css, bhim.css, bhim.js, channels.js
  js/              core → sidebar → new-video → project → steps → bind → assistant → extras → dialogue →
                   parts → advisor → pages → boot   (plain scripts, loaded in this order; boot.js runs last)
tests/             pytest; every AI call faked (conftest.py), FFmpeg and files real
```

**Dependency direction:** `api` → `bhim` / `pipeline` → `studio` / `ai` / `media` / `intelligence` → `core`. `core` imports nothing from the studio. Imports are absolute (`from app.studio import storage`); a test enforces it.

## How a step runs

1. A route in `app/api/approvals.py` checks that the project is idle and at the right stage. It records the approval and calls `pipeline.submit(slug, name, fn)`.
2. `jobs.submit` puts the work on the project's own single-worker queue, tags spend with the project and step (`costs.project`/`costs.step` context variables), and updates `job` in `project.json` as it goes.
3. The step function calls Gemini through `app/ai`. Each call:
   - passes through the key guard,
   - waits for one of `GEMINI_MAX_PARALLEL` slots,
   - is retried with backoff on rate limits and server errors,
   - is recorded in the spend ledger.
4. Results are written to the project folder, and `storage.update` saves `project.json` atomically under the project's lock.
5. On error:
   - **Quota:** the job pauses, and the user clicks Resume.
   - **Anything else:** the job stops with an error id; the traceback goes to `logs/app.log`.

The browser polls the project and redraws: the step screen and the Advisor.

## Data

- **Projects:** `projects/<slug>/project.json` is the source of truth. `PROGRESS.md` is a readable copy, and `log-archive.jsonl` holds old log entries.
- **Workspace:** `workspace/` holds channels, the spend ledger (`costs/YYYY-MM.jsonl`), the voice library and BHIM chats.
- **Never in git:** `projects/`, `workspace/`, `backups/`, `logs/` and `.env`.

## Conventions

- **The approval flow is sacred:** nothing that costs money runs before the creator approves the step before it. The Advisor suggests and can fix mechanical mistakes; it never approves.
- **Never lose work:**
  - writes are atomic;
  - an interrupted job is reconciled with the files on disk at startup;
  - delete moves to the trash;
  - backups run daily.
- **Fake AI in tests:** add a fake to `tests/conftest.py` for any new AI call. Tests must never need a key.
- **Errors for people:** messages say what happened and what to do. Tracebacks only go to the log.
- **Lint:** `ruff check app tests` must pass (configured in `pyproject.toml`).

## Tests

`python scripts/test.py quick tests/test_x.py` while coding; `python scripts/test.py full` before committing (tests what is staged).
