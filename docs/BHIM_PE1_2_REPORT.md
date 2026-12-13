# PE1 phase 1.2: read-only cost estimates

13 December 2026. Phases 1.3 and 1.4 are not started. Nothing was committed or pushed. No live provider call.

## What was built
- `app/studio/preflight.py`: the estimator. It reads the project and the ledger and writes nothing.
- `GET /api/projects/{slug}/estimate`.
- A **Cost estimate** panel on a video's Overview tab, closed until you open it. The approved plan named only the route; I added the panel so the figures can be seen.
- No second ledger or budget engine: it reuses the ledger, the price function, the gate's worst-case calculation and your settings.

## How a figure is made
**Tokens** come from your own ledger (10th, 50th and 90th percentile, from 5 calls up, current model first), otherwise from stated assumptions. They are priced at the **current** prices, so old dollar amounts are not reused.

| Figure | Meaning |
|---|---|
| Minimum | One successful take of everything still missing |
| Likely (expected) | The typical call; pictures redrawn as often as in your finished videos (1.14×); your usual number of script calls (5) |
| Maximum | Every automatic redraw, rewording and re-recording, plus one spare take per picture and clip, at high token counts |

Covered: content plan, safety check, research, script and its check, character voices, voice lines and their checks, sound design and search, shot planning, character sheets, pictures and inspection, AI clips, thumbnails, title check and YouTube text. Work already done is not counted again. A long video includes parts not yet started.

Shown separately: what the ledger already counts, split into **charged** and **uncertain**.

**Limits:** each step is compared with the $25 job limit, including the worst-case hold of its next call, and the month with your budget. With the switch off the panel says they only warn.

## Example estimates (your real data and settings)

| Video | Still to spend: min / likely / max | Already counted |
|---|---|---|
| "Har raat 11:15", part 1 (script stage, 14 pictures) | $0.84 / $1.42 / $9.16 | $0.12 |
| Jyotish (at review; only the publish kit left) | $0.11 / $0.14 / $0.93 | $47.00 |
| "Har raat 11:15", whole long video (7 parts, mostly rough) | $11.06 / $22.31 / $187.99 | $0.12 |

| Unit | Min | Likely | Max |
|---|---|---|---|
| One picture draw | $0.047 | $0.060 | $0.092 |
| One 8-second voice line | $0.002 | $0.002 | $0.002 |
| One 8-second AI clip (AI mode) | $0.56 | $0.56 | $0.56 per take |

For the long video, the picture step of parts 2–7 "may pass the job limit" (maximum $26 against $25).

## How well it matches the past
All finished videos, estimated from scratch against their ledger records:

| Category | Actual | Likely estimate |
|---|---|---|
| Pictures | $38.28 | $25.81 |
| Script | $8.76 | $7.70 |
| Picture inspection and shot planning | $4.41 | $6.40 |
| Publish (pictures and text) | $2.43 | $1.50 |
| Voice and voice checks | $1.40 | $1.34 |
| Research and content plan | $0.40 | $0.93 |
| **Total of the above** | **$55.68** | **$43.68** |
| AI video (made before you switched to stills) | $51.80 | not in a stills estimate |
| Chats and agents | $1.22 | excluded |

The likely figure is **about 22% low** on comparable work, mostly pictures. My reading is that this is your own rejections and redraws, which are excluded, but I have not separated that from other causes. This is also not an independent test: the estimator learned from these same videos.

## Tests
- New `tests/test_preflight.py` (15 tests): an estimate writes nothing and calls nothing; figures ordered and adding up; finished work skipped; spare takes; economy; AI and stills modes; before a script; long videos; history thresholds; spending kept apart; limit verdicts; agreement with a real (faked-AI) production run.
- **Browser** (isolated copy, fake Google): panel on a video at review, a script-stage video and a long video, at 1280 and 390 px. **No provider requests**, projects, ledger and settings unchanged, no page errors. I fixed wrapped numbers, $0.00 for tiny amounts, and limit warnings that did not name the part.
- Real data (7,041 files) byte-identical before and after.
- `ruff check .` passed. Full suite: **605 passed** (521 existing, 69 budget tests, 15 new), with outside connections and writes to real data blocked and **no outside connection attempts**.

One estimate takes 0.05–0.23 seconds.

## Limitations
- **The maximum is not a ceiling.** It leaves out calls whose answer is lost (each try is counted in full) and extra redos of your own. It is still several times the likely figure, because it assumes every automatic redraw fires on every picture.
- **No estimate before a project exists.** Creating a video can start research at once, so that first spend is not shown in advance.
- Before a script exists, figures are **rough** (about 2.2 scenes a minute, 3 characters).
- Job verdicts group the test-picture and picture steps, and planning with research or script, so they lean towards warning.
- Excluded: Instagram images, shorts, title ideas, assistant and BHIM chats, agents, channel analysis, story research, reference study, voice previews, web-search fees, taxes.
- No history yet for: content plan, safety check, character voices, sound design, prompt rewording, title read-back. These use assumed token counts.
- AI-video estimates are covered by tests only; your studio is in stills mode and I did not view that panel.

## Remaining risks
- **Prices are unverified.** Token prices are the studio's built-in defaults; `VEO_PRICE_PER_SECOND` is one figure for every model and resolution. A wrong price makes both estimates and limits wrong.
- One price applies to all main text models, although your history mixes `gemini-4-argon` and the current `gemini-4-carbon`, which may differ in token use.
- Speech is priced at an assumed 25 output tokens per second.
- The estimator copies how the pipeline makes calls. If a step changes, the estimate must be updated with it; only the end-to-end test guards this.
- The earlier PE1 gaps are unchanged.

## Checkpoint and rollback
- `HEAD` is still `4c3dadf`.
- Checkpoint: `backups/pre-pe12-20261213-124428/`, restore rehearsed (294 files matched).
- To undo this phase (stop the studio first; discards later edits to tracked files):

```
git checkout -- . && git apply backups/pre-pe12-20261213-124428/uncommitted.patch && tar xzf backups/pre-pe12-20261213-124428/untracked.tgz && rm app/studio/preflight.py static/js/estimate.js tests/test_preflight.py docs/BHIM_PE1_2_REPORT.md
```

**Files:** new `app/studio/preflight.py`, `static/js/estimate.js`, `tests/test_preflight.py`, this report; changed `app/api/spend.py`, `static/js/tabs.js`, `static/index.html`, `CHANGELOG.md`.
