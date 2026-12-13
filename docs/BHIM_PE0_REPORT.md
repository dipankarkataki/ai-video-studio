# BHIM PE0 completion report: no duplicate video billing

13 December 2026. Branch `restructure`. **Not committed or pushed.** PE1 and M2 have not been started. No AI or YouTube call was made.

> **Status after the follow-up: the three verification failures are fixed and tested.** See [Follow-up](#follow-up-paid-work-and-final-video-protection). The sections above it describe PE0 and its first verification as they stood then.

## Files changed by PE0

| File | Change |
|---|---|
| `app/ai/gemini.py` | Both video paths rewritten around one "submit once" function; a separate send-once client for video creation |
| `app/core/costs.py` | Request lines in the existing ledger; unresolved and reconcile functions |
| `app/core/errors.py` | `VideoOutcomeUnknown` |
| `app/pipeline/clips.py` | Passes the shot id |
| `app/studio/revive.py` | A step *named* as a video step is no longer resumed automatically (see problem 1) |
| `app/studio/advisor.py` | "May have been charged" warning with two unlock buttons |
| `app/api/spend.py` | `POST /api/video-requests/{id}/resolve` |
| `tests/test_video_billing.py` | New, 33 tests |
| `CHANGELOG.md` | One line |
| `workspace/settings.json` and database setting | `VIDEO_MODE` `ai` → `stills` |

## Retry behaviour

### Before
- BHIM's `_retry` made up to 4 attempts on timeouts, dropped connections, 408, 429 and 5xx.
- On the Omni path, which your studio used, the Google library **also** made up to 5 attempts per call. One clip could be submitted **up to 20 times**. My earlier report said 4; that was too low.
- The older Veo path had only BHIM's 4.
- Only a success was written to the ledger.
- A shot with a lost answer could be sent again by Retry, by automatic resume or by a reworded-prompt retry.

### After

| What happens | Treated as | Sent again automatically? | Stays in spend? |
|---|---|---|---|
| Video returned | success | no | yes |
| Could not connect (request never left) | confirmed failure | yes, up to 3 attempts | no |
| 400, 401, 402, 403, 404, 413, 422 | confirmed failure | no (a safety refusal at creation is reworded once, as before) | no |
| 429 | confirmed failure | yes, up to 3 attempts, then the step pauses | no |
| Timeout, dropped or interrupted connection | **unknown** | **no** | yes |
| 500, 502, 503, 504, 408, 409, anything unrecognised | **unknown** | **no** | yes |
| Omni answers with no video and is not "failed" | **unknown** | **no** | yes |
| Omni answers "failed" | confirmed failure, may be charged | no | yes |
| Veo operation fails or is filtered | confirmed failure | no (**changed**: no automatic rewording after acceptance) | no |
| Veo status check is lost after acceptance | **unknown**, operation id kept | **no** | yes |
| Video made but could not be saved | success, not delivered | **no** | yes |
| Process dies mid-request | stays "submitted" | **no** | yes |

**How the line is drawn.** A failure is *confirmed* only if the request never left this computer or Google refused it. Everything else is *unknown*.

**What Google documents** ([billing](https://ai.google.dev/gemini-api/docs/billing?hl=en), [errors](https://ai.google.dev/gemini-api/docs/api-errors), [pricing](https://ai.google.dev/gemini-api/docs/pricing?hl=en), checked through search summaries):
- 400 and 500 failures are not billed for tokens. That does not settle per-second video, so 500 stays unknown.
- Veo bills only a video that was generated.
- 429 is a rate or spend limit. **No billing statement for 429 was found.** Treating it as "not accepted" is my judgement. If you prefer no automatic retry at all, set `VIDEO_429_ATTEMPTS` to 1.
- Nothing found on 503 billing, or on Omni billing for failures.

## Ledger
Same file, `workspace/costs/YYYY-MM.jsonl`. A line is written **before** each request at the estimated price. Later lines with the same `request_id` record the result; "not charged" is a negative amount, so totals stay right and no line is rewritten.

New fields: `request_id`, `operation_id`, `provider`, `request_type`, `attempt`, `est_usd`, `shot`, `fingerprint`, `outcome`, `may_have_charged`, `delivered`, `adjustment`, `detail`. Model, project, step and time were already there. Follow-up lines are not counted as extra calls. Old lines are untouched.

## When the outcome is unknown
- The shot is marked failed with "MAY HAVE BEEN CHARGED". The picture and all finished work stay.
- Any further request for that shot, or from the same start picture in that project, is refused before anything is sent.
- The project's suggestions show two buttons: *It was charged* or *It was not charged*. Each only unlocks. Making the clip again is a separate click.

## VIDEO_MODE

| Check | Result |
|---|---|
| Saved value | `stills` in both the settings file and the database; no other setting changed (`.env` already said `stills`) |
| A new process | `STILLS_MODE = True` |
| Studio running during the change | No. It applies at the next start |
| New projects | Use still pictures; the mode is studio-wide |
| Autopilot | Stops at video stages in both modes (tested); in stills mode the video function itself refuses |
| Paid video in future | Needs the setting changed, a restart and your click |
| History | No video asset or ledger line deleted; ledger identical at 4,291 lines |

**Look at this before re-making an old video.** Three projects have paid clips: two finished (54 and 40 clips) and `video`, at review (63). The files and current final videos are unchanged today, but **re-assembling in stills mode overwrites the current final video with a pictures-only one** (see problem 3). Changing that was outside PE0.

## Tests
- `tests/test_video_billing.py`: 33 pass. They run the real Google library over a fake network, so they count requests that would actually leave.
- Covered: success, refusals, dropped connection, timeout, 503 and other server errors, 429 once and persisting, never-sent, no duplicate after unknown, interrupted process, ledger fields, unlock both ways, stills mode, Veo lost status and failure, project warning, automatic resume, Autopilot.
- Full suite passes; `ruff check app tests` passes. Both also passed before the change.

## Remaining risks
- **Not tried against the live service.** Response shapes come from the installed library (3.6.1). A library upgrade could change its retry behaviour; the tests count requests and should catch it.
- **Pictures, voice and text still use the old retry** and could be billed twice after a lost answer. Each costs far less. Outside PE0.
- Unlocking relies on your reading of Google's billing; BHIM cannot check it.
- A request made from a BHIM chat has no button. Its error shows the request id for the API route.
- If the studio dies after a clip is saved but before the project records it, your next click makes it again.
- The optional database copy of costs may drop a follow-up line written within the same second. The ledger file, which all totals read, is complete.
- The new buttons were not viewed in a browser.

## Git and checkpoint
- `HEAD` is still `4c3dadf`. Nothing committed, staged or pushed.
- M1, the parts fix and the earlier documents are still uncommitted in the same tree, with PE0 on top.
- Checkpoint taken before PE0 and tested to restore exactly: `backups/pre-pe0-20261213-022905/` (patch, untracked files, settings, ledger, checksums).

**Undo PE0's code** (stop the studio first; discards later edits to tracked files):

```
git checkout -- . && git apply backups/pre-pe0-20261213-022905/uncommitted.patch && tar xzf backups/pre-pe0-20261213-022905/untracked.tgz && rm tests/test_video_billing.py docs/BHIM_PE0_REPORT.md
```

The `VIDEO_MODE` change is separate: change it on the Settings page.

## Final verification

13 December 2026, read-only. Retry counts were measured with the real Google library (3.6.1) over a fake network, and all outside connections were blocked and logged.

### Results

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Both retry layers off for video creation | **Pass** | Library settings read back: interactions retries 0, attempts 1. BHIM's `_retry` is not used to create video |
| 2 | 429 cannot exceed 3 attempts | **Pass, per clip request** | Persistent 429: exactly 3 requests, then pause. The agent loop does not repeat it |
| 3 | Unknown outcomes counted and never resubmitted | **Pass on Omni** | 500, 503, read timeout, dropped connection: 1 request each, ledger `unknown`, $0.28 counted. 502, 504, 408, 409 covered by tests |
| 4 | Interrupted steps and filtered Veo results cannot resubmit | **Fail** | Problem 1. No code path resends a filtered Veo result (tests use a stand-in library; see problem 2) |
| 5 | Paid clips preserved and accessible | **Pass, with a limit** | 157 clips (54, 40, 63): none missing, all decode; all three final videos exist |
| 6 | Stills mode does not delete or overwrite video | **Fail** | The setting change itself changed no project file. Later actions can: problem 3 |
| 7 | Tests and lint | **Pass** | 33 new tests; full suite 382 passed; `ruff check app tests` clean |
| 8 | No AI or YouTube request | **Pass** | No outside connection attempted; ledger unchanged |
| 9 | No commit, push or unrelated change | **Pass, one item undone** | `HEAD` `4c3dadf`, nothing staged. My test probe created `workspace/tracking/spool.jsonl` (26 fake rows); I moved it out before it could load into the database. Code, data, projects, ledger, backups and database rows then matched the start exactly |
| 10 | Backup and rollback | **Pass** | Checksums OK. Rollback commands run on a scratch copy gave the checkpoint exactly. Tests there reported no failure, but their exit status was not captured |

### Problems found

**1. An interrupted non-video step can still start paid video (AI mode only).** Automatic resume checks the step's *name*, then `pipeline.resume` decides what to run from the project's *stage*. Reproduced:

| Mode | Stage | Interrupted step | Started by itself |
|---|---|---|---|
| AI video | clips | voice | **all missing clips (paid)** |
| AI video | test_video | images | **test video (paid)** |
| either | review | voice or assemble | re-assembly |
| stills | clips or test_video | voice or images | re-assembly |

Not reachable for paid video today, because stills mode refuses before sending. The ledger still blocks a shot whose outcome is unknown. Related, read in code but not reproduced: in AI mode, an automatically resumed BHIM chat may ask for a clip again after an earlier success. The "Interrupted video steps no longer resume" line in `CHANGELOG.md` overstates the fix.

**2. The older Veo path cannot send anything, and PE0 labels that as a possible charge.** Library 3.6.1 refuses `generate_videos` for Developer API keys before sending (0 requests). The call was the same before PE0. PE0 treats this local error as "unknown": it counts the price, warns "may have been charged" and holds the shot. Your model is `gemini-omni-1.2-flash`, so this does not affect you now. The two Veo tests replace the library, which is why they missed it.

**3. Stills mode can replace or remove existing video.**
- Re-assembling writes over `publish/<name>.mp4`, the current final video made from clips. It can happen by itself after an interruption (problem 1). The clips are kept.
- Rejecting a picture deletes that shot's clip. Removing or replanning a scene does too.
- The shot grid hides clips in stills mode. They remain in the Files list and downloads.

Until this is settled, do not re-assemble or reject pictures in `video` or the two finished projects without copying their `publish` and `video` folders.

### Other remaining risks
- **Pictures, voice and text** may still be sent and billed twice after an ambiguous answer.
- **429 as "not charged" is an assumption.** It is not in Google's documentation that I found, and was not tested against the live service.
- **The new buttons have not been checked in a browser.**
- Three attempts is per clip request. A batch of 60 clips under a lasting 429 could send 180 requests, and each Resume allows 3 more per clip. A safety refusal followed by the reworded prompt is a separate request.

### Exact files changed by PE0
Compared with the pre-PE0 checkpoint: `CHANGELOG.md`, `app/ai/gemini.py`, `app/api/spend.py`, `app/core/costs.py`, `app/core/errors.py`, `app/pipeline/clips.py`, `app/studio/advisor.py`, `app/studio/revive.py`, `tests/test_video_billing.py` (new), `docs/BHIM_PE0_REPORT.md` (new). Outside git: `VIDEO_MODE` in `workspace/settings.json` and the database. This verification changed only this report.

### Proposed fixes, not started
1. Automatic resume never starts paid video or replaces a finished file.
2. An error raised before anything is sent counts as not charged; say plainly that Veo is unavailable with this key.
3. Keep the old final video when re-assembling, and keep clips when a picture is rejected in stills mode.

## Follow-up: paid work and final video protection

13 December 2026. Approved after the verification above. No live AI or YouTube call; nothing committed or pushed; PE1 and M2 not started.

### Behaviour now

**Automatic resume** (after sleep, a restart or a dropped connection), in both video modes:
- Marks all the work it starts, including chats and agent threads. The video function refuses marked work before anything is sent or recorded.
- Where the next step would buy video, it starts nothing and shows "Paid AI video waits for you - press Resume".
- "continue" in a chat, and BHIM's resume, do free work only. Only the **Resume button** can start a paid step.
- Free steps still resume.

**Not charged, or may have been charged**

| Recorded as | When |
|---|---|
| **not charged** | Google refused the request (4xx, or 429 by assumption); the connection was never made; or the request could not be built, meaning nothing reached the network *and* the error is of the kind raised while building one |
| **may have been charged** | Timeout, dropped or interrupted connection, server error, unreadable answer, any other exception, or a process that died mid-request |

An exception alone never counts as not charged. Omni retry protections are unchanged.

**Older Veo path:** still unable to send with this kind of key. It now says so, records no charge and does not hold the shot.

**Paid clips** (both modes)
- Rejecting a picture or clip, replacing a picture, removing or replanning a scene: the clip moves to `video/kept/`.
- Making a clip again copies the earlier one there first.
- Re-making a video uses every current clip, even in stills mode. The mode decides what is bought, not what is used.
- The shot grid shows current clips in stills mode; kept ones are in the Files list.

**Finished videos** (any existing final video, approved or waiting for review)
- Replacing one needs your confirmation. Without it nothing is built and the project shows why.
- With it, the old video and subtitles are copied to `publish/previous/`.
- The new video is built aside and swapped in at the end, so an interruption leaves the old one whole.

### Backup
`backups/pre-pe0b-20261213-031148/` holds `publish`, `video` and `project.json` of the three projects, plus the code, settings and ledger before this follow-up.

| Project | publish | video | Checksums |
|---|---|---|---|
| `video` | 2 files | 63 | match |
| Jyotish part 1 (`…-ch-2`) | 9 | 54 | match |
| Jyotish part 2 (`…-ch-3`) | 10 | 40 | match |

### Intact after the change
All 157 clips are present and decode; all three final videos exist. Every file in the six folders and the three `project.json` files is byte-identical to the backup. Each of the three projects now requires confirmation before its video is replaced. Database rows, ledger and workspace are unchanged.

### Tests
`tests/test_protection.py`, 128 tests:
- Automatic resume at every stage and interrupted step, in both modes (108 combinations), and the pause at the paid step.
- The mark following jobs and resumed chats; the video function refusing marked work.
- Veo: refused before sending (real library), and ambiguous failures.
- Finished video kept without confirmation; copy kept with it; interrupted assembly; automatic resume; picture and clip rejection; rewrite and scene removal; reopening.

The protection tests use made-up projects with fake clips. The three real projects were checked by checksum, not re-assembled.

Three existing tests that re-make a finished video now confirm it. **Full suite: 510 passed**, with outside connections blocked and none attempted. `ruff check app tests` passes; the three changed scripts parse.

### Files changed by the follow-up
- `app/ai/gemini.py`, `app/core/costs.py`
- `app/pipeline/assemble.py`, `clips.py`, `images.py`, `jobs.py`, `resume.py`
- `app/studio/revive.py`, `advisor.py`, `series.py`
- `app/api/approvals.py`, `deps.py`, `editing.py`, `projects.py`
- `static/js/bind.js`, `steps.js`, `tabs.js`
- `tests/test_protection.py` (new), `test_dialogue.py`, `test_flow.py`, `test_scenes.py`
- `CHANGELOG.md`, this report

### Remaining risks and limits
- **Pictures, voice and text** can still be billed twice after an ambiguous answer.
- **429 as not charged is unconfirmed** by Google's documentation or a live test.
- The confirmation and buttons had not been checked in a browser. **Done below.**
- The Resume button starts paid clips in AI mode without showing a price first.
- After you reject or redraw a picture, a re-make uses the new picture; there is no button to put a kept clip back.
- Re-merging a long video did not ask first. **Fixed in the browser verification below.**
- Shorts, thumbnails and YouTube text are still overwritten when you make them again.
- Deleting a project still removes its clips with it (through the Trash).
- Each replaced video keeps a copy of a few hundred MB.
- In stills mode, a paused Autopilot may word its reason as if clips were still to be bought.

### Rollback of the follow-up
Stop the studio first. This discards later edits to tracked files and returns to PE0 as first delivered, **including its three problems**.

```
git checkout -- . && git apply backups/pre-pe0b-20261213-031148/uncommitted.patch && tar xzf backups/pre-pe0b-20261213-031148/untracked.tgz && rm tests/test_protection.py
```

Project media need no rollback. If one is ever damaged, copy it from `backups/pre-pe0b-20261213-031148/media/<project>/`. Ledger lines stay; older code totals them correctly.

## Browser verification

13 December 2026. Nothing committed or pushed; PE1 and M2 not started.

### How it was run
- A copy of the code plus clones of `video` and the long video (main and two parts), with no `.env`, API key, YouTube sign-in or database. The studio was not running.
- The test server ran in a macOS sandbox that **denies every write to the real studio folder** and every connection beyond this computer (both checked before use). Scheduled sync, analysis, automatic resume and the Doctor were off; any request for the AI client was refused and logged.
- Headless Chrome with a throwaway profile, outside addresses blocked.

### Results on the final code

| Check | Result |
|---|---|
| `video` opens; 63 of 63 clips show in stills mode | Pass |
| Re-assemble, then Cancel: no request sent; final video, subtitles and `project.json` unchanged | Pass |
| Re-assemble, then confirm: old video and subtitles copied to `publish/previous` | Pass. All 63 clips reused. The rebuild was byte-identical, so it was repeated with a marked stand-in as the old video: preserved and replaced |
| Reject a picture: clip moved to `video/kept` with the same bytes, listed, downloadable; final untouched | Pass. 62 clips still shown and one played; the redraw failed because AI was off |
| Long video, merge again, then Cancel: nothing sent or changed | Pass |
| Long video, merge again, then confirm: old complete video kept | Pass |
| Outside requests or charges | None. The logged AI requests (one redraw, two upload-kit) were refused inside the copy |

For the long video, the copy was switched to "one video" (the real one is set to separate episodes and has never been merged), and a leftover error from the AI-off upload-kit step was cleared before the second merge.

### Failures found and fixed

| # | Failure | Fix |
|---|---|---|
| 1 | Cancel on Re-assemble still saved the voice settings and marked the video out of date | The page asks first and saves only after yes |
| 2 | The reject-picture question said the clip would be deleted | It now says the clip is kept in `video/kept` |
| 3 | Merging over a complete video never mentioned replacing it, and the server, Autopilot and BHIM could replace it | The server refuses without confirmation; both merge buttons say what will happen; the new file is swapped in only when complete |

### Tests
- `tests/test_ui_confirm.py` (new, 8 tests): runs the page's own JavaScript in Node.
- Three long-video tests added to `tests/test_protection.py`: confirmation and kept copy, interrupted merge, Autopilot.
- One older test in `tests/test_series.py` now confirms its second merge.
- **Full suite: 521 passed**, outside connections blocked and none attempted. Lint passes; page scripts parse.

Real project files, settings, ledger, workspace and database rows are unchanged from before this verification.

### Files changed in this step
`app/api/projects.py`, `app/studio/series.py`, `advisor.py`, `overview.py`, `static/js/bind.js`, `steps.js`, `parts.js`, `tests/test_ui_confirm.py` (new), `test_protection.py`, `test_series.py`, this report.

### Still open
- **Layout, older than PE0, not fixed:** at 1280×900 with the BHIM panel open, the footer on the review screen is about 490 px tall and covers shot buttons. Closing the panel in a wider window works around it.
- Tested in Chrome on the desktop only. Phone width was not tested, and nor was merging from a BHIM chat in the browser (the server refuses it without confirmation).
- Pictures, voice and text can still be billed twice after an ambiguous answer; 429 as "not charged" is unconfirmed; no live Google call has exercised any of this.

### Rollback
The follow-up's command above also undoes this step. It was rehearsed before this step, not after it; it restores tracked files and the saved untracked files, so also delete `tests/test_ui_confirm.py`.

