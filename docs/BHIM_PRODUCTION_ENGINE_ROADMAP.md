# BHIM production engine roadmap (proposed)

13 December 2026. **A proposal for review. Not part of the active roadmap, and nothing is approved.** Ids start with `PE` so they never collide with `M` and `T`. The working rules of [the implementation roadmap](BHIM_IMPLEMENTATION_ROADMAP.md) apply: one milestone at a time, then stop.

Priority P0 to P4. Size S, M, L, XL (relative, not hours). "Cost" means AI fees to build and test; tests use fakes.

## Progress, 13 December 2026

This records only what you approved item by item. The rest of this document is still a proposal, and it is not part of the active roadmap.

| ID | State |
|---|---|
| PE0 | Done and closed ([report](BHIM_PE0_REPORT.md)) |
| PE1 | **Complete and accepted**, with two outstanding faults; do not use economy picture batches until that fault is fixed ([plan](BHIM_PE1_PLAN.md), [report](BHIM_PE1_REPORT.md)) |
| PE2–PE8 | Not started, not approved |

PE0 and PE1 are in local commits; nothing is pushed.

## Overview

| ID | Goal | Priority | Size | Needs |
|---|---|---|---|---|
| PE0 | Stop possible double billing; settle decisions | P0 | S | nothing |
| PE1 | Spend preflight and hard caps | P0 | M | PE0 |
| PE2 | Safe takes, locks and lineage | P1 | L | T07 |
| PE3 | Character, place and prop library | P1 | L | PE2, T10 |
| PE4 | Saved queue and Monitor | P2 | L | PE2; merge with T22 |
| PE5 | Voice takes and caption checks | P2 | M | PE2 |
| PE6 | Production facts into learning | P2 | M | PE2, T09, T19 |
| PE7 | Local engine trial and backend interface | P3 | M | PE0, your approval to install |
| PE8 | Local motion, lip-sync, LoRA | P4 | XL | PE7 passes |

## PE0: Stop possible double billing

- **Objective:** a billed video request is never sent twice by accident.
- **Tasks:** pass `idempotent=False` on both video creation calls; record a ledger entry for a failed or unknown outcome; show "may have been charged"; you decide on `VIDEO_MODE`.
- **Reuse:** `_transient`, the picture-batch rule. **New modules:** none.
- **Files:** `app/ai/gemini.py`, `app/core/costs.py`, `tests/`.
- **Accept:** a simulated dropped connection gives one request and one ledger entry.
- **Tests:** dropped connection, timeout, 429, 503.
- **Cost:** $0. **Hardware:** none.

## PE1: Spend preflight and hard caps

**Status:** complete and accepted on 13 December 2026. Final run: 675 passed, 0 failed, 0 skipped; browser checks 21 of 21. Outstanding, not fixed: an economy-batch resume fault that can pay twice (do not use economy batches) and a video-page layout fault at about 1280 px with the BHIM panel shown. The work went beyond the outline below (job limit, ledger reservations, reconciliation, New video estimate); the [report](BHIM_PE1_REPORT.md) is the current description.

- **Switches:** "Stop at the budget" is off; the $510 monthly budget is a warning; no video has an approval.
- **Unverified:** enforcement uses BHIM's internal price estimates, not checked against live Google billing.
- **Open limitations:** estimates about 22% low on past videos; some billing rules assumed; a wrong reconciliation cannot be undone; existing videos need an amount once the switch is on. Full list in the report.

- **Objective:** you see and approve the maximum before paid work.
- **Tasks:** estimate total, job count, takes, maximum possible and retry rule; optional hard cap per video and per month (today's soft budget stays the default); retries and autopilot respect it.
- **Depends:** PE0. **Reuse:** `clips.cost_estimate`, `costs.meter`, `cost_review.py`, the remote spend check.
- **New:** `studio/preflight.py`. **Files:** `core/costs.py`, `pipeline/jobs.py`, `api/approvals.py`, `api/autopilot.py`, `static/js/steps.js`.
- **Accept:** no paid batch exceeds the approved maximum; a blocked job keeps finished work.
- **Tests:** cap reached mid-batch, parallel jobs, retry over cap.
- **Cost:** $0.

## PE2: Safe takes, locks and lineage

- **Objective:** nothing chosen or rejected is lost by accident.
- **Tasks:** asset records; a new take gets a new file; compare and choose; lock; rejection notes stored; "where did this come from".
- **Depends:** T07. **Reuse:** `storage`, `picture_memory` hashes, `lessons.from_redo`.
- **New:** `studio/assets.py`, `api/assets.py`. **Files:** `storage.py`, `pipeline/images.py`, `clips.py`, `voice.py`, `scenes.py`, `api/approvals.py`, `static/js`.
- **Accept:** redraw keeps the old take; a locked asset survives redraw, replan and resume; old projects open unchanged.
- **Tests:** overwrite, replan with reused shot ids, restart mid-take, project delete removes everything.
- **Cost:** $0 to build; each extra take is a paid call, made only when you ask.
- **Hardware:** disk. Needs your retention rule.

## PE3: Character, place and prop library

- **Objective:** continuity across projects and episodes.
- **Tasks:** channel library; structured profile with outfits and things to avoid; import from an existing project; pick entities at planning; add close face angles only when you ask; show inspector results per character.
- **Depends:** PE2, T10. **Reuse:** `series.asset`, `episodes.save_kit`, `_draw_character`, the ledger.
- **New:** `studio/library.py`, `api/library.py`. **Files:** `pipeline/images.py`, `ai/llm.py`, `series.py`, `static/js`.
- **Accept:** a new project can use a saved character with the same sheet and voice; editing the library leaves finished videos unchanged; no extra AI call to plan.
- **Tests:** versioning, channel separation, import, deleted project.
- **Cost:** $0 to build; new sheets are paid pictures.

## PE4: Saved queue and Monitor

- **Objective:** queued work survives a restart and is visible in one place.
- **Tasks:** job records with target, priority, dependencies, attempts; rebuild the queue on start; time remaining from past durations; one Monitor view. Resource gauges only after PE7.
- **Depends:** PE2; build the view together with T22. **Reuse:** `jobs.py`, `revive.py`, `core/tasks.py`, `tracking.py`.
- **New:** `api/jobs.py`. **Files:** `pipeline/jobs.py`, `main.py`, `static/js`.
- **Accept:** restart with three queued steps resumes all three once; stopped work stays stopped.
- **Tests:** restart, priority, cancel, no duplicate paid call.
- **Cost:** $0.

## PE5: Voice takes and caption checks

- **Objective:** fix one line without redoing a video, and catch speech errors.
- **Tasks:** per-line re-record and choose; optional check of recordings with `whisper.cpp` (installed on this Mac, unused by BHIM); flag mismatches, never auto-fix; export profiles.
- **Depends:** PE2. **Reuse:** `_tts`, line cache, `make_srt`, `quality_check`.
- **New:** `media/transcribe.py`. **Files:** `pipeline/voice.py`, `assemble.py`, `static/js`.
- **Accept:** Hindi accuracy measured on your own recordings first; ship the check only if false alarms are acceptable.
- **Cost:** $0 for the local check. A Whisper model download needs your approval.

## PE6: Production facts into learning

- **Objective:** know how a video was made when judging how it did.
- **Tasks:** store per published video: pictures per minute, motion mode, takes, redraws, cost; match retention to shot spans; report with sample sizes.
- **Depends:** PE2, T09, T19. **Reuse:** `assemble.shot_spans`, `warehouse.py`, `attention.py`, `calibration.py`.
- **New:** none; a migration. **Files:** `studio/warehouse.py`, `db/migrations/`, Grow page.
- **Accept:** every claim shows its video count; under 5 videos reads "not enough data".
- **Cost:** $0.

## PE7: Local engine trial

- **Objective:** measure before building.
- **Tasks:** one still-picture model on this Mac, the same 20 real shots as Gemini; record time, memory, pass rate, your blind preference. Build `ai/backends.py` only if it passes.
- **Pass:** you prefer or accept at least as many local pictures as cloud ones, at a time you can live with.
- **Depends:** PE0; your approval to install. **Files:** a throwaway script outside the app.
- **Cost:** a few cloud pictures for comparison, under $2 by the ledger's picture prices. **Hardware:** this Mac; model download of several GB.

## PE8: Long term

Local motion, lip-sync and character LoRA. **Outside your current direction** and impractical on this Mac ([feasibility](BHIM_LOCAL_AI_FEASIBILITY_REPORT.md)). Revisit only with an NVIDIA machine or rented GPU and a measured reason.

## Fit with M1 to M6

| Existing | Relationship |
|---|---|
| M1 (done, uncommitted) | PE6 relies on its video-to-project link |
| M2 T07 execution record | PE2 builds lineage on it. **Extend T07's fields; do not add a second record** |
| M2 T09, T10, T11 | PE6 uses T09; PE3 feeds T10 |
| M3 T15 | Shares `ai/llm.py` with PE3 |
| M4 T19, T22, T23 | T19 before PE6; T22 and PE4 are one screen; thumbnail variants are assets |
| M5 | Consumes PE6 |
| M6 | Unchanged |

## Order and parallel work

```
PE0 → PE1
T07 → PE2 → PE3, PE4, PE5 → PE6 (also needs T09, T19)
PE7 → PE8
```

Suggested sequence: **PE0, PE1, then M2, PE2, PE3, M3**, then the rest by need.

**Safe in parallel:** PE0 with M2 T08 or T12; PE7 with anything (separate script); PE5 with PE3.

**Not in parallel (same files):** PE0 or PE1 with T07 (`gemini.py`, `costs.py`); PE3 with T15 or T16 (`llm.py`); PE4 with T10 (`jobs.py`) or T22 (screens).

## Decisions for you

1. Approve PE0 on its own, ahead of everything?
2. Set `VIDEO_MODE` back to stills?
3. Keep rejected takes until the project is deleted, or for a fixed time?
4. Allow a local-model trial (PE7)?
5. Can you add the master document to `docs/` so this can be checked against it?
