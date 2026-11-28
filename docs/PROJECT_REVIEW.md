# AI Video Studio — Project Review

> **Update, version 2.0.0 (28 Nov 2026):** the restructure, the P0 items and most of the P1 items are done.
> Statuses below are updated. What's still open is listed at the end under "Still open".

Reviewed: 28 Nov 2026 · Scope: every file in the repository (about 9,700 lines of Python, about 2,500 lines of JS/CSS/HTML).
Method: I read the code and probed the running app. The findings below are based on code and behaviour I saw, not on guesses.

**Status legend**

| Mark | Meaning |
|---|---|
| ✅ Done | Present and working |
| 🟡 Partial | Present but incomplete, fragile or untested |
| ❌ Missing | Not present |
| 🔴 Open | Loophole that is exploitable or risky today |
| 🛡️ Blocked | Loophole that the current code already closes |

**Priority**

| Priority | When |
|---|---|
| P0 | Fix before sharing or deploying |
| P1 | Next |
| P2 | Later |

---

## 1. Current features

### Video pipeline
| Feature | Status | Notes |
|---|---|---|
| Topic → research → script → voice → images → video → review, with an approval at each step | ✅ | `app/pipeline.py`, `app/main.py` |
| Web research with sources, fact status and "verify manually" flags | ✅ | Can be skipped before, during or after |
| Use your own script (split into chunks; words-kept check ≥ 97%) | ✅ | `llm.adapt_script` |
| 10 genres with pace, voice, fonts and ambience | ✅ | `app/genres.py` |
| Narrator plus character dialogue (beats), voices cast by age and mood | ✅ | `app/dialogue.py` |
| Inline emotion tags in the voice, with re-recording if a tag is read aloud | ✅ | |
| Sound effects: user library → Freesound (CC0) → Wikimedia (PD/CC0/CC BY), credited | ✅ | Freesound needs an optional key |
| Background ambience and music, ducking, limiter, room reverb per scene | ✅ | |
| Style reference and character sheets for visual consistency | ✅ | |
| Still images with zoom/pan (free) or Veo AI clips (paid) | ✅ | |
| Cinematic title card with genre fonts | ✅ | `app/titlecard.py` |
| Hindi subtitles (.srt); burned in when FFmpeg has libass | 🟡 | Your FFmpeg has no libass, so subtitles are only exported as .srt |
| Intro and ending videos (default, per channel, per project) | ✅ | `app/branding.py` |
| Edit, add or remove a scene after the final video | ✅ | |
| Long videos (over 30 min) in parts, with manual Start and Merge | ✅ | `app/series.py` |
| Quality checks on the final video, with a report | ✅ | `media.quality_check` |
| YouTube kit: titles, description, chapters, tags, pinned comment, AI-content disclosure note | ✅ | |
| Thumbnails plus Instagram and WhatsApp Status sizes | ✅ | |
| Cleanup of intermediate files after final approval | ✅ | Checks the final video before deleting |
| Resume after a crash or quota stop (reconcile with files on disk) | ✅ | |
| Cost estimate | ✅ | Covers Veo only, not text, image or voice calls |

### Assistants
| Feature | Status | Notes |
|---|---|---|
| Video assistant inside a project (edits through tools) | ✅ | `app/assistant.py` |
| BHIM multi-agent workspace (writer, creator, tools manager) | ✅ | `app/bhim/` |
| BHIM ↔ Video Studio bridge (start projects, act on them) | ✅ | `app/bhim/bridge.py` |
| BHIM runs Python in a sandbox, creates documents, spreadsheets, PPTX, PDF | ✅ | `app/bhim/sandbox.py` |
| BHIM package installs (vetted list immediate, others need your OK) | ✅ | `app/bhim/packages.py` |

### Channels
| Feature | Status | Notes |
|---|---|---|
| Channel profiles (genre, voice, audience, brief), with an AI draft | ✅ | `app/channels.py` |
| Channel picker on a project | ✅ | |

---

## 2. Loopholes and how to block them

### Security
| # | Loophole | Status | Severity | How to block |
|---|---|---|---|---|
| S1 | Gemini key sent anywhere other than Google | 🛡️ Blocked | – | HTTPS plus host allowlist in `gemini.py`; the key is removed from the environment so child processes can't see it; endpoint override variables are cleared |
| S2 | Another website or DNS rebinding drives the app through your browser | 🛡️ Blocked | – | `local_only` middleware: Host must be local, and cross-site POSTs are rejected. I tested it: both probes got 403 |
| S3 | API keys committed to git | 🛡️ Blocked | – | `.env` is in `.gitignore`; I scanned before the first push |
| S4 | `.env` can be read by every user account on the Mac (`-rw-r--r--`) | 🛡️ Blocked | Medium · P0 | `chmod 600 .env`; make `run.sh` do it on every start **Done:** `run.sh` sets 600 on every start; System check warns. |
| S5 | Without `sandbox-exec` (Linux, Windows, or a future macOS that removes it), BHIM's Python runs with **only** the AST check: full file and network access | 🛡️ Blocked | High · P0 | Refuse to run code when no sandbox is available. On Linux use a container (Docker with `--network none`, read-only root, tmpfs work dir) or nsjail/bubblewrap **Done:** no working OS sandbox → code is refused (tested). |
| S6 | AST blocklist can be worked around (for example `os`, `shutil` and `pathlib` are allowed) | 🟡 Partial | Medium · P1 | The macOS sandbox is what actually protects you today. Treat the AST check as a lint only; keep the OS sandbox mandatory (see S5) and remove `os` and `shutil` from the allowed list The OS sandbox is the boundary and is now mandatory (S5). |
| S7 | Prompt injection: web pages or uploaded files tell BHIM to run tools (start paid video jobs, install packages, run code) | 🟡 Partial | Medium · P1 | Already in place: installs outside the vetted list need your OK; code runs sandboxed; video projects need your approvals. **Add:** mark tool output from web or files as untrusted in prompts; require confirmation for any action that costs money (Veo mode, starting a project); add a per-session tool-call limit **Done:** BHIM treats web/file/tool text as data and asks before extra spending. Open: per-session tool-call limit. |
| S8 | Project slug in the URL isn't validated (`project_dir(slug)` trusts it). `..` is only stopped because no `project.json` exists there | 🛡️ Blocked | Low · P1 | Validate the slug with a regex (as `channels._dir` and `bhim.store.sdir` already do), and check that `project_dir(slug).resolve()` is inside `PROJECTS_DIR` **Done:** ids validated in `storage.project_dir` (tested). |
| S9 | Packages are installed from PyPI at every start (`requirements-bhim.txt`, unpinned) — supply-chain risk | 🟡 Partial | Medium · P1 | Pin exact versions with hashes (`pip-compile --generate-hashes`), install with `--require-hashes`, and don't reinstall on every run **Done:** exact versions in `requirements.lock`; installs only when it changes. Open: hashes. |
| S10 | Unpinned main dependencies (`fastapi>=…`): a breaking or compromised release is picked up on a fresh install | 🟡 Partial | Medium · P1 | Lock file (`requirements.lock` or `uv.lock`); Dependabot or Renovate for updates **Done:** `requirements.lock`. Open: Dependabot. |
| S11 | Sound-effect downloads go to arbitrary hosts (SSRF) | 🛡️ Blocked | – | HTTPS-only allowlist (freesound.org, wikimedia.org) and a 15 MB cap in `sfx._get`. **Also:** check the host again after redirects **Done:** host re-checked after redirects (tested). |
| S12 | Huge uploads fill the disk | 🛡️ Blocked | – | 500 MB caps on BHIM and branding uploads; script text limited to 300k characters. **Add:** check free disk space before long jobs |
| S13 | No login: anyone with access to this computer, or to a deployed server, has full control | 🟡 Partial | P0 *if deployed* | Fine while it only listens on 127.0.0.1. Before any deployment: login (OAuth or passkeys), per-user projects, CSRF tokens, HTTPS |
| S14 | Full Python tracebacks are shown in the UI's error field | 🛡️ Blocked | Low · P2 | Show a short message plus an error ID; keep tracebacks in a server log file **Done:** error ids; tracebacks only in `logs/app.log` (tested). |

### Data safety and reliability
| # | Loophole | Status | Severity | How to block |
|---|---|---|---|---|
| D1 | **Deleting is permanent.** One click removes a project and all its parts, with no trash or undo. (Your "1956" long video was removed today at 06:12 through the app's Delete.) | 🛡️ Blocked | High · P0 | Move to `projects/.trash/` with a 30-day restore; type the title to confirm deleting long videos **Done:** 30-day trash with restore, long videos with their parts (tested). |
| D2 | No backups of `projects/` or `workspace/` (channels, BHIM chats) | 🛡️ Blocked | High · P0 | Nightly copy to an external drive or cloud (rsync/restic/Time Machine); an "Export project" ZIP is partly done **Done:** daily backups of all text data; set `BACKUP_DIR` to another drive. |
| D3 | Job queues and locks only work inside one process. Running uvicorn with `--workers 2`, or two app copies, corrupts `project.json` | 🛡️ Blocked | Medium · P1 | Keep a single worker (document it and enforce it in `run.sh`), or move to a real job queue (RQ/Celery/Arq + Redis) with file locks (`fcntl`) **Done:** one studio per projects folder (file lock) and one worker (tested). |
| D4 | A job that is running when the app stops is lost; resume needs a click | 🟡 Partial | Low · P2 | Persistent queue (as D3); resume automatically on startup when it is safe |
| D5 | `project.json` keeps the full log and grows without limit | 🛡️ Blocked | Low · P2 | Move the log to `log.jsonl` (append-only) and keep the last 200 events in `project.json` **Done:** latest 300 entries in project.json, older in `log-archive.jsonl`. |
| D6 | No spending limit. Veo mode, retries or BHIM loops can run up a Gemini bill | 🛡️ Blocked | High · P0 | Track the cost of every call (tokens, images, TTS seconds, Veo seconds) in one ledger; daily and per-project budgets in `.env`; stop and ask when a budget is reached **Done:** spend ledger for every call, Spend page, soft budget reminders (never blocks). |
| D7 | Quota or rate-limit errors pause a job; nothing limits requests across projects | 🛡️ Blocked | Medium · P1 | One global rate limiter per model (token bucket), and retries with backoff and jitter in one place **Done:** global `GEMINI_MAX_PARALLEL` limit, backoff with jitter. |
| D8 | Intermediate files are deleted after final approval; later edits need everything regenerated | 🟡 Partial | Low · P2 | Option to keep intermediates for N days, or keep images and audio but drop the clips |

### Content and compliance
| # | Item | Status | Notes / fix |
|---|---|---|---|
| C1 | YouTube "altered or synthetic content" disclosure reminder | ✅ | In the YouTube kit |
| C2 | Sound-effect licences (CC0/PD/CC BY only, credits) | ✅ | |
| C3 | Licences of music you add to `assets/music` aren't recorded | 🟡 | Add a licence field to the sound library and refuse unknown licences in monetised videos |
| C4 | Fact-checking for factual genres | ✅ | Research with sources; unverified claims are not stated as fact |
| C5 | Safety review of the generated script (hate, medical or legal claims, children's content) | 🟡 Partial | Add a moderation pass before script approval, with stricter rules for the kids genre **Done:** AI check of every draft (safety, policy, facts); suggestions only. |

---

## 3. Missing features

| Feature | Status | Priority | Why |
|---|---|---|---|
| Upload to YouTube directly (YouTube Data API: title, description, chapters, thumbnail, schedule, "made for kids", AI-disclosure flag) | ❌ | P1 | Removes the last manual step |
| Publishing calendar and queue per channel | ❌ | P2 | Regular uploads |
| Analytics feedback (views and retention per video → better hooks and titles) | ❌ | P2 | Learn what works |
| Spend dashboard (per project, channel and month) | ✅ | P0 | See D6 |
| Trash and restore | ✅ | P0 | See D1 |
| Version history for the script and scenes (undo, compare drafts) | 🟡 | P1 | Drafts are saved as files, but there is no compare or restore view |
| Shorts / Reels (9:16) from the long video: auto-picked best moments | ❌ | P1 | Social thumbnails exist, but not vertical video |
| Burned-in subtitles without libass (Pillow-rendered subtitle images) | 🟡 | P2 | Subtitles are currently only .srt on your machine |
| Multiple users and roles (writer, reviewer, publisher) | ❌ | P2 | Needed for a team |
| Background music generation or a licensed music library | 🟡 | P2 | Built-in ambience pads only |
| Other languages (English, Bengali, Assamese…) | ❌ | P2 | Pipeline is Hindi-specific in prompts and fonts |
| UI in Hindi; keyboard and screen-reader accessibility | ❌ | P2 | |
| Notifications when a long job finishes (desktop, email or WhatsApp) | ❌ | P2 | Long videos take hours |

---

## 4. Making the codebase industry grade

### Structure today
- **Three very large files:**
  - `app/pipeline.py` (1,566 lines): every pipeline step in one file.
  - `app/main.py` (1,319 lines): every API route, the request models and all validation.
  - `static/app.js` (1,604 lines): every screen of the UI.
- **No tests in the repository.** The fake-AI end-to-end tests I ran exist only in a temporary scratch folder.
- **No CI, no formatter or linter, no type checking, no Docker image.**
- **Logging is `print`/`traceback`;** there is no log file or log levels.
- **Deprecated code:** FastAPI `@app.on_event("startup")` is used 3 times; it should move to `lifespan`.

### Target layout
```
app/
  api/            # FastAPI routers, one file per area
    projects.py  research.py  script.py  media.py  series.py  channels.py  branding.py  bhim.py
  core/           # config, security (key guard, local-only middleware), logging, errors, costs
  domain/         # pure logic, no I/O: genres, beats, series planning, script checks
  services/       # AI and media adapters: gemini.py, llm.py, tts.py, images.py, veo.py, ffmpeg.py, sfx.py
  pipeline/       # one module per step: research.py, script.py, voice.py, images.py, assemble.py, finalize.py
  storage/        # project repository (JSON today, swappable for SQLite/Postgres), trash, backups
  jobs/           # queue, rate limits, budgets, resume
  bhim/           # unchanged layout, plus sandbox backends (macOS, container)
web/              # front end split into modules (or Vite + a small framework)
  screens/ research.js script.js voice.js images.js review.js parts.js bhim.js channels.js
tests/
  unit/  integration/  e2e/      # the fake-AI end-to-end tests go here
docs/
```

### Engineering checklist
| Item | Status | Priority | Action |
|---|---|---|---|
| Automated tests (unit plus fake-AI end-to-end) in `tests/` | ✅ | P0 | Move the scratch tests in, use `pytest`, and use a fake Gemini fixture so tests cost nothing |
| CI (GitHub Actions: lint, type check, tests on every push) | ✅ | P0 | One workflow file |
| Formatter and linter (`ruff format`, `ruff check`) plus pre-commit | 🟡 | P1 | |
| Type checking (`mypy` or `pyright`) on `domain/` and `services/` first | ❌ | P1 | |
| Split `pipeline.py`, `main.py` and `app.js` as in the target layout | ✅ | P1 | Do it step by step, behind the tests |
| Pinned dependencies and lock file | ✅ | P1 | See S9 and S10 |
| `pyproject.toml` instead of `requirements.txt` | 🟡 | P2 | |
| Structured logging (JSON lines, levels, request and job IDs) to `logs/` | 🟡 | P1 | |
| Error IDs shown to the user; tracebacks kept only in logs | ✅ | P2 | See S14 |
| FastAPI `lifespan` instead of `on_event` | ✅ | P2 | |
| Health endpoint (`/api/health`: FFmpeg, raqm, disk space, key present) | ✅ | P2 | `/api/system` partly covers it |
| Dockerfile (FFmpeg with libass and harfbuzz, fonts, non-root user) | ❌ | P1 | Fixes the libass gap; makes setup the same everywhere and gives BHIM a container sandbox (S5) |
| Database for project metadata (SQLite first) | ❌ | P2 | Needed for multiple users, search and analytics; files stay on disk |
| Settings validated at startup (pydantic-settings) | 🟡 | P2 | `config.py` reads the environment by hand |
| `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, licence | 🟡 | P2 | |
| Release tags and semantic versions | ❌ | P2 | |
| README covering setup, features and limits | ✅ | – | |
| Secret handling (key guard, `.env` out of git) | ✅ | – | Plus S4 |

---

## 5. Suggested order of work

**P0 — before sharing or deploying**
1. `chmod 600 .env` and enforce it in `run.sh` (S4).
2. Refuse unsandboxed code execution (S5).
3. Trash and restore instead of permanent delete (D1).
4. Backups of `projects/` and `workspace/` (D2).
5. Cost ledger, budgets and a spend view (D6).
6. `tests/` with the fake-AI end-to-end tests, plus GitHub Actions CI.

**P1 — next**
1. Lock dependencies and stop reinstalling at startup (S9, S10).
2. Validate slugs (S8).
3. Global rate limiter (D7).
4. Prompt-injection guards and cost confirmations in BHIM (S7).
5. `ruff` and `mypy`; structured logs.
6. Split the three large files.
7. Dockerfile with FFmpeg + libass.
8. Upload to YouTube; Shorts from long videos.

**P2 — later**
- A database.
- Multiple users and login.
- Analytics feedback.
- More languages.
- Notifications.
- Hindi UI and accessibility.

---

## Still open (after 2.0.0)

| Item | Priority |
|---|---|
| Upload to YouTube directly; Shorts/Reels from long videos | P1 |
| Type checking (mypy/pyright) | P1 |
| Dockerfile with FFmpeg + libass (burned-in subtitles, Linux sandbox) | P1 |
| Hash-pinned installs; Dependabot | P2 |
| Per-session tool-call limit for BHIM | P2 |
| Database, multiple users and login (only needed before going beyond one computer) | P2 |
| Local image-to-video model (free animation) - next planned step | P1 |
