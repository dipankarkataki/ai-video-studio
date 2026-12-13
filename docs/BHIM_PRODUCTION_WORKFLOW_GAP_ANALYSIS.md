# BHIM production workflow: gap analysis

13 December 2026. Branch `restructure`, commit `4c3dadf` plus the uncommitted M1 work. **Analysis only.** No code, data, configuration or existing document was changed.

Companion documents: [architecture](BHIM_UNIFIED_ARCHITECTURE_PROPOSAL.md), [roadmap](BHIM_PRODUCTION_ENGINE_ROADMAP.md), [local AI feasibility](BHIM_LOCAL_AI_FEASIBILITY_REPORT.md).

**Source of truth.** The Master Engineering and Intelligence Transformation Document is not in this repository. This analysis follows [the roadmap](BHIM_IMPLEMENTATION_ROADMAP.md) and [audit](BHIM_PHASE_1_REPOSITORY_AUDIT.md) derived from it. Anything the master document says beyond them has not been checked.

**Evidence levels.** *Data*: counted from local files. *Code*: read in source, not exercised. Nothing was run against a paid service.

## 1. Summary

BHIM already covers most of the video's planning and approval flow. The main gaps are not new AI models. They are **safe takes, asset history, spending control for video, and a character library that outlives one project**.

### Fix before adding features

| # | Finding | Evidence | Level |
|---|---|---|---|
| P1 | **A paid video request can be sent again after a dropped connection or timeout.** `_omni_video` and the Veo start call use `_retry` with its default `idempotent=True`, up to 4 attempts. `_transient` says billed creations must pass `False`. The ledger records only a success, so Google could bill more than BHIM shows | `app/ai/gemini.py` `_retry`, `video`, `_omni_video` | Code; not reproduced |
| P2 | **The studio is set to paid AI video.** `VIDEO_MODE` is `"ai"`, although your stated direction is stills only | `workspace/settings.json` | Data |
| P3 | **A rejected picture or clip is deleted at once, and a redraw overwrites the same file name.** There is no version to go back to | `api/approvals.py` reject routes, `jobs.delete_rejected`, `storage.image_file` | Code |
| P4 | **The monthly budget never stops work.** Only the remote daily limit blocks | `core/costs.py` header; `core/remote.py` | Code |

### Money and storage (data)

| Measure | Value |
|---|---|
| Estimated AI spend recorded | $231.58 in 4,291 entries |
| By kind | video $86.24 (37%), pictures $82.93, text $59.53, voice $2.89 |
| Finished videos | $3.54 to $8.65 each, except two at $27.20 and $36.65 (I infer these used AI clips) |
| Shots with a video clip | 157; about $0.55 per clip including tests and redos |
| Pictures the inspector redrew | 52 of 488 shots (11%); 15 still flagged |
| `projects/` | 30 GB, of which 12 GB is `work/` intermediates. 84 GB disk free |

Costs are BHIM's estimates, not your Google bill.

## 2. Capability audit

Status: **I** implemented, **P** partial, **M** missing, **NV** not verified.

| Capability | Status | Where | What exists | Limits and opportunity |
|---|---|---|---|---|
| Project management | I | `studio/storage.py`, `api/projects.py` | Folder per video, atomic `project.json`, parts, episodes, shorts | JSON plus optional database mirror |
| Video workflow | I | `api/approvals.py`, `pipeline/` | research → script → voice → test image → images → (clips) → review → done; approval at each paid step | |
| Script | I | `ai/llm.py`, `pipeline/script.py` | Research, own-script adaptation, review, predicted impact | Rewrites of weak scenes are roadmap T15 |
| Scenes and shots | I | `ai/llm.py` `plan_shots`, `pipeline/scenes.py` | Shots timed from measured speech; edit, add, remove, replan | Shot ids are reused on replan, so they cannot serve as permanent asset ids |
| Images | I | `pipeline/images.py` | Style reference, character sheets, continuity ledger, inspector, batch at half price, picture memory, library reuse | One current picture per shot |
| Video clips | I | `pipeline/clips.py` | Test clip, batch, per-shot reject and redo, cost estimate | Finding P1 |
| Voice | I | `pipeline/voice.py`, `ai/voices.py` | Casting, delivery tags, spoken-tag check, line cache, per-scene re-record | No per-line re-record in the interface (NV); no take comparison |
| Music and effects | I | `media/sfx.py`, `media/sounds.py`, `ai/llm.py` `design_sound` | Licence-checked effects, ambience beds, per-scene choice | Music is your file or library, not generated |
| Captions | I | `media/ffmpeg.py` `make_srt`, `burn_subtitles` | Built from the approved text and line timings | Not checked against what the voice actually said |
| Assembly | I | `pipeline/assemble.py`, `pipeline/looks.py` | Picture-to-word timing, camera moves, transitions, ducking, loudness, intro and ending, preview | Output fixed at 1920×1080, 30 fps |
| Quality checks | P | `media/ffmpeg.py` `quality_check`, `studio/quality.py`, `ai/local_checks.py`, `ai/inspect.py` | Decode, size, length, black, frozen, clipping, loudness, dead air, duplicates, script lint, picture inspection | No caption or speech check; continuity across scenes not checked |
| Approvals | I | `jobs.approve`, `api/approvals.py`, `api/autopilot.py` | Recorded with who and when; autopilot stops before paid clips | No per-asset lock |
| Asset storage | P | `storage.py` | Named by scene and part | No asset record, version or lineage (P3) |
| Production history | P | project `log`, `made_with`, `guidelines`, `tracking.py` | Events, model names and guideline versions per project | Not per asset |
| Agents and orchestration | I | `bhim/orchestrator.py`, `agents.py`, `factory.py`, `frontdesk.py` | Manager, specialists, budgets | Agents do not get channel knowledge (roadmap T11) |
| Jobs | P | `pipeline/jobs.py`, `core/executors.py`, `core/tasks.py`, `studio/revive.py` | Per-video serial queue, 8 videos at once, stop, resume from checkpoint | See section 3, I |
| Retry and errors | P | `ai/gemini.py`, `jobs._parallel` | Backoff, quota pause, one failed shot does not stop the rest, retry failed | P1; attempts are not counted per asset |
| Models | P | `core/config.py`, `ai/gemini.py` | Settings choose Gemini models | One provider, no backend interface |
| Cost | P | `core/costs.py`, `studio/cost_review.py`, spend pages | Ledger per call, meters, per-video review and fixes | No backend, attempt, outcome or asset id; video failures unrecorded |
| Memory and guidelines | P | `playbook.py`, `lessons.py`, `guidelines.py`, `series.py`, `episodes.py`, `bhim/skillbook.py` | Lessons; rejections become rules (`lessons.from_redo`); look, characters and voices pass to parts and episodes | No channel-level library of characters, places or props |

## 3. Findings by requested area

### A to E. Control centre

| Section | Exists | Missing |
|---|---|---|
| Monitor | Runs and queue page, job progress per video, agent task list, spend | Time remaining, resource use, one view across videos. Overlaps roadmap T22 |
| Projects | Project, parts, episodes, scripts, shots, final video | Character, location and prop pages; asset history |
| Production memory | See above | Persistent entities |
| Settings | `studio/prefs.py` with history: models, picture mode, budgets, motion | Backend choice, hard spend caps |
| Intelligence | Grow page, ideas, trends, attention, coach, Doctor | Roadmap M3 to M5 cover this. **Do not build a second one** |

### Production memory: extend or separate?

Keep **one storage system and one context builder**, with two record types. The playbook holds *lessons* ("what works"), with confidence that rises and falls. Production memory holds *facts* ("Reema wears a red shawl"), which change only when you change them. Mixing them would let learning rewrite a character.

### Character consistency

Today: a four-view turnaround sheet, a six-expression sheet, up to 4 character references plus the style picture on each request, exact description text repeated, a per-scene ledger (place, time, props, wardrobe) and an inspector that compares with the sheets.

| # | Item | Status | Note |
|---|---|---|---|
| 1 | Reference sheets | I | |
| 2 | Facial angles | P | Full-body front, three-quarter, side, back; no dedicated close face angles |
| 3 | Expressions | I | |
| 4 | Full body | I | |
| 5 | Clothing | P | Ledger is per scene; no named outfits across episodes |
| 6 | Identity between scenes | P | Within a video, and passed to parts and episodes by id or name |
| 7 | Reference conditioning | I | |
| 8 | Face techniques | M | Embedding or swap tools need local models; some have non-commercial licences (NV) |
| 9 | Character LoRA | M | Not possible on the Gemini image API as used here; needs local or hosted training |
| 10 | Identity validation | P | Inspector at draw time; no score kept, no check across videos |

Text alone does not guarantee a consistent face, and references do not either: they raise the odds. A person still has to look.

Profile fields today: `id`, `name`, `description_en`, `age`, `gender`, `personality`, `voice`, `voice_why`, `ref_image`, `face_image`. Missing: structured appearance, outfits, accessories, approved variations, things to avoid, per-character instructions.

### Story and shot intelligence

| Requested per shot | Today |
|---|---|
| Shot id, scene id, duration | yes |
| Characters | `people_in_frame`, `extra_people` |
| Visual prompt, setting | `image_prompt_en`, `setting` |
| Camera movement | `camera`, `motion_prompt_en` |
| Lighting, environment | inside `setting` and the ledger |
| Dialogue | `narration_part`; speakers on scene beats |
| Emotion | on scene beats |
| Continuity | `continuity`, `ledger` |
| Generation settings, asset references, approval | **missing** (one file path and a status) |
| Camera angle, shot type, location reference, negative prompt | **not stored as fields** |

Selective regeneration of one shot works today and does not redo the episode.

### Takes, locking and lineage

Missing. Closest pieces: `fresh=True` takes, picture memory (keeps a copy for 60 days, keyed by request, not browsable), and episode kits.

### I. Queue and automation

| Requirement | Status |
|---|---|
| Order per video, parallel across videos | I |
| Stop, resume, cancel | I (stop then resume serves as pause) |
| Retry failed shots, resume after restart or sleep | I (`revive.py`, at most 2 tries) |
| Overnight work | I (autopilot, economy batch) |
| Queue survives a restart | **P**: names are saved, the work is not; on start the queue is emptied and only the cut-off step is resumed (`main.py`) |
| Dependencies, priority, resource limits for local models, time remaining | M |

The agent manager should **not** run long renders. It already does not: video steps use `jobs.py`. Keep that separation.

### J. Voice, audio, lip-sync

Persistent voices, delivery, ducking and loudness exist. A voice fix re-records changed lines only. Missing: take choice per line, noise reduction (not needed for synthetic speech), lip-sync (no code), and a check that captions match the audio.

### K. Assembly

Strong already. Missing: export profiles (vertical exists only through `shorts.py`, NV for general use), and thumbnail frames from the final video. FFmpeg renders; it is not an editor. Editability comes from keeping `project.json` and the source assets, which BHIM does.

### L. Quality assurance

| Check | Method | Status |
|---|---|---|
| Missing shots, order, missing assets, failed renders | Code | I in part (the "all scenes present" line is always true in stills mode: `assemble.py`) |
| Black, frozen, clipping, silence, length, aspect | Code | I |
| Caption timing and text against audio | Local speech recognition | M |
| Character and continuity | AI, then you | P |
| Story, taste, facts | You | I (approvals) |

No AI check should approve a creative decision. Today the inspector can redraw once but cannot approve.

## 4. Do not rebuild

Orchestrator and agents, `jobs.py` queue, cost ledger, `guidelines`, `playbook`, `lessons`, project storage, assembly, sound library, YouTube modules, spend and Grow pages, remote access.

## 5. Risks and dependencies

| Risk | Note |
|---|---|
| Uncommitted M1 and parts work in the tree | Commit before production work starts |
| `youtube._write` temporary-file defect | Reported in the M1 report, still open |
| Keeping takes uses disk | 30 GB already used; needs a retention choice |
| Keeping rejected files changes a deliberate behaviour | Needs your decision |
| Two roadmaps editing the same files | `costs.py`, `gemini.py`, `jobs.py`, `llm.py`, `static/js` |
| No browser tests | New screens need manual checks |

## 6. Correction to my earlier report

[REPORT_LOCAL_AI_DRAMA_VIDEO.md](REPORT_LOCAL_AI_DRAMA_VIDEO.md) suggested adding a list of props and rules to every picture prompt. The per-scene ledger already does much of this. The real gap is memory **across scenes and projects**.
