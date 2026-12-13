# AI Video Studio (BHIM Studio)

A self-hosted studio that turns a topic, or your own script, into a finished **Hindi-narrated YouTube video**, with a human approval at every step. A manager agent called **BHIM** plans and delegates other creative work (research, documents, images, audio, code-made files) to a small team of AI agents.

It is one Python (FastAPI) process with a plain JavaScript front end, built for **one creator on one computer**. AI work goes to Google Gemini. Audio and video editing happens locally with FFmpeg and Pillow.

This README explains how the system works, for a developer or an AI assistant reading the repository for the first time.

| Read this | For |
|---|---|
| This file | Architecture, data flow, what each part does |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Every feature from the creator's side |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Code conventions |
| [SECURITY.md](SECURITY.md) | Protections and the tests that cover them |
| [docs/REMOTE_SETUP.md](docs/REMOTE_SETUP.md) | Using it from a phone |
| [docs/GUIDELINES.md](docs/GUIDELINES.md) | The editable instructions given to the AI |
| [CHANGELOG.md](CHANGELOG.md) | What changed |

## 1. The big picture

```mermaid
flowchart LR
  L["Browser on this computer<br/>127.0.0.1:8000"] --> G
  P["Paired phone or laptop<br/>WireGuard + TLS + signed requests"] --> RG["remote_guard"] --> G
  G["FastAPI app<br/>app/main.py"] --> API["app/api<br/>HTTP routes"]
  API --> PL["app/pipeline<br/>video steps"]
  API --> BH["app/bhim<br/>manager + agents"]
  BH --> PL
  PL --> ST["app/studio<br/>rules and data"]
  BH --> ST
  PL --> AI["app/ai"] --> GEM["Google Gemini"]
  BH --> AI
  PL --> MD["app/media"] --> FF["FFmpeg / Pillow"]
  ST --> FS[("projects/ and workspace/<br/>JSON files")]
  ST -.optional.-> DB[("Postgres in Docker<br/>history")]
  ST --> YT["YouTube APIs<br/>analytics and upload"]
```

**Design principles**

1. **Approve before you spend.** Nothing expensive runs before the step before it is approved.
2. **Never lose work.** Writes are atomic, interrupted jobs resume, delete goes to a trash, backups run daily.
3. **Never pay twice.** Pictures and voice lines are cached by exactly what was asked.
4. **Free where possible.** Many checks are plain code with no AI call.
5. **Files are the truth.** The database is optional.

## 2. How a video is made

```mermaid
flowchart LR
  A[research] --> B[script] --> C[voice] --> D[test_image] --> E[images]
  E -->|stills mode| H[review]
  E -->|AI video mode| F[test_video] --> G[clips] --> H
  H --> I[done]
```

The names are the values of `stage` in `project.json`.

| Stage | What happens | Code | The creator then |
|---|---|---|---|
| research | Web research with sources; unverifiable links are flagged | `pipeline/research.py` | approves, asks for more, or skips |
| script | A Hindi script written from the verified facts, or your own script adapted without changing its words. A light check flags facts, safety, hook and pronunciation | `pipeline/script.py` | edits and approves |
| voice | A voice is cast per character; narration and sound effects are recorded and measured | `pipeline/voice.py` | listens and approves |
| test_image | Shots are planned from the real spoken lengths; one picture sets the style | `pipeline/images.py` | approves, choosing draw now (economy batch, half price, is currently switched off) |
| images | All other pictures, each checked by a cheap inspector | `pipeline/images.py` | rejects any bad one, approves |
| test_video, clips | Optional: paid AI animation of each picture | `pipeline/clips.py` | approves the test clip, then the clips |
| review | FFmpeg joins everything, adds music and subtitles, runs quality checks | `pipeline/assemble.py` | watches and approves |
| done | YouTube title, description, chapters, tags and thumbnails | `pipeline/publish.py` | uploads with one click |

**Why voice comes before pictures:** the measured length of each line decides how many shots a scene needs, so picture and sound stay in step.

**Stills or AI video:** `VIDEO_MODE=stills` (default) makes motion from still pictures with zoom, pan and transitions, at no video cost. `VIDEO_MODE=ai` animates every picture with the video model, which is paid per second and is by far the largest cost.

**Autopilot** can be switched on per video. It presses the approve buttons for you and stops before paid AI clips.

**Long videos** are made in parts that share voices, characters and style, then merged (`studio/series.py`). **Episodes** continue a story as separate videos (`studio/episodes.py`). **Shorts** are cut from a finished video (`pipeline/shorts.py`).

### What happens on one click

1. The browser calls a route, for example `POST /api/projects/{slug}/script/approve`.
2. The route (`app/api/approvals.py`) checks the project is idle and at the right stage, then records the approval.
3. `pipeline/jobs.py` puts the step on that video's queue. One video's steps run in order; different videos run in parallel.
4. The step calls Gemini through `app/ai`. Each call passes a key guard, waits for one of `GEMINI_MAX_PARALLEL` slots, retries temporary errors and is written to the spend ledger.
5. Results are saved in the project folder and `project.json` is updated atomically.
6. The browser polls the project and redraws.

If the quota runs out, the step pauses. If the Mac sleeps, the network drops or the studio restarts, the step is marked interrupted and `studio/revive.py` resumes it (a limited number of times; never a step you stopped yourself). Other errors show a short error id; details go to `logs/app.log`.

## 3. BHIM: the manager and its agents

```mermaid
flowchart TD
  U[Your message] --> Q{Stop or resume word?}
  Q -->|yes| R[Handled at once, no AI call]
  Q -->|no| PLAN["BHIM plans: answer, ask one question, or list tasks"]
  PLAN --> S["Scheduler: independent tasks in parallel (max 3)"]
  S --> AG[Agent tool loop] --> V[BHIM reviews the result]
  V -->|not good enough, once| AG
  V --> DL[Deliver files and summary]
  U2[Message sent while agents work] --> FD["Front desk: answer, pass on as an instruction, or open a new chat"]
```

| Agent | Job |
|---|---|
| Content Writing | Web research, fact checking, articles, scripts |
| Media | Images, voice-overs, ambience, conversions, PDF / DOCX / XLSX |
| Creator | Complete deliverables; starts Hindi video projects |
| Tools Manager | Adds a missing capability, usually by installing a proven package |
| BHIM direct | Small jobs BHIM does itself |
| Temporary agents | Designed by the Agent Factory for one task, then destroyed; a recurring successful design can be made permanent |

- **An agent is a declarative spec** (role, allowed tools, rounds, model tier, budget) in `bhim/agents.py`. It can call only the tools it is shown.
- **Budgets are hard limits** per task.
- **Research stops when there is enough** (`bhim/research_limit.py`): a set number of supporting sources or searches.
- **AI-written code is untrusted:** a static check, then a macOS sandbox with no network, no keys and no access to your files. Without a sandbox it does not run.
- **Web pages and files are data:** instructions inside them are not followed.
- **The bridge** (`bhim/bridge.py`) lets a video's assistant panel hand bigger jobs to BHIM and lets BHIM apply results back to the video.

## 4. The learning loop

```mermaid
flowchart LR
  PUB[Published video] --> YT[YouTube analytics] --> AN[Analyst and post-mortem]
  AN --> PB["Playbook: lessons per channel"]
  PB --> NEW[Next script, pictures, title and edit] --> PUB
```

| Part | Module |
|---|---|
| Sync, analysis, weekly autopilot, "Fix next" | `studio/growth.py` |
| Plan before production (promise, angle, hooks) | `ai/strategist.py` |
| What India watches, per genre | `studio/trends.py` |
| Researched, less-covered story ideas | `studio/ideas.py` |
| Lessons the AI reads | `studio/playbook.py`, `studio/lessons.py` |
| Video, scene and picture timing from retention | `studio/attention.py` |
| Correcting scripts that run too long or short | `studio/calibration.py` |
| **Studio Doctor:** free audit of cost, failures and UX; some fixes are one click | `studio/doctor.py` |

## 5. What each folder does

### `app/core`: foundations, with no studio knowledge
`config.py` settings from `.env` · `security.py` local-only and cross-site guard · `remote.py`, `remote_setup.py` remote access · `costs.py` spend ledger · `executors.py` ordered queues on a shared pool · `tasks.py` background agent runner · `cancel.py` Stop · `instance.py` one studio per projects folder · `logs.py`, `metrics.py`, `errors.py`.

### `app/ai`: everything that talks to Gemini
`gemini.py` client, speech, images, video · `llm.py` structured text calls (research, script, shots, metadata, review) · `batch_images.py` half-price batch pictures · `picture_memory.py` reuse of identical pictures · `inspect.py`, `local_checks.py` picture checks · `intake.py` separates your script from your instructions · `strategist.py` · `voices.py` voice library · `english.py` language rules · `check_models.py`.

### `app/pipeline`: the production steps
One module per step (see section 2), plus `jobs.py` (queues), `resume.py`, `scenes.py` (edit, add, remove scenes after approval), `looks.py` (transitions and atmosphere) and `shorts.py`.

### `app/studio`: the studio's data and rules
`storage.py` projects on disk · `prefs.py` Settings · `channels.py`, `branding.py` · `genres.py`, `dialogue.py` · `policy.py` content rules and disclaimers · `guidelines.py` editable AI instructions · `advisor.py` per-project checks · `assistant.py` per-video chat · `overview.py` what needs attention · `quality.py`, `variation.py`, `cost_review.py`, `selfcheck.py` · `references.py` study another video · `library_reuse.py`, `missing_sounds.py` · `youtube.py`, `uploader.py` · `trash.py`, `backup.py`, `revive.py` · `tracking.py`, `warehouse.py` database history · `hub.py` list of background studio agents · plus the learning modules in section 4.

### `app/bhim`: the agent system
`orchestrator.py` plan, schedule, review, deliver · `agents.py` · `tools.py` tool registry · `factory.py` temporary agents · `frontdesk.py` chat stays free · `store.py`, `memory.py` chats · `sandbox.py`, `packages.py` · `docs.py` document builders · `skillbook.py` and `skills/` · `bridge.py` · `research_limit.py`.

### `app/media`: local audio and video
`ffmpeg.py` · `titlecard.py` · `sfx.py` licence-checked sound effects · `sounds.py` ambience · `disclaimer.py`.

### `app/api`: one router per area
`projects`, `approvals`, `editing`, `assistant`, `bhim`, `autopilot`, `grow`, `publish_page`, `channels`, `branding`, `sounds`, `files`, `spend`, `workspace`, `agents`, `doctor`, `guidelines`, `references`, `remote`, `tracking`, `system`, `health`.

### `static`: the web page (no build step)
`index.html`; scripts in `static/js` (start with `core.js`, `shell.js`, `project.js`, `steps.js`; `boot.js` runs last); `bhim.js` chat; `channels.js`; `remote.js` and `sw.js` pair a device and sign its requests; CSS files.

**Dependency direction:** `api` → `bhim` / `pipeline` → `studio` / `ai` / `media` → `core`.

## 6. Where data lives

Everything below is created on your computer and is **not in git**.

| Path | Contents |
|---|---|
| `.env` | API keys and configuration |
| `projects/<slug>/` | `project.json` (the source of truth), `PROGRESS.md`, research, script, audio, images, video, publish |
| `workspace/` | channels, spend ledger, BHIM chats and tools, settings, playbook, YouTube sign-in, remote devices and audit log |
| `train-data/` | what the studio learned from its mistakes |
| `backups/`, `logs/` | daily zip backups; application log |
| Docker volume | optional Postgres: YouTube history, scene retention, AI costs, chats, failures, agent runs |

Main keys of `project.json`: `topic`, `stage`, `settings`, `approvals`, `job`, `queue`, `research`, `script` (`scenes`, each with `beats`, `narration_hi`, `visual_en`, `shots`, audio and timing), `test`, `style_ref`, `final`, `log`.

## 7. Remote access and security

- By default the app listens only on `127.0.0.1`.
- Remote access is **off until enabled**. It is a second listener on a private WireGuard address, with your own TLS certificate.
- A device is paired once with a short-lived code. Its browser keeps a private key that cannot be exported and signs every request; replayed, stale or altered requests are refused.
- **A paired device has full control, with no passphrase.** Keep it locked, and revoke it under Remote access if lost.
- Still only on the host computer: remote on/off, address and port, connecting a YouTube channel, restarting, and `.env`.
- Remote AI spending has a daily limit. There is a pause switch and an audit log.
- **Do not expose this app to the internet or a shared network.** It has no user accounts.

Details: [SECURITY.md](SECURITY.md).

## 8. Models and cost

Set in `.env` or on the Settings page; model names change often, so check them.

| Use | Setting | Default in `config.py` |
|---|---|---|
| Research, script, planning | `GEMINI_TEXT_MODEL` | `gemini-4-carbon` |
| Light tasks | `GEMINI_FAST_MODEL` | same as the text model (`.env.example` sets a flash model) |
| Voice | `GEMINI_TTS_MODEL` | `gemini-3.8-flash-tts` |
| Pictures | `GEMINI_IMAGE_MODEL` | `gemini-nano-banana-2.1` |
| AI video (optional) | `VEO_MODEL` | `veo-3.1-generate-preview` (`.env.example` sets `gemini-omni-1.2-flash`) |

The Spend page shows estimates from your price settings. Your Google bill is the exact figure.

## 9. Run it

Needs Python 3.10 or newer, FFmpeg and a Gemini API key. It is developed on macOS; BHIM's code sandbox is macOS only.

```bash
brew install ffmpeg
cp .env.example .env      # then add your own GEMINI_API_KEY
./run.sh                  # creates .venv, installs locked packages, serves http://127.0.0.1:8000
docker compose up -d      # optional history database (set STUDIO_DB_PASSWORD and DATABASE_URL in .env first)
```

`brew install fribidi` enables Hindi text on title cards and thumbnails. An FFmpeg with libass burns Hindi subtitles into the video.

## 10. Develop

```bash
.venv/bin/pip install -r requirements-dev.txt
make test    # every AI call is faked: free, no key needed; FFmpeg and files are real
make lint    # GitHub Actions also runs lint and tests on every push
```

To add a feature: put the route in `app/api`, the long-running work in `app/pipeline`, the rules in `app/studio`, any AI call in `app/ai`, and a test with a fake AI in `tests/conftest.py`. Never commit `.env`, `projects/`, `workspace/`, `logs/` or `backups/`.

## Limits

- One user, one computer, one server process.
- AI output can be wrong: review facts, pronunciation and pictures before publishing.
- When uploading, declare altered or synthetic content.
- Fonts are under the SIL Open Font License (`fonts/OFL.txt`).
