# PE1 phase 1.3: per-video approval, reconciliation and pre-creation estimates

13 December 2026. PE1.4 is not started. Nothing was committed or pushed. No live provider call.

Everything that blocks is behind **Stop at the budget**, which stays **off**. With it off, no paid step behaves differently.

## Implementation

### The ceiling
- The approved amount is the video's **total**: already counted plus what you still allow. A long video and its parts share one.
- It is one more check in the existing gate, in the same locked step as the reservation: counted (spent, in flight and uncertain) + the worst case of the next call must not pass it, or nothing is sent.
- Order: month, video, job, agent. All apply; a large video approval does not raise the month or job limit.
- Kept in `project.json` (`approvals.spend`), with each change in `spend_approvals` and the video's log. No new ledger or engine. Ledger lines now also name their video.

### Who can approve
Only you: the video's page, or the New video page. Each asks you to confirm. "Fill in" and "Use suggested" only fill the box. The function refuses Autopilot and automatic resume; no agent or assistant action calls it; agent-written code has no network access, localhost included.

### What counts against a video
| Work | Counted |
|---|---|
| Video steps, retries, extra takes, clips, economy batches | Yes |
| Any request on the video's own pages (assistant, titles, …) | Yes |
| A BHIM chat linked to the video | Yes |
| Background work billed to the video, including catch-up reviews | Yes |
| Planning before creation, voice previews, channel analysis, story search, unlinked chats | No: month and job limits only |

### Creating a video
- The New video page shows minimum, likely and maximum before anything exists, the planning call's cost, and a suggested amount. It replaces the old picture-only "Estimated AI cost".
- An amount you enter is stored before the first step is queued. Left empty with the switch on, the video waits before research.
- A long video makes a paid outline during creation, so with the switch on it **cannot be created without an amount**. If the month has no room, no half-made project is left.

### Suggested amount
`counted + the larger of (likely + biggest single hold) and (likely + a quarter of the way to maximum)`, rounded up to $0.50. The gate holds a call's worst case before sending it, so an amount at the likely figure would stop near the end. For a video with little left, this can be **above** the maximum estimate; the screen says so.

### Resume and AI video
Where Resume would buy clips, it shows the count, price and approved amount and starts only if you agree. The server refuses the same request without confirmation. Free resumes are unchanged.

### Reconciliation
Settings → Usage & spend lists uncertain charges. After checking Google's billing you record "not charged" or the amount, and confirm. A correcting line records the old and new amounts, the date and that you did it; earlier lines are never changed. Refused for running calls and waiting batches. It also covers video counted after a 429 or a failure. Nothing is released automatically.

## Test results
`ruff check .` passed; all page scripts pass `node --check`. Full suite: **639 passed** (605 before this phase, 34 new), with outside connections and writes to real data blocked and **no outside connection attempts**. Real data (7,048 files) unchanged.

**Correction:** that run was made in the project folder. A later clean-clone run had **637 passed, 2 failed**, from two faults in the test setup. After fixing `tests/conftest.py`, a clean clone passed all 639. See [PE1 phase 1.4](BHIM_PE1_REPORT.md#phase-14-final-verification).

`tests/test_approval.py` (34 tests): off and on; spent and uncertain money in the allowance; 2 and 8 parallel jobs; long-video parts; month and job still authoritative; retries and extra takes; clips and 429; economy batch; video steps, resume, Autopilot, chats, background tasks; change, cancel and history; routes and confirmation; creation and outline; New video estimate; suggestion; price on Resume; reconciliation and audit trail; an unreadable project record.

## Browser verification
Isolated copy, real studio and Google library over a fake Google that only logs requests, no real key or database, writes to the project folder and outside connections blocked. Real data was byte-identical afterwards. No page errors or blocked requests.

| Check | Result |
|---|---|
| Switch off: card closed and labelled information only; New video estimate shown, no requests | Pass |
| Switch on: paid step pauses with the reason, nothing sent | Pass |
| Fill in does not approve; declining the confirmation does not; accepting does, and starts nothing by itself | Pass |
| Resume after approval runs | Pass |
| Lowered below counted: next paid action pauses, nothing sent | Pass |
| Cancel approval; history of all changes | Pass |
| New video: amount stored before research; empty waits; long video refused with a message | Pass |
| Autopilot without an amount: waits and says why | Pass |
| Uncertain charge: declining writes nothing; accepting adds one correcting line | Pass |
| AI mode: Resume shows 63 clips, $35.28; declining starts nothing; without an amount nothing is sent | Pass |
| 1280 px and 390 px | Pass |

**Found and fixed during verification:** a part's page did not say its amount covers the whole long video; the card was about 170 px wide with the BHIM panel open; the New video page showed two different cost figures; a waiting batch was described as "still running".

## Limitations
- **Turning the switch on affects existing videos.** Each needs an amount before its next paid step, including the publish kit, the assistant and its BHIM chat.
- **A catch-up review task stops** at the first video without an amount.
- Episodes of one long story share one amount. A separately created "next episode" has its own.
- Past BHIM chat spend about a video is not counted against it (older lines do not name the video).
- A BHIM chat not linked to a video does not count its own calls against a video it works on; steps it starts there are counted.
- **A wrong reconciliation cannot be undone** from the screen.
- Approving does not restart a paused step: press Resume.
- After a stopped re-record or redraw, Resume does not repeat it.
- Creating a video through BHIM, an idea or a studied video gives it no amount; it waits for you. A long one is refused.
- "Let BHIM plan it" on the New video page belongs to no video.

## Remaining risks
- The ceiling holds on the studio's figures, not Google's bill. A call that costs more than its hold can pass it, and prices are unverified built-in defaults.
- Estimates, and so suggestions, ran about 22% low on past videos.
- Parallel pictures each hold their worst case, so work can pause while some allowance remains.
- The copy of costs in the database does not receive reconciliations; nothing reads it for limits.
- Nothing was tried against the live Google service.
- The review page's footer can still cover scene buttons at 1280 px (predates PE0).

## Checkpoint and rollback
- `HEAD` is still `4c3dadf`.
- Checkpoint: `backups/pre-pe13-20261213-132235/`, restore rehearsed (298 files matched).
- To stop blocking: turn the switch off.
- To undo this phase (stop the studio first; discards later edits to tracked files):

```
git checkout -- . && git apply backups/pre-pe13-20261213-132235/uncommitted.patch && tar xzf backups/pre-pe13-20261213-132235/untracked.tgz && rm app/studio/spend_approval.py static/js/approval.js tests/test_approval.py docs/BHIM_PE1_3_REPORT.md
```

After a rollback, approvals stay in `project.json` unused, and reconciled ledger lines still total correctly.

**Files:** new `app/studio/spend_approval.py`, `static/js/approval.js`, `tests/test_approval.py`, this report; changed `app/core/costs.py`, `app/studio/preflight.py`, `app/studio/series.py`, `app/studio/prefs.py`, `app/api/spend.py`, `app/api/projects.py`, `app/api/approvals.py`, `app/api/autopilot.py`, `app/api/schemas.py`, `app/main.py`, `static/js/tabs.js`, `project.js`, `new-video.js`, `pages.js`, `static/index.html`, `CHANGELOG.md`.
