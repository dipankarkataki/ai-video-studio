# Changelog

## 2.0.0 — 28 Nov 2026

### Structure
- **Code split by area:** `app/` is now packages: `core`, `ai`, `media`, `studio`, `pipeline` (one module per production step) and `api` (one router per area). `main.py` only builds the app.
- **Front end:** `app.js` is split into 13 files in `static/js/`.
- **Tests:** pytest suite with every AI call faked. It covers:
  - security,
  - a full video,
  - research choices,
  - dialogue,
  - scene editing,
  - long videos,
  - spend,
  - the Advisor,
  - backups,
  - code structure.
- **Tooling:** `pyproject.toml` (ruff, pytest), `Makefile`, GitHub Actions CI, `requirements.lock` and `requirements-dev.txt`.
- **Startup:** FastAPI `lifespan` replaces the deprecated startup events.

### New
- **🧭 Advisor on every project:**
  - free rule checks with one-click fixes;
  - an AI check of each script draft (facts, safety, YouTube policy, hook, pacing, pronunciation);
  - automatic, recorded fixes for common mistakes.
- **💰 Spend:** every Gemini call is recorded per project, step and month; a soft monthly budget gives reminders only.
- **🗑️ Trash:** delete is now restorable for 30 days, including long videos with their parts.
- **🩺 System check** and **daily backups** (text data only, no media, no keys).
- **Cost savings:**
  - unchanged voice lines are reused when a scene is re-recorded;
  - an optional cheaper model for light tasks (`GEMINI_FAST_MODEL`);
  - a global limit on parallel AI calls avoids rate-limit pauses.
- **Long videos:** manual "Start part N" and "Merge all parts" buttons.
- **Research:** can be skipped before, during or after it runs.

### Security and reliability
- **BHIM's code:**
  - BHIM refuses to run code when no OS sandbox is available;
  - BHIM ignores instructions found in web pages, files and tool results.
- **Project ids:** validated before any file path is built.
- **Downloads and files:**
  - sound-effect downloads check the host again after redirects;
  - XML is parsed with defusedxml.
- **Errors:** they show an id; tracebacks are kept in `logs/app.log`.
- **Running the app:**
  - only one studio runs per projects folder;
  - `run.sh` installs locked versions only when they change, sets `.env` to `600` and starts one worker.
- **Project log:** `project.json` keeps its latest 300 log entries; older ones go to `log-archive.jsonl`.
