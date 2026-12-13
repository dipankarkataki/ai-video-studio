# PE1 plan: cost control and hard budget enforcement

13 December 2026. **Plan only. Nothing is implemented.** Based on reading the current working tree and the cost ledger.

## 1. How it works today

### Spending record
- `app/core/costs.py` appends to `workspace/costs/YYYY-MM.jsonl`. All totals read these files. Postgres holds a copy that nothing should enforce from.
- Text, pictures and voice are recorded **after** a successful answer (`wrap_client`).
- Video is recorded **before** sending, at the full price, then settled (PE0).
- Economy (batch) pictures are recorded only when the results are collected.

### The only paid provider is Google, reached three ways

| Path | Used by |
|---|---|
| `generate_content` through `gemini.client()` | text, research, pictures, voice, inspector, sound listening, assistant, BHIM agents and tools |
| `gemini._submit` through `video_client()` | paid video |
| `batch_images.submit` | economy pictures |

YouTube, Freesound and Wikimedia are not billed. The library does not retry ordinary calls by itself; the studio's `_retry` sends up to 4 times.

### Limits that exist

| Limit | What it really does |
|---|---|
| `MONTHLY_BUDGET_USD` | A warning. It stops Autopilot's next approval and automatic resume, not a running step or your clicks |
| BHIM agent task budget | Checked before each round, so tool calls inside one round can pass it. No limit for a whole chat request |
| Remote daily cap | Checked when a remote request arrives, not while it runs |
| Per video, per job | None |

### Approvals and execution
- Step approvals live in `project.json` under `approvals`. None records an amount.
- Only paid video shows a price (`clips.cost_estimate`), and Resume starts paid clips without one.
- Video steps run in `jobs.QUEUE` (8 videos at once, several calls each). BHIM turns and background tasks run beside them, so up to `GEMINI_MAX_PARALLEL` paid calls can be in flight together.

### Ledger figures (all time, estimated)

| Kind | Calls | Median per call | Highest |
|---|---|---|---|
| Video clip | 157 | $0.56 | $0.56 |
| Picture (main models) | 1,165 | $0.06–0.08 | $0.35 |
| Text, largest model | 117 | $0.10 | $0.91 |
| Voice | 880 | $0.003 | $0.013 |

December so far: $186.42 against a $510 budget.

## 2. Gaps

| # | Gap | Effect |
|---|---|---|
| G1 | No check at the point of spending | A running batch cannot be stopped by money |
| G2 | Nothing is set aside before a call | Parallel jobs can all pass a check and overshoot together |
| G3 | Lost answers for text, pictures and voice record nothing | An uncertain charge counts as zero |
| G4 | A cancelled or failed economy batch records nothing | Same, for up to a whole batch |
| G5 | Sound-effect search runs calls on threads without the billing context (`sfx.resolve_many`) | Spend lands under "other", escapes the agent budget and ignores Stop |
| G6 | `cost_review.totals` counts follow-up ledger lines as extra calls and pictures | Small error today, large once every call has a follow-up line |
| G7 | No estimate for text, pictures or voice | Nothing to approve |
| G8 | No approved amount | Autopilot and agents have no ceiling per video |
| G9 | Broad `except Exception` blocks | A budget stop could be swallowed and work would carry on |

## 3. Design

One gate, inside the existing ledger. No new ledger, engine or queue.

### Reserve, send, settle
Before each of the three paid paths, under the ledger's existing lock:
1. Work out the most this call can cost.
2. Add it to what is already counted, including other calls still in flight.
3. If any limit would be passed, write nothing, send nothing and raise `BudgetStop`.
4. Otherwise write the reservation to the ledger, then send.
5. Settle: actual price on success; zero only when nothing was sent or Google refused it; **the reservation stays** for a timeout, dropped connection, 5xx, crash or missing usage data.

Each retry reserves again, so retries and resumed jobs are bound by the same limit.

`BudgetStop` is a `BaseException`, like `cancel.Stopped`, so best-effort blocks cannot swallow it. Jobs, tasks, BHIM turns and web requests each catch it and show a paused state with the reason.

### Limits

| Scope | Where it is set | Covers |
|---|---|---|
| Month | existing `MONTHLY_BUDGET_USD`, plus a new "stop at this budget" switch | everything |
| Video | the approved amount in `project.json` | a long video and its parts together |
| Job | new `MAX_JOB_USD` | one video step, one BHIM request or one background task |
| Agent task | existing settings | enforced by the same gate, per call |

A call must fit under all that apply. The stop message names the limit, the amount used, the amount reserved by uncertain calls and what the next call needed.

### Estimate (`app/studio/preflight.py`, read-only, no AI calls)
- Shown per scene, per video and for the complete production.
- **Expected:** one take of everything still missing.
- **Maximum:** also the automatic redraws, rewrites, re-recordings, title attempts, and your chosen number of spare takes per picture or clip (default 1).
- Prices come from Settings; token counts from your own ledger, with fixed defaults where there is no history.
- Covers research, script, checks, voice, character sheets, pictures, inspector, clips, thumbnails and YouTube text. Before a script exists it is based on the target length and labelled rough.

### Approval
- One approval per video sets a ceiling: spent so far plus the maximum you accept. It stores the estimate it was based on.
- A new approval is needed when spent plus the remaining estimate passes the ceiling (more scenes, AI video switched on, price change), or when the gate stops a job.
- Only you can create or raise it, through one route that refuses automatic work and Autopilot. No agent tool can approve or change a limit.
- Autopilot and agents spend inside an existing approval and otherwise wait.
- Work with no video (chats, channel analysis, story search) is bound by the month and job limits and needs no approval.

### What "hard" means here
The limit is enforced on the studio's own estimate. Google's bill is the truth. Video is exact at the configured price. Text is reserved at its largest possible output (up to about $1.31 on the largest model) and released to the real cost a moment later, so near the limit a job can stop with money apparently left. Any fee for web-search grounding is not recorded today and would stay outside the limit.

## 4. Phases

| Phase | Work | Done when |
|---|---|---|
| **1.0 Fix the counting** | Carry context into the sound and front-desk threads (G5); ignore follow-up lines in cost review (G6); reserve a batch when it is sent (G4) | Every paid call is attributed to its video or chat |
| **1.1 Gate** | Reserve and settle on all three paths; month and job limits; `BudgetStop` handling; switched off by default | No test can push spend past a limit |
| **1.2 Estimate** | `preflight.py` and a read-only route | Estimates shown per scene, video and production |
| **1.3 Approval** | Approval route and screen, per-video ceiling, Autopilot and agent rules, price on Resume, unlock button for uncertain charges | No paid step on a video starts without a covering approval |
| **1.4 Verification** | Browser check on an isolated copy, report | Report delivered |

I suggest one stop for your review after 1.1, because it touches every AI call.

## 5. Files likely to change

| File | Change |
|---|---|
| `app/core/costs.py` | reserve, settle, limit checks, cached totals |
| `app/core/errors.py` | `BudgetStop` |
| `app/ai/gemini.py`, `app/ai/batch_images.py` | pass through the gate |
| `app/media/sfx.py`, `app/bhim/frontdesk.py` | carry context |
| `app/pipeline/jobs.py`, `app/core/tasks.py`, `app/bhim/agents.py`, `app/bhim/orchestrator.py`, `app/main.py` | open the job limit, show the stop |
| `app/studio/preflight.py` (new) | estimates |
| `app/api/spend.py`, `app/api/approvals.py`, `app/api/projects.py`, `app/api/autopilot.py`, `app/pipeline/resume.py`, `app/core/remote.py` | approval route and checks |
| `app/studio/prefs.py`, `app/studio/advisor.py`, `app/studio/cost_review.py`, `app/studio/series.py` | settings, unlock button, counting, shared ceiling |
| `static/js/steps.js`, `bind.js`, `insight.js` | estimate, approval, stop reason |
| `tests/test_budget.py`, `tests/test_preflight.py` (new), UI tests | see section 8 |

## 6. Database and data changes
- **Database:** none. No migration.
- **Ledger:** new lines only, never rewritten. Non-video reservations use a new field, `hold_id`, not `request_id`, so PE0's duplicate-video blocking ignores them.
- **project.json:** optional `approvals.spend`. Old projects open unchanged.
- **Settings:** the stop switch, `MAX_JOB_USD`, default spare takes.
- The database copy of costs may miss a follow-up line written in the same second as another. It is not used for enforcement.

## 7. Risks and compatibility

| Risk | Handling |
|---|---|
| Your $510 budget was set as a reminder | The stop switch ships off; nothing changes until you turn it on |
| Existing half-finished videos have no approval | The next paid step asks once. Free steps (assembly, preview) never ask. Past spend counts toward the ceiling |
| Totals rise because uncertain calls are now counted | Intended. Shown separately, with an unlock after you check billing |
| A stop in the middle of a batch | Finished files are kept; Resume continues after a new approval |
| A wrong price in Settings makes the limit wrong | Show the prices used beside every estimate. `VEO_PRICE_PER_SECOND` should be checked against current Google pricing |
| Ledger read on every call | Cache totals; re-read only when the file changes |
| A damaged ledger line is skipped silently | With the switch on, refuse paid work and say why |
| Command-line tools (`check_models`) spend outside a job | Month limit applies; no approval |
| Legitimate work blocked by a high text reservation | Message shows the figures; raise the limit |

## 8. Tests and verification
No live provider requests. The real Google library runs over a fake network, as in `test_video_billing.py`, so tests count what would actually be sent. Outside connections stay blocked.

- Two and eight jobs racing for the last of a budget: exactly the affordable number is sent.
- Spare takes: the take after the allowance is refused.
- Autopilot: waits without approval, stops at the ceiling, cannot approve or raise.
- Agents: every paid tool, several calls in one round, temporary agents, a chat with many tasks.
- Retries: 429, 503 and timeouts, each attempt counted.
- Interrupted and resumed jobs, restart with a reservation open, economy batch resumed, cancelled and failed.
- Uncertain charge stays counted; unlock removes it only on your word.
- `BudgetStop` passes through the content plan, safety check, inspector and sound blocks.
- Each path in the table in section 1, plus a test that fails if new code calls the provider outside the gate.
- Old ledger lines give the same totals as today.
- Browser, on an isolated copy with outside access blocked: estimate, approve, decline, renewal, stop message, desktop and phone width.
- The existing 521 tests stay green.

## 9. Rollback
- Turn the stop switch off: limits no longer block, records continue.
- Code: a checkpoint in `backups/` before starting, restore tested in a scratch clone.
- Old code reads the new ledger lines correctly (it sums `usd` and ignores the new fields), so the ledger is never edited back.

## 10. Dependencies and acceptance

**Needs first:** PE0 closed (done); a checkpoint of the uncommitted tree; your answers below. No new packages or hardware.

**Accepted when:**
1. With the switch on, no sequence of tests records more than the applicable limit.
2. No paid request is sent without a ledger line written first.
3. An uncertain outcome never counts as zero.
4. A paid step on a video starts only under an approval that covers it.
5. Autopilot, agents, resume and retries cannot raise a limit.
6. A blocked job keeps finished work and says which limit stopped it.
7. With the switch off and no approvals used, behaviour matches today apart from the added records.

## 11. Decisions for you

| # | Question | Recommendation |
|---|---|---|
| D1 | Should the month limit block, and when? | A switch, off until you turn it on |
| D2 | Should per-video approval be required as soon as PE1 ships? | Also behind the switch, so one setting controls all blocking |
| D3 | Job limit default | $25, adjustable |
| D4 | Spare takes per picture or clip in the maximum | 1 |
| D5 | Stop for review after phase 1.1? | Yes |

**Not in PE1:** keeping and comparing takes (PE2), model routing, any change to prompts or output quality, and double billing of pictures, voice and text after a lost answer. PE1 counts both possible charges but does not stop the second request.
