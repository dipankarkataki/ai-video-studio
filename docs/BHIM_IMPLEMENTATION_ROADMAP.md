# BHIM Implementation Roadmap

Based on [BHIM_PHASE_1_REPOSITORY_AUDIT.md](BHIM_PHASE_1_REPOSITORY_AUDIT.md). **Nothing here is implemented until approved.**

## Working rules

1. One milestone at a time.
2. Each milestone ends with code, tests and a **completion report**: files changed, database and API changes, tests run and results, known limits, what remains.
3. Then work stops until the next milestone is approved.
4. No new paid AI calls unless stated and approved; new analysis folds into calls that already happen, or is plain code.
5. Reuse existing modules; additive migrations only.

Priority: P0 foundation, P1 core intelligence, P2 growth, P3 advanced, P4 later. Size: S, M, L, XL.

## Overview

| Milestone | Goal | Tasks | Priority |
|---|---|---|---|
| **M1** | Make the learning data true | T01–T06 | P0 |
| **M2** | Shared context, records and evaluation | T07–T12 | P0 |
| **M3** | Topic, genre, duration and script intelligence | T13–T18 | P1 |
| **M4** | Deeper analytics and growth tools | T19–T25 | P2 |
| **M5** | Learning from outcomes | T26–T29 | P3 |
| **M6** | Later enhancements | T30–T32 | P4 |

## M1: Make the learning data true (P0)

### T01 Match projects to their channel · S
- **Description:** include `channel_id` in `storage.list_projects()` rows (or make `growth._mine` load it); check every caller.
- **Depends on:** nothing. **Files:** `studio/storage.py`, `studio/growth.py`, `studio/ideas.py`, `studio/selfcheck.py`.
- **Outcome:** each channel sees its own videos.
- **Accept:** with a channel selected, `link_projects`, `report_card` and story scout see its projects and no other channel's.
- **Tests:** two channels, each with a finished project.

### T02 Link uploads and backfill history · M
- **Description:** re-run linking, list each project-to-video match for the owner to confirm, then fill `project_slug`, `genre` and `scene_retention`.
- **Depends on:** T01. **Files:** `studio/growth.py`, `studio/warehouse.py`, Grow page.
- **Outcome:** retention is tied to scenes.
- **Accept:** confirmed links have scene retention rows; a wrong link can be removed; no AI call.
- **Tests:** linking, unlinking, repeat backfill gives the same rows.

### T03 Run the missing post-mortems, with approval · S
- **Description:** show how many are due and their estimated cost, then run them once.
- **Depends on:** T02. **Files:** `studio/growth.py`, `api/grow.py`.
- **Accept:** predicted and real retention are both stored for each eligible video; nothing runs without a click.
- **Tests:** faked AI; eligibility rules.

### T04 Make lint and CI pass · S
- **Description:** fix the 9 lint errors; check the flagged SQL strings are safe or parameterise them.
- **Depends on:** nothing. **Files:** `pipeline/script.py`, `studio/references.py`, `studio/tracking.py`.
- **Accept:** `ruff check app tests` and the full suite pass, locally and in CI.
- **Tests:** existing.

### T05 Show data freshness and sync failures · S
- **Description:** show last sync, what each report returned, and why anything is missing (for example, comments are not permitted; a sign-in expired).
- **Depends on:** nothing. **Files:** `studio/youtube.py`, `api/grow.py`, `static/js/grow.js`.
- **Accept:** a failed report is visible, not silent.
- **Tests:** a failing report in a faked sync.

### T06 Tighten stored data · S
- **Description:** owner-only permissions for analytics files; limit growth of `attention_model` rows.
- **Depends on:** nothing. **Files:** `studio/youtube.py`, `studio/attention.py`.
- **Accept:** new and existing files are 600; an unchanged model adds no row.
- **Tests:** permissions; duplicate recompute.

## M2: Shared context, records and evaluation (P0)

### T07 Full execution record · M
- **Description:** add model, prompt id and version, tokens, context summary and input/output hashes to each AI run.
- **Depends on:** M1 approved. **Files:** new migration, `studio/tracking.py`, `ai/gemini.py`, `core/costs.py`.
- **Accept:** any script can be traced to model, guideline version and cost; no secrets or prompt bodies stored by default.
- **Tests:** record written with the database on; production unaffected with it off.

### T08 All prompts in the catalogue · M
- **Description:** move inline prompts into `guidelines`, unchanged in wording.
- **Depends on:** nothing in M2. **Files:** `studio/guidelines.py`, `ai/llm.py`, `studio/growth.py`, `bhim/frontdesk.py`.
- **Accept:** every AI step has an id and version; prompts are byte-identical to before.
- **Tests:** snapshot of each prompt.

### T09 Prediction ledger · S
- **Description:** store each prediction before publishing with confidence, model and guideline version.
- **Depends on:** T07. **Files:** migration, `pipeline/script.py`, `studio/warehouse.py`.
- **Accept:** one row per predicted video; a later draft replaces it until publication, then it is frozen.
- **Tests:** freeze rule.

### T10 Context builder · L
- **Description:** `app/intelligence/context.py` assembling channel, playbook, attention, lessons and recent performance, with a size budget and source list. Reuses existing functions.
- **Depends on:** T01, T07. **Files:** new package, `pipeline/jobs.py`.
- **Accept:** the pipeline gets the same or better context; the sources used are recorded; no other channel's data appears.
- **Tests:** content, size limit, channel separation.

### T11 Give BHIM the context · M
- **Description:** add the relevant slice to agent tasks.
- **Depends on:** T10. **Files:** `bhim/orchestrator.py`, `bhim/agents.py`.
- **Accept:** agents receive only what fits the task; average input tokens stay within an agreed limit.
- **Tests:** context present and bounded.

### T12 Evaluation set and output checks · M
- **Description:** fixed cases for research, review, titles and analysis; validate structured answers with Pydantic (already installed).
- **Depends on:** T08. **Files:** `tests/eval/`, `ai/llm.py`.
- **Accept:** a free run checks recorded answers; a paid live run happens only on request and reports cost.
- **Tests:** the set itself.

## M3: Core intelligence (P1)

### T13 Topic opportunity score · M
- **Description:** the master document's weighted score, computed in code from demand, crowding, channel fit and own history. Missing inputs are shown as missing, not guessed.
- **Depends on:** T02, T10. **Files:** `intelligence/topics.py`, `studio/ideas.py`, `studio/trends.py`.
- **Accept:** each idea shows score, inputs, sources and confidence.
- **Tests:** scoring, missing data.

### T14 Genre and duration evidence · M
- **Depends on:** T02. **Files:** `studio/attention.py`, Grow page.
- **Accept:** per genre: videos counted, views, retention, subscribers per 1,000 views, cost; small samples marked low confidence.
- **Tests:** aggregation.

### T15 Retention critic with rewrites · M
- **Description:** extend the existing review call to give a timeline and rewrites of weak scenes.
- **Depends on:** T12. **Files:** `ai/llm.py`, `static/js/impact.js`.
- **Accept:** same number of AI calls; the creator accepts each rewrite; own scripts are never changed silently.
- **Tests:** schema, apply one rewrite.

### T16 Source reliability classes · M
- **Depends on:** T12. **Files:** `ai/llm.py`, `pipeline/research.py`.
- **Accept:** facts are labelled verified, interpretation, tradition, folklore or unverified, in the existing research call.
- **Tests:** labelling and display.

### T17 Subscriber conversion basics · S
- **Depends on:** T02. **Files:** `studio/growth.py`, Grow page.
- **Accept:** subscribers per 1,000 views per video and genre, calculated in code.
- **Tests:** zero views, missing data.

### T18 Refresh guidance documents · S
- **Depends on:** nothing. **Files:** `docs/`.
- **Accept:** docs match the code's length rules and layout.

## M4: Growth intelligence (P2)

| ID | Task and description | Depends | Files | Accept when | Tests | Size |
|---|---|---|---|---|---|---|
| T19 | Collect more metrics: subscribers lost, per-video traffic, subscribed views | T02 | `youtube.py`, migration | Stored with definitions; unavailable ones labelled | Faked reports | M |
| T20 | Incremental, repeatable sync with retry | T19 | `youtube.py`, `hub.py` | A repeat adds no duplicates | Idempotency | M |
| T21 | Video autopsy: one page per published video | T03, T19 | `intelligence/autopsy.py` | Every claim shows its number | Rules | M |
| T22 | Command centre view | T19 | `api/`, `static/js` | Real data with freshness | API | L |
| T23 | Packaging lab: three thumbnail concepts, title tests, results | T09 | `publish.py`, Grow | Images only on request; results recorded | Faked AI | M |
| T24 | Series, call to action and Shorts suggestions | T10 | `llm.py`, `shorts.py` | Folded into the existing kit call | Schema | M |
| T25 | Dated store of official YouTube guidance | T08 | `intelligence/knowledge.py` | Each item has link and check date | Refresh | M |

## M5: Learning (P3)

| ID | Task and description | Depends | Files | Accept when | Tests | Size |
|---|---|---|---|---|---|---|
| T26 | Prediction against outcome report and correction | T09, T03 | `calibration.py` | Error shown with sample size | Maths | M |
| T27 | Guideline proposals with before/after evaluation and approval | T12, T26 | `guidelines.py` | No change without approval | Workflow | L |
| T28 | Knowledge search using Postgres full text first | T25 | `intelligence/retrieval.py` | Measured to help on the eval set | Retrieval | L |
| T29 | Statistical models for ranking and length | T26, **at least 100 linked videos** | `intelligence/models.py` | Beats the simple baseline on later videos | Time split | XL |

## M6: Later (P4)

| ID | Task and description | Depends | Files | Accept when | Tests | Size |
|---|---|---|---|---|---|---|
| T30 | Content calendar | T13 | `intelligence/`, UI | Plan is editable | API | M |
| T31 | Competitor tracking from public data | T20 | `youtube.py` | Public data only, within quota | Faked API | M |
| T32 | Knowledge graph, strategic advisor chat | T28 | new | Answers cite stored data | Eval set | XL |

## Order and parallel work

**Must be in sequence:** T01 → T02 → T03 → T26 → T29. Also T07 → T09, and T07 → T10 → T11.

**Independent (safe to do in parallel):** T04, T05, T06, T08, T18.

**Do not run in parallel** (same files): T01/T02 with T17 (`growth.py`); T08 with T15 and T16 (`llm.py`); T05, T06, T19 and T20 (`youtube.py`).

## Why this order

Scores, predictions and learning are only as good as the link between a video and how it performed, and that link is broken (T01). Records and versions come before new intelligence so that improvement can be measured. Models come last because there is not yet enough data.

## Decisions needed from the owner

1. Allow the YouTube "manage your channel" permission to read comments? The audit suggests **no** for now.
2. Keep the 20-minute maximum length, or adopt the master document's longer ranges?
3. Approve the paid post-mortems in T03 when the count and cost are shown.

## Recommended first milestone

**M1.** It is small, mostly free of AI cost, fixes a confirmed bug, and everything later depends on it.
