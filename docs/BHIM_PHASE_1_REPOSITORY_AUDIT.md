# BHIM Phase 1: Repository Audit

Audited on 13 December 2026: the `restructure` branch at `4c3dadf`, plus the uncommitted "part labels" fix. No code was changed by this audit.

**How to read it.** *Verified* means checked by running code or reading stored data. *Read* means taken from the source without exercising it. Data counts come from the owner's working copy and are not in git.

## 1. Summary

BHIM is already much more than a video generator. It has a gated production pipeline, a manager with specialist agents, YouTube analytics, a learning playbook, a Postgres history database, a free self-audit and about 300 tests. The master document's vision is mostly an **extension** of this, not a rebuild.

The weak point is the **feedback loop**: the parts exist, but data does not flow through them.

| # | Finding | Severity |
|---|---|---|
| F1 | With a channel selected, no project counts as belonging to it, so retention-to-scene learning, post-mortems and the report card are empty | **Critical** |
| F2 | Predictions are stored but none has ever been compared with a result (follows from F1) | High |
| F3 | Agent runs do not record model, prompt version, tokens or the context used | High |
| F4 | There is no shared intelligence context: BHIM's agents do not receive channel, playbook or analytics knowledge automatically | High |
| F5 | Lint fails locally (9 errors), and CI runs the same lint, so CI is expected to fail | Medium |
| F6 | No fixed AI evaluation set: prompt and model changes are not measured | High |
| F7 | Too little history for predictive models | Constraint |

## 2. Architecture and technology

| Area | What is used |
|---|---|
| Backend | Python 3.10+, FastAPI, one uvicorn worker (`app/main.py`) |
| Frontend | Plain JavaScript, no build step (`static/`, about 5,300 lines in `static/js`) |
| Storage | JSON files are the source of truth (`app/studio/storage.py`); optional Postgres 17 for history (`app/db/`) |
| Data access | `psycopg`, hand-written SQL, numbered migrations; no ORM |
| AI | `google-genai`: text, speech, image, video (`app/ai/`) |
| Agents | Own orchestrator, no framework (`app/bhim/orchestrator.py`) |
| Background work | In-process queues and threads (`app/core/executors.py`, `tasks.py`, `app/pipeline/jobs.py`) |
| Media | FFmpeg, Pillow (`app/media/`) |
| Vector database | **None.** Chat messages have Postgres full-text search only |
| Authentication | None locally (bound to 127.0.0.1); signed paired devices remotely (`app/core/remote.py`) |
| Deployment | One macOS computer (`run.sh`, `docker-compose.yml`); CI in `.github/workflows/ci.yml` |

Size: about 26,000 lines of Python including 5,800 lines of tests, 210 routes. Largest modules: `app/ai/llm.py` (1,069), `app/studio/doctor.py` (1,000), `app/studio/growth.py` (872). `app/studio/` holds about 10,000 lines across 40 modules and is the main place where responsibilities have piled up.

The layering (`api` → `bhim`/`pipeline` → `studio`/`ai`/`media` → `core`) is described in `docs/ARCHITECTURE.md` and checked in `tests/test_structure.py`. See `README.md` for the flow diagrams.

## 3. Agent inventory

### 3.1 BHIM agents (`app/bhim/agents.py`)

Each is a spec (role prompt, tool allow-list, rounds, model tier, budget) running a tool loop. Output is a fixed dictionary: `task_id, status, summary, output_text, files, tools_used, validation, errors, pending`.

| Agent | Responsibility | Rounds | Tools (main) | Limitation |
|---|---|---|---|---|
| Content Writing | Research, fact-check, write | 16 | web research, fact check, files | No channel or analytics knowledge |
| Media | Images, voice, documents, conversions | 24 | image, speech, ambience, documents | |
| Creator | Complete deliverables, video projects | 32 | documents, video tools | Overlaps Content and Media |
| Tools Manager | Adds missing capability | 12 | sandbox, packages | |
| BHIM direct | Small jobs | 14 | code, research, documents | Overlaps Content |
| Temporary (`factory.py`) | One task, then removed | set per design | allow-listed | |

The manager prompt is `BHIM_CORE` in `orchestrator.py`. It plans, runs up to 3 tasks in parallel, reviews each result and retries once. `frontdesk.py` answers messages sent while agents work. **Error handling (read):** per-task failure cancels dependants; quota pauses; transient errors retry (`app/ai/gemini.py`).

### 3.2 Specialist AI steps (one call each, not autonomous agents)

| Step | Module | Analyses data, or follows a prompt? |
|---|---|---|
| Researcher | `ai/llm.py` `research` | Searches the web |
| Strategist | `ai/strategist.py` | Prompt, plus channel brief and attention numbers |
| Script writer, adapter | `ai/llm.py` | Prompt, plus playbook and lessons |
| Script reviewer and predictor | `ai/llm.py` `review_script` | **The model's own judgement; not calibrated** |
| Storyboard, sound | `ai/llm.py` | Prompt |
| Picture inspector | `ai/inspect.py`, `local_checks.py` | Looks at each picture; free duplicate check |
| Growth analyst, post-mortem | `studio/growth.py` | Reads real analytics |
| Market analyst | `studio/trends.py` | Reads real YouTube search numbers |
| Story scout | `studio/ideas.py` | Web research plus a YouTube crowding count |
| Video assistant | `studio/assistant.py` | Project state and tools |
| Coach | `studio/selfcheck.py` | Measured studio facts |
| Studio Doctor | `studio/doctor.py` | Rules only, no AI |

### 3.3 How context is shared

- **Video pipeline:** `jobs._channel_brief` and `ensure_brief` add channel profile, playbook selection, attention timing and lessons. This is the closest thing to a shared context.
- **BHIM tasks:** `orchestrator._context` passes a chat summary and the last 8 messages (cut at 800 characters), plus results of the tasks it depends on. **No playbook or analytics is injected (F4).**
- Agents never talk to each other directly.

## 4. Workflows

`research → script → voice → test_image → images → (test_video → clips) → review → done` (`app/api/approvals.py`, `app/pipeline/`). Every paid step waits for approval; `api/autopilot.py` can approve on the creator's behalf but stops before paid video clips. Interrupted work resumes (`studio/revive.py`).

Scheduled work (`studio/hub.py`, `main.py`): YouTube sync, analysis, demand map and attention model every few hours when due; Doctor every 20 minutes; daily backup.

## 5. Guidelines and prompt audit

**What works (read).** `studio/guidelines.py` catalogues 23 instructions with versions, undo, concerns and locked safety rules. `studio/playbook.py` keeps per-channel lessons with confidence, merging and replacement. `studio/lessons.py` turns repeated mistakes into rules without AI. 19 skill files sit in `app/bhim/skills/`.

**Gaps.**
- Several prompts are written inline and are not in the catalogue (script review, post-mortem, YouTube kit, titles, shots sound, front desk). `app/ai/llm.py` alone has 15 structured calls.
- Guideline versions are stamped on videos, but there is no evaluation before a change and no before/after measurement.
- Missing: subscriber conversion, series and end-screen strategy, source reliability classes (research only flags whether a link was seen in search), a dated store of official YouTube documentation.
- Outdated: `docs/USER_GUIDE.md` says long videos split above 30 minutes, while `core/config.py` uses 15 and 20 minutes; `docs/ARCHITECTURE.md` lists an older layout.
- Conflicts with the master document: its duration ranges (up to 25 minutes) exceed the studio's 20-minute maximum.
- Keep: the safety rule, data-is-not-instructions rule, never changing the creator's words, genre packs.

## 6. Database and data flow

Tables (`app/db/migrations/`): `yt_videos`, `yt_video_stats`, `yt_retention`, `scenes`, `scene_retention`, `demand_snapshots`, `ai_costs`, `attention_model`, `app_settings`, `app_settings_history`, `chat_sessions`, `chat_messages`, `failures`, `agent_runs`, `schema_migrations`.

```
YouTube APIs → workspace/youtube/*.json → warehouse.py → Postgres → attention.py → prompts
                                   └→ growth.py → insights, playbook, fixes → prompts
projects/*/project.json → scenes, links, predictions
```

**Verified contents:**

| Data | Count | Note |
|---|---|---|
| YouTube videos | 22 | none has `project_slug` or `genre` (F1) |
| Daily stat rows | 122 | 8 distinct days, from 30 November |
| Videos with a retention curve | 10 | |
| Scene timing rows | 192 | |
| **Scene retention rows** | **0** | F1 |
| Demand snapshots | 45 | 3 scan days |
| AI cost rows | 4,289 | |
| Attention model rows | 1,375 | grows on each recompute; no pruning seen |
| Scripts with a predicted impact | 12 | |
| **Post-mortems** | **0** | F2 |
| Recorded failures / agent runs | 12 / 378 | |

Weaknesses: `yt_videos` has no foreign key to projects; `scenes` and `scene_retention` have none either; `agent_runs` lacks model, tokens and prompt version; predictions live inside `project.json` without model or guideline version as a queryable record; retention is stored per sync day but metric definitions are not stored.

Data that could be used and is not yet: the creator's redo comments and script edits, approval and rejection history (`approvals`, `log`), picture inspector verdicts, cost per finished video, demand history over time.

## 7. Integrations

| Service | State |
|---|---|
| Gemini (text, speech, image, video, batch) | Complete; central retry, concurrency limit and cost ledger. Single provider, no fallback model |
| YouTube Data, Analytics, Reporting | Connected: videos, stats, retention, 90-day daily, traffic sources, search terms, demographics, impressions and CTR |
| YouTube upload | Complete (`studio/uploader.py`), resumable, on a click only |
| Freesound, Wikimedia | Licence-checked sound effects |
| Google Trends, news | **Not integrated** |

**Not collected (read, `studio/youtube.py`):** subscribers lost, new versus returning viewers, per-video traffic sources, views from subscribers, end-screen results. **Comments are not available:** reading them needs the permission to manage the channel, which the studio deliberately does not request.

OAuth (read): PKCE, refresh, revoke, multiple channels, token files readable by the owner only. Tokens are not encrypted at rest. Analytics data files are readable by other users of the computer (mode 644). The upload scope is requested with the read scopes.

## 8. Existing capabilities against the master document

| Capability | State |
|---|---|
| Gated video production, long videos, episodes, shorts | Complete |
| Manager, agents, temporary specialists, budgets | Complete |
| Cost tracking and spend pages | Complete |
| Guideline versioning and editing | Complete; evaluation missing |
| Self-audit (Doctor) and failure tracking | Complete |
| YouTube connection and sync | Mostly complete |
| Playbook learning | Partial: works from channel-level analysis; per-video loop broken |
| Attention and duration model | Partial: market and length data only; no scene data |
| Topic discovery | Partial: ideas, trends and crowding; **no opportunity score** |
| Genre intelligence | Partial: genre packs and demand map; no per-genre performance view |
| Script critic | Partial: review with scores; no rewrite of weak sections or timeline |
| Titles and thumbnails | Partial: options and a phone-size check; no three concepts, no experiment tracking |
| Subscriber conversion | Partial: subscribers gained only |
| Variation / originality check | Complete (local) |
| Source reliability classes, RAG, knowledge graph | Missing |
| Predictive models, calibration of predictions | Missing |
| Dashboard, video autopsy, content calendar, strategic advisor | Missing or partial (Grow page covers parts) |
| AI evaluation suite | Missing |

## 9. Bugs, technical debt and weaknesses

### F1. Projects are not matched to their channel (Critical, verified)
`storage.list_projects()` returns rows without `channel_id` or `settings`. `growth._mine()` reads exactly those fields, so with a channel profile in scope it returns False for every project. Verified: 15 of 17 projects have a valid channel in `project.json`, and 0 of 17 list rows do.

Affected: `growth.link_projects`, `growth.video_rows`, `growth.report_card`, `warehouse.ingest_channel`, `studio/ideas.discover` (does not see what was already made, so it may suggest it again), `studio/selfcheck.py`. The links already saved in 11 projects are not picked up either. `tests/test_growth.py` passes because it runs without a channel selected.

### Other findings
| ID | Finding | Where |
|---|---|---|
| F5 | 9 lint errors: unused imports, `zip` without `strict`, SHA-1 uses, 3 flagged SQL string builds | `pipeline/script.py`, `studio/references.py`, `studio/tracking.py` |
| F8 | `list_projects` parses every `project.json` on each call; several callers load them all again | `studio/storage.py`, `growth.py` |
| F9 | JSON files plus database mirror: two copies that can drift; single process only | `studio/storage.py`, `db/` |
| F10 | Very large modules mixing concerns | `ai/llm.py`, `studio/doctor.py`, `studio/growth.py`, `bhim/tools.py` |
| F11 | Doctor reports: AI prompts not cached, scripts often need several drafts, most pictures drawn at full price | `workspace/doctor.json` |
| F12 | A paired device has full control with no passphrase (owner's decision, 13 December): a lost unlocked phone is a full compromise until revoked | `core/remote.py` |
| F13 | No rate limit on the local API; cross-site check relies on the `Origin` header | `core/security.py` |
| F14 | BHIM sandbox is macOS only; elsewhere code does not run | `bhim/sandbox.py` |
| F15 | No automated test of the web page's behaviour | `static/` |
| F16 | Model and price defaults age quickly | `core/config.py` |

No secrets were found in tracked files or git history by their usual formats.

## 10. Reusable components

Build on these instead of creating parallel services:

| Need | Reuse |
|---|---|
| Intelligence context | `jobs._channel_brief`, `channels.brief`, `playbook.selection`, `attention.for_prompt`, `lessons.for_prompt`, `strategist.for_prompt` |
| Knowledge of what works | `playbook`, `lessons`, `skillbook` |
| Guideline versioning | `guidelines` |
| Background jobs | `core/tasks`, `KeyedSerialExecutor` |
| Cost and budgets | `core/costs` meters |
| Execution records | `tracking.py`, `agent_runs`, `failures` |
| Recommendations with evidence | `EVIDENCE` schema in `growth.py` and `trends.py` |
| Deterministic checks | `quality`, `variation`, `local_checks`, `calibration` |
| Audit and one-click fixes | `doctor`, `advisor` |

## 11. Recommendations

1. **Fix F1 and backfill first.** Every later intelligence feature learns from this link.
2. **Record before predicting:** a prediction record with model, prompt and guideline version, compared after publishing.
3. **One context builder** in Python, assembled from the functions above, used by the pipeline and BHIM.
4. **Calculate in code, explain with AI** (the studio's existing habit).
5. **Do not adopt** the master document's TypeScript interfaces or new `intelligence/` service tree as written: the project is Python. Use a small `app/intelligence/` package that calls existing modules.
6. **Defer** embeddings, a vector database, a knowledge graph and machine-learned models until the data justifies them. With 22 videos, confidence intervals on predicted views would not be meaningful.
7. Keep one user and one computer. "Tenant isolation" adds complexity with no current benefit.

## 12. Migration and testing strategy

- **Migration:** additive SQL migrations only; JSON stays readable; each milestone works with the database stopped; backfills are repeatable and free of AI calls unless approved.
- **Testing:** keep the fake-AI rule (`tests/conftest.py`), add a test with a channel selected for every growth function, make lint pass in CI, and add a fixed set of recorded AI cases. Live model evaluation costs money and should run only on request.

## 13. Risks

| Risk | Mitigation |
|---|---|
| Too little data for reliable conclusions | Show sample size and "low confidence"; rules before models |
| Backfilled post-mortems make paid calls | Count them first and ask |
| Wrong video linked to a project by title similarity | Show links for confirmation; keep manual override |
| Long prompts raise cost | Budget the context size; record what was included |
| Guideline changes making output worse | Evaluation set, approval, undo |
| YouTube quota (the demand map uses about a quarter of a day's units) | Incremental sync, cache |
