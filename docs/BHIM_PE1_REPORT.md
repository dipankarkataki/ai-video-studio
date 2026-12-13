# PE1: cost control and hard budget enforcement

## Status, 13 December 2026

| Phase | Work | Status | Report |
|---|---|---|---|
| 1.0 | Fix the counting | Accepted | this file |
| 1.1 | Spending gate, month and job limits | Accepted | this file |
| 1.2 | Read-only cost estimates | Accepted | [phase 1.2](BHIM_PE1_2_REPORT.md) |
| 1.3 | Per-video approval, reconciliation, New video estimate | Accepted | [phase 1.3](BHIM_PE1_3_REPORT.md) |
| 1.4 | Final verification | Accepted | [below](#phase-14-final-verification) |

**PE1 is complete and accepted (13 December 2026), with two outstanding faults.** The work is in local commits, not pushed.

> **Do not use economy picture batches until the batch resume fault is fixed and verified.** It can pay twice for the same pictures. This is a working rule: the studio does not block the option. **Autopilot uses economy by itself while Settings → "Default way to draw pictures" is Economy** (the current setting), so set it to "Now" before running Autopilot.

Outstanding, each needing its own authorization: [the economy batch fault and the 1280 px layout fault](#outstanding-faults).

Sections after "Remaining limitations" were written at phases 1.0 and 1.1 and describe the work as it was then; where they say a later phase is not started or not built, the table above is current.

> **Cost enforcement uses BHIM's internal pricing estimates. It has not been verified against live Google billing.** Token prices are built-in defaults, one video price is used for every model and resolution, web-search fees are not recorded, and no call has been made to the live service to check any of it. A limit can hold on BHIM's figures while Google's bill differs.

## Phase 1.3 completion
- Each video can be given a total you approve. With **Stop at the budget** on, a request that could pass it is not sent. Autopilot, agents and automatic resume cannot approve.
- The New video page shows estimates before anything exists, with a suggested amount that is never applied by itself.
- Resume shows the price before buying AI video.
- Uncertain charges can be recorded against your Google billing, with a correcting line beside the original.
- At delivery: 639 tests passed **in the project folder**, lint clean, browser checks passed, real data unchanged. A clean clone then failed 2 of the 639; see [phase 1.4](#phase-14-final-verification) for the fix and the final result.

## Final decisions, recorded at acceptance of phase 1.3

| Decision | State checked today |
|---|---|
| **Stop at the budget** stays off | Off (not set; the default) |
| The $510 budget stays a warning, unchanged | $510 in the settings file and the database |
| No spending is approved automatically for existing or new videos | No video has an approval |
| All original ledger lines and the reconciliation history are preserved | Corrections are added lines; nothing is rewritten or deleted |
| Approval or reconciliation does not resume a paused job | Neither starts any work; a paused step waits for **Resume** |
| Enforcement rests on BHIM's own price estimates, unverified against Google billing | Stated above |

One related behaviour: an Autopilot that is waiting for an amount does not react to the approval either. It continues only after a later step finishes or you switch it off and on.

## Phase 1.4: final verification

13 December 2026, on the four local commits (`4c3dadf` → `3f0b68e`). No live provider call. No production code was changed.

### Test history: initial failures and final result
| Run (fresh clean clone unless said) | Passed | Failed | Skipped | What it showed |
|---|---|---|---|---|
| At phase 1.3 delivery, **in the project folder** | 639 | 0 | 0 | Passed only because the folder holds a voice list and timing was kind |
| First clean-clone run | 637 | **2** | 0 | The real state of the code at that time |
| After the fix, clean clone | 639 | 0 | 0 | Accepted |
| Phase 1.4, clean clone plus the new tests | **675** | **0** | **0** | Final |

The two initial failures were faults in the tests' setup, not in the spending gate:
- `test_a_long_video_needs_the_amount_before_its_paid_outline` failed without `workspace/voices.json`: the test then saw a free voice-list request.
- `test_next_episode_continues_story_characters_and_look` was a timing race: the helper moved on while the worker was still finishing. The same error could be produced in the code from before PE0.

The fix is in `tests/conftest.py` only: tests have their own voice list, and the wait helper waits for the queue to signal that the worker has finished.

### The gaps that were closed
| Gap | Result | Tests |
|---|---|---|
| Stop while a video request is in flight | The clip is kept, no other clip is sent, Resume buys only the missing one. A lost answer stays counted and is not sent again | `test_pe14` |
| Changing the amount while a job runs | The next call obeys the new amount (lowered, cancelled, raised); the call in flight finishes and stays counted | `test_pe14` |
| Rejecting a clip with no allowance | Refused; the clip is untouched and nothing is sent | `test_pe14`, browser |
| Resuming a batch after a restart | Collected once, by Resume and by automatic resume; no second batch. **One exception found, below** | `test_pe14` |
| PE1 screens | Declining sends nothing; filling a box approves nothing | `test_ui_spend` (page scripts run in Node), browser |

15 tests in `tests/test_pe14.py` and 21 in `tests/test_ui_spend.py`. Six protections were broken on purpose in a scratch copy, and the new tests failed each time.

**Browser:** 21 of 21 checks passed on an isolated copy with a fake Google, no real key, no database and outside connections blocked, at 1280 px and 390 px. No page errors or blocked requests.

### Outstanding faults
Accepted as open when PE1 closed. Fault 1 has since been fixed (F1, see [the completion plan](BHIM_ADVANCED_AI_DRAMA_COMPLETION_PLAN.md#f1-verification)); Economy stays switched off until it is separately authorized. Fault 2 is still open.
1. **Economy batch: a resumed batch can be abandoned and partly paid for twice** (possible duplicate spend). Library reuse runs before the saved batch is looked at (`generate_images`, `app/pipeline/images.py`). If a resumed step finds newly reusable pictures and fewer than three remain, the rest are drawn at the normal price, and the batch is neither collected nor cancelled. Its hold stays counted. Reproduced with a simulated reuse: of 4 pictures in the batch, 2 were reused and 2 drawn again. It needs a finished video to appear between sending and resuming, with library reuse on (the default). The code predates PE0.
2. **1280 px layout (UI issue, tracked separately): the video page's main column is unusable at about 1280 px with the BHIM panel shown** (168 px wide; 328 px at 1440). The same with the PE1 cards removed; `static/ui.css` is unchanged since before this work.

Also: a nearly used-up month does not block a clip rejection (only a fully used one does). The redo pauses, and the paid clip is kept in `video/kept`.

### Still not verified
- Nothing has run against the live Google service, and no figure has been compared with a Google bill.
- The GitHub CI (Linux) has not run; nothing is pushed.
- The older Veo request path cannot send with this kind of key, so Stop was tested on the Omni path only.
- A process killed between Google accepting a batch and its name being saved would lose the name. Both charges would be counted. By reading the code; not tested.

## Remaining limitations
**Trust in the figures**
- Prices and several billing rules are unverified (which failures are free; whether a cancelled batch or a 429 is billed).
- Estimates ran about 22% low on past videos, so suggested amounts may too. The maximum estimate is not a ceiling.
- A call that costs more than the amount held for it can pass a limit. Agent text calls can pass an agent's own budget by one answer.
- Uncertain calls are counted at their worst case, so recorded spend can exceed Google's bill, even with the switch off.

**When the switch is turned on**
- Every existing video needs an amount before its next paid step, including its assistant and BHIM chat.
- A catch-up review task stops at the first video without an amount.
- A long video cannot be created without an amount.
- A large AI-video step passes the $25 job limit and pauses.

**Using it**
- A wrong reconciliation cannot be undone from the screen.
- After a stopped re-record or redraw, Resume does not repeat it.
- Videos created by BHIM, from an idea or from a studied video wait for an amount.
- Planning before creation, voice previews, channel analysis, story search and unlinked chats count only against the month and job limits.
- Past BHIM chat spend about a video is not counted against that video.
- Pictures, voice and text can still be sent twice after a lost answer.
- The database copy of costs does not receive reconciliations.

---

# Phases 1.0 and 1.1: fix the counting, and the spending gate

13 December 2026. Phases 1.2–1.4 are not started. Nothing was committed or pushed. No live AI or YouTube call.

## Result
- Every paid call is now written to the existing cost ledger **before** it is sent, at the most it is expected to cost, and settled afterwards.
- **Settings → Cost & budget → Stop at the budget** is off by default. Your $510 budget stays a warning until you turn it on.
- Job limit: $25 by default, used only when the switch is on.
- The spare-take decision belongs to the estimate, so it is not built yet (phase 1.2).
- No second ledger, engine, orchestrator or queue. No database change.

## The three paid paths

| Path | Protection |
|---|---|
| Ordinary calls (`gemini.client()`): text, research, pictures, voice, inspector, sound listening, assistant, agents | The client's `generate_content` and streaming calls are wrapped: hold, send, settle. The library's own retries are set to none, so one hold is one request |
| Paid video (`gemini._submit`) | PE0's "written before sending" line now also passes the limit check, in the same locked step |
| Economy batches (`batch_images.submit`) | The whole batch is held before it is created and settled when collected, also after a restart |

A test fails if new code creates its own client or calls a billed method outside these paths.

## What happens to a hold

| Outcome | Ledger |
|---|---|
| Success with usage figures | Corrected to the real price |
| Success with no usage figures | **Stays counted** |
| Refused (400, 401, 402, 403, 404, 413, 422) | Released |
| Never sent (no connection, blocked key, request could not be built) | Released |
| Timeout, dropped connection, 408, 409, 429, 5xx, anything else | **Stays counted** |
| Retry | A new hold each time, checked against the limit again |
| Crash or restart mid-call | The line is already on disk, so it **stays counted** |
| Stop pressed before sending | Nothing written |
| Batch cancelled, failed or expired | **Whole hold stays counted** |
| Batch picture with an error, no usage or missing | Its share of the hold stays counted |

**Change from PE0:** a 429 on video was recorded as free. It now stays counted, as your second safeguard requires. It is still retried at most 3 times, and each retry must fit the limit. Two tests were updated for this.

## Parallel jobs
The check and the written hold are one step, under an in-process lock and a file lock. A call in flight is already counted, so the next caller sees it. Tested with 2 and 8 threads, and with 4 separate processes: exactly the affordable number gets through.

## How a budget stop travels
`BudgetStop` is not an `Exception`, so the many "carry on if this fails" blocks cannot swallow it.

| Where | What happens |
|---|---|
| Video step, including parallel shots | Pauses; unfinished shots return to pending; finished files are kept. Autopilot's next step does not run, and it is not resumed by itself |
| Background task (analysis, story, reference) | Stopped, with the reason |
| BHIM request | The whole request stops; open tasks are cancelled; not resumed by itself |
| One agent's own budget | Only that task fails, as before |
| Front-desk reply | Answers with the reason |
| Video assistant | Saves what it had already changed, then reports the stop |
| Web request | Error message with the reason (HTTP 409) |
| Sound-search threads | Now carry the video, job and Stop signal (they did not before) |

## Other counting fixes
- Cost review no longer counts follow-up lines as extra calls or pictures.
- Economy pictures are all saved to disk before inspection, so a stop cannot lose pictures already paid for.
- Rejecting a picture or clip is refused while the month's budget is used up, so nothing is thrown away.
- The Studio Doctor no longer sets a monthly budget by itself when the switch is on.
- The database copy of costs waits for an open batch before copying past it.
- An automatically resumed step or chat keeps what its job had already spent. Pressing Resume yourself starts a new job.
- If the ledger has an unreadable line and the switch is on, paid work stops and names the line.

## Tests and lint
`ruff check .`: passed.

New file `tests/test_budget.py` (63 tests at first delivery, 69 now), with the real Google library over a fake network: settling for every outcome, hold written before sending, retries, month and job limits, parallel threads and processes, crash, resume, video, batches, every stop route in the table, agent limits, ledger readers, and the guard against calls outside the gate.

Full suite at first delivery: **584 passed** (the 521 existing tests and 63 new ones) in 8 minutes. macOS blocked every outside connection and every write to projects, workspace, train-data, backups, logs and `.env`; a second guard recorded **no outside connection attempts**. Projects, workspace, training data, earlier backups and `.env` (7,027 files) are byte-identical to before the work. The studio was not running.

## Deviation from the plan
**Agent budgets are not strict for text.** A worst-case text call on the main model is about $1.31, and a temporary agent's budget is $0.50, so a strict rule would stop such agents from working at all. For text, the agent budget is checked on the input, which is known in advance; pictures, voice and video are checked in full. One text call can therefore pass an agent's budget. The month and job limits stay strict.

## Remaining gaps and unverified behaviour
**Provider behaviour, not verified against the live service**
- That refused requests and failed connections are free. This is the assumption PE0 also made.
- Whether Google bills a cancelled or failed batch.
- Web-search grounding fees are not recorded at all, so they fall outside every limit.
- The limits use your configured prices. Google's bill is the truth.

**Where a limit can still be passed**
- If a call really costs more than its hold. The likeliest cases are search results added to the input and long uploaded reference videos.
- Agent text calls, as above.

**Effects you may notice**
- **Recorded spend can now be higher than Google's bill,** even with the switch off, because uncertain calls are counted at their worst case. A rate limit that persists on the largest text model can record about $5 for one step. Your $510 warning, and the existing Autopilot and auto-resume budget pauses, use this total. There is no button yet to release an uncertain text, picture, voice or batch hold (phase 1.3).
- With the switch on, a large AI-video step passes $25 (about 44 clips) and pauses. Pressing Resume continues with a new job.
- With the switch on, an economy batch must fit as a whole.
- With the switch on and no room left, re-assembling can pause at the sound-effect search.
- Rejecting a picture is refused only when the month is used up. If a little money remains but the redraw does not fit, the old picture is already gone. Phase 1.3's estimate can close this.
- Work an agent starts elsewhere (a video step or studio agent) counts to its own job, not to that agent's budget.
- Pictures, voice and text can still be sent twice after a lost answer. Both are now counted.

**Browser:** checked later; see "Final verification" below.

## Files changed since the checkpoint
`CHANGELOG.md`, `app/ai/batch_images.py`, `app/ai/gemini.py`, `app/api/approvals.py`, `app/bhim/agents.py`, `app/bhim/frontdesk.py`, `app/bhim/orchestrator.py`, `app/core/costs.py`, `app/core/errors.py`, `app/core/tasks.py`, `app/main.py`, `app/media/sfx.py`, `app/pipeline/images.py`, `app/pipeline/jobs.py`, `app/studio/advisor.py`, `app/studio/assistant.py`, `app/studio/cost_review.py`, `app/studio/doctor.py`, `app/studio/ideas.py`, `app/studio/prefs.py`, `app/studio/references.py`, `app/studio/warehouse.py`, `tests/test_video_billing.py`, `tests/test_budget.py` (new), `docs/BHIM_PE1_REPORT.md` (new).

## Checkpoint and rollback
- `HEAD` is still `4c3dadf`.
- Checkpoint: `backups/pre-pe1-20261213-111042/` (patch, untracked files, settings, ledger, checksums). Restoring it in a scratch clone matched all 292 files.
- To stop blocking only: turn **Stop at the budget** off.
- To undo the code (stop the studio first; this discards later edits to tracked files):

```
git checkout -- . && git apply backups/pre-pe1-20261213-111042/uncommitted.patch && tar xzf backups/pre-pe1-20261213-111042/untracked.tgz && rm tests/test_budget.py docs/BHIM_PE1_REPORT.md
```

The ledger never needs editing: the old code totals the new lines to the same amount.

---

# Final verification

13 December 2026, after approval of phases 1.0 and 1.1. PE1 is **not closed**. Phases 1.2–1.4 are not started. No live provider call; nothing committed or pushed.

## 1. The agent budget exception

**How it works.** Before an agent's **text** call, the agent's own budget is checked against the cost of the input only. The month limit, the job limit and the written reservation all use the full worst case (input plus the largest possible answer). Pictures, voice and video are checked in full everywhere.

**How far it can go.** One agent task can pass its budget by **one text call's answer at most**: after that call settles, or while it is still held, the agent is at or over its budget and the next call is refused. At your configured prices the largest answer on the main model is about $1.31, plus the input. This applies to all agents, not only temporary ones.

**What it cannot bypass** (each has a test):

| Check | Result |
|---|---|
| Job limit | Refused on the full worst case, even when the agent's own check would allow it |
| Month limit | Same |
| Reservation | Written at the full worst case before sending; a lost answer keeps all of it |
| Hard-budget switch | With it off, no limit blocks, as before PE1; the existing per-round agent check still applies |
| Second call | Refused once the budget is reached |

No agent budget was raised ($5 standing, $0.50 temporary, unchanged). This is weaker than a strict per-call rule, and stricter than before PE1, when the budget was checked only between rounds.

## 2. Reconciling uncertain charges

Nothing releases an uncertain charge automatically, and this stays so.

| Uncertain entry | Can it be released today? |
|---|---|
| Video with an unknown outcome, or charged but not delivered | **Yes**, by you: the existing unlock in the project's suggestions, after checking Google billing |
| Video refused with 429, or reported "failed" by Google | **No.** It is settled as counted, so the unlock refuses it |
| Text, picture, voice, economy batch | **No** |

To list the open holds (reads only, run from the project folder):

```
.venv/bin/python -c "from app.core import costs; [print(e['project'], e['model'], e['usd'], e['outcome']) for e in costs.entries() if e.get('outcome') in ('uncertain','reserved','batch-open')]"
```

**Proposed for phase 1.3, not built:**
1. Compare the month's ledger with Google's billing for the same period. I have not verified how finely Google breaks charges down; assume it may only allow comparing totals by model and day, not single requests.
2. A creator-only action on a chosen entry: "Google did not charge this" or "charged this amount".
3. It adds a correcting line with the date and your confirmation. The original line is never edited or deleted.
4. Autopilot, agents and resume cannot use it.

Until then, do not edit the ledger by hand. If the inflated total blocks real work, raise the limit or turn the switch off.

## 3. HTTP 429 on video

| | PE0 | PE1 |
|---|---|---|
| Recorded cost of a 429 | $0, "not charged" | The full clip price, **stays counted** |
| Retried | Up to 3 attempts, then the step pauses | Same |
| Each retry | Recorded | Recorded, and must also fit the limits |

An 8-second clip that meets a lasting 429 now records up to $1.68 (3 × $0.56). **Google's billing for a 429 has not been verified**, in either direction. The amount is counted because it cannot be ruled out. It should stay so until Google's behaviour is confirmed from documentation or your bill.

## 4. Browser check

**Isolation:** a copy of the code, six projects, settings and ledger in a temporary folder; the real studio and the real Google library over a **fake Google** that only logged requests; no real key, no database; macOS blocked every write to the project folder and every outside connection; the browser blocked all addresses but the test server. Projects, workspace, training data, backups and `.env` (7,034 files) were byte-identical afterwards. No page errors, no blocked outside requests.

| Check | Result |
|---|---|
| Switch is off by default; budget $510; job limit $25 | **Pass** |
| Switch off, $586 against $510 | **Pass**: the page warns, and a voice re-record still ran (2 requests) |
| Switch turned on from the Settings page | **Pass**: applied without a restart |
| Month limit: voice re-record, voice preview, BHIM chat | **Pass**: each refused, nothing sent, nothing recorded, reason shown |
| Job limit with Autopilot on | **Pass**: the voice step paused; after 30 s nothing had advanced; Resume was refused too; the next episode it started was also refused |
| Month limit on Resume | **Pass** |
| Automatic resume, month used up | **Pass**: nothing resumed |
| Automatic resume of a video step and a BHIM chat that had used $25 | **Pass**: both resumed, stopped at once, sent nothing |
| Control: automatic resume of a job with nothing spent | Sent requests, so resume was running |
| Messages at phone width (390 px) | **Pass** |

**Found and fixed:** the Spend page still said "a reminder only; nothing is stopped" with the switch on. It now says paid work is stopped. `app/api/spend.py`, `static/js/pages.js`, with a test.

## A race found by the final test run
One full run had 587 passes and 1 failure (`test_reopen_an_approved_video`). The cause was in PE1's job change: a starting video step left the queue in one write and was marked running in a later one, and PE1 had added a file read between them. For that moment the project looked idle. The server's own busy check still refused a second step, but a screen or script reading the saved record could be misled. A smaller gap existed before PE1. Both changes are now one write (`app/pipeline/jobs.py`). A new test failed before the fix and passes after it. The automatic-resume browser check was repeated on the fixed code with the same result.

## Tests and lint
`ruff check .` passed. Full suite on the final code: **590 passed** (521 existing, 69 new), with outside connections and writes to real data blocked, and **no outside connection attempts**. Projects, workspace, training data, backups and `.env` are byte-identical to before the browser check.

Files changed by this verification: `app/api/spend.py`, `static/js/pages.js`, `app/pipeline/jobs.py`, `tests/test_budget.py`, this report.

## Limitations still open
In addition to "Remaining gaps and unverified behaviour" above:
- After a stopped **voice re-record or redraw**, Resume continues the video's current step (here, re-assembly). It does not repeat the re-record; press that button again.
- After you raise a limit, Autopilot does not restart a paused step by itself. Press Resume.
- A very small limit shows as "$0.00" in the message (seen only with test values).
- The review page's footer can cover the scene buttons at 1280 px. This predates PE0 and is unchanged.
- Not browser-checked: the video assistant, background tasks and an agent's own budget stop (covered by tests).
