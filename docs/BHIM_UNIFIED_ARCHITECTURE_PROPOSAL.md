# BHIM unified architecture: adding the production engine

13 December 2026. **A proposal. Nothing here is built.** It extends [the implementation roadmap](BHIM_IMPLEMENTATION_ROADMAP.md) and does not replace it. Evidence is in [the gap analysis](BHIM_PRODUCTION_WORKFLOW_GAP_ANALYSIS.md).

## 1. Principles

1. One orchestrator, one job system, one cost ledger, one guideline store, one project store, one context builder.
2. Production is a part of BHIM, not a second product.
3. **BHIM decides; workers execute.** No agent holds a long render.
4. Files stay the truth; the database stays optional.
5. Calculate in code; use AI to explain or create.
6. Nothing paid or creative happens without your approval.

## 2. Components

| # | Component | Built from | Added |
|---|---|---|---|
| 1 | Central intelligence | `bhim/orchestrator.py`, roadmap T10 context builder | Production facts as one more context source |
| 2 | YouTube growth intelligence | `studio/growth.py`, `youtube.py`, `attention.py`, `trends.py` | Nothing new |
| 3 | Creative intelligence | `ai/llm.py`, `strategist.py`, `guidelines.py`, M3 tasks | Structured shot fields |
| 4 | Production engine | `pipeline/` | Takes, locks, cost preflight |
| 5 | Production memory | `series.py`, `episodes.py`, `channels.py` | Channel library of characters, places, props |
| 6 | Model execution | `ai/gemini.py` | A small backend interface; a local backend later |
| 7 | Job queue | `pipeline/jobs.py`, `core/executors.py`, `revive.py` | Saved job records |
| 8 | Asset management | `studio/storage.py` | Asset records with lineage |
| 9 | Performance and learning | `playbook.py`, `lessons.py`, `calibration.py`, M5 | Production attributes per published video |

## 3. Diagram

```mermaid
flowchart TB
  YOU[Creator] --> UI[Web app: Projects, Monitor, Library, Grow, Spend]
  UI --> API[app/api]
  API --> BH["BHIM orchestrator<br/>decides and delegates"]
  API --> GATE["Approval and spend gate"]

  subgraph Intelligence
    GI["YouTube growth<br/>growth · attention · trends"]
    CTX["Context builder (T10)"]
    CI["Creative<br/>strategist · llm · guidelines"]
    LEARN["Learning<br/>playbook · lessons · calibration"]
  end

  subgraph Production
    PIPE["pipeline: script, voice, images, clips, assemble"]
    MEM["Production memory<br/>characters · places · props"]
    Q["jobs: saved queue and workers"]
    EXE["Backend interface"]
    ASSET["Asset records, takes, lineage"]
  end

  EXE --> GEM[Gemini]
  EXE -. later, optional .-> LOC["Local tools: whisper.cpp, MLX, ComfyUI"]
  LEDGER[("One cost ledger")]

  GI --> CTX
  MEM --> CTX
  LEARN --> CTX
  CTX --> BH
  CTX --> CI
  BH -->|submits work| Q
  CI --> PIPE
  GATE --> Q
  Q --> PIPE --> EXE
  EXE --> ASSET
  EXE --> LEDGER
  ASSET --> PIPE
  PIPE --> PUB[Published video]
  PUB --> GI
  ASSET -->|how it was made| LEARN
  GI --> LEARN
```

## 4. Data flow: what to make, and how

1. **What:** ideas, demand and channel history give topic, genre and length (M3).
2. **Plan:** the context builder adds lessons, retention timing and the channel's characters and places.
3. **How:** shots are planned with those facts; you approve.
4. **Cost:** the gate shows count, estimate, maximum and retry rule.
5. **Make:** workers run jobs; each result becomes an asset record.
6. **Publish:** the video is linked to its project (M1, done).
7. **Learn:** retention is matched to scenes (exists), later to shots, and to how each was made.

**Limit on step 7.** A retention curve has about 100 points, so a 10-minute video gives one point per 6 seconds, close to your picture length. With 22 videos, conclusions about camera moves or models would be noise. Record the attributes now; draw conclusions only with a sample size shown.

## 5. New data

All additive. One JSON file per concern; database mirror optional.

**Asset record** (`projects/<slug>/assets.json`)

```
asset_id (never reused), kind (image | clip | voice | sound), scene, shot or line,
file, take, state (candidate | chosen | rejected), locked,
backend, model, prompt, settings, reference hashes, parent asset,
job id, cost entry, created, rejection note
```

`project.json` keeps pointing at the chosen file, so existing projects work unchanged and need no backfill.

**Library** (`workspace/channels/<id>/library/`): entity id, type (character, place, prop), name, appearance fields, outfits, voice, reference images, things to avoid, instructions, version. A project copies the version it used, so later edits never change finished videos.

**Job record** (extends today's `queue` list): id, step, targets, priority, depends on, state, attempts, approved maximum spend.

**Ledger** (same file, new optional fields): `backend`, `seconds`, `ok`, `attempt`, `asset_id`. These belong in roadmap T07, not in a second record.

## 6. Code layout

The smallest change that fits:

| Add | Purpose |
|---|---|
| `app/studio/assets.py` | Takes, locks, lineage |
| `app/studio/library.py` | Characters, places, props |
| `app/studio/preflight.py` | Estimate and spending cap |
| `app/ai/backends.py` | Interface: `capabilities`, `estimate`, `submit`, `status`, `cancel` |
| Extend `pipeline/jobs.py` | Saved jobs, priority |

No new framework, message broker or front-end build. `tests/test_structure.py` keeps enforcing the layering.

**Do not add the backend interface until a second backend has passed a trial.** An interface with one user is guesswork.

## 7. Model routing (later)

A rule table, not an AI call: task → allowed backends in your order of preference, skipping any that does not fit memory, licence or budget. Never switch to a lower-quality backend silently; today's quota pause already follows this rule (`jobs.py`).

## 8. Events, API, front end

- Keep polling. The Monitor reads job records; add server-sent events only if polling proves too slow.
- New routes follow the existing one-router-per-area pattern: `api/assets.py`, `api/library.py`, `api/jobs.py`.
- Paid routes join the remote-spend list in `core/remote.py`.

## 9. Security, recovery, testing

- A local engine listens on 127.0.0.1 only; never expose it remotely. Third-party ComfyUI nodes are untrusted code: pin versions and review each.
- Model files: record source and checksum; prefer `safetensors`.
- A job that created something billed is never retried blindly (finding P1).
- Keep the fake-AI rule; add a fake backend, restart tests and lock tests.
