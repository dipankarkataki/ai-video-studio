# BHIM: executive report on the zero-cost milestones

14 December 2026, branch `restructure`. Everything authorized at $0 is built, tested with fakes, committed and pushed, and Linux CI passes. No paid API call, and no change to your projects, workspace, logs, earlier backups, `.env` or database. One free model was downloaded, and one database backup added ([later work](#added-after-the-milestones-14-december)).

## Before you next start the app

- **Your database will be migrated.** Migrations 004, 005 and 006 run by themselves at start-up. They only add tables and columns.
- **There is a backup to go back to:** `backups/pre-migrations-004-006-20261214-143943.sql`, SHA-256 `74bc7a3f91db94072c14f54883b1bc91716e95eca0e9b26cb07b4e4254cd7f67`. Restored into a throwaway Postgres 18, all 15 tables had the same row counts as the live database; the three migrations then applied to that copy, a second run did nothing, and no row count changed except the migration list. Your live database was only read.
- **The publishing kit call now asks for more** (three thumbnail ideas, series ideas, an ending line). Same single call, slightly more output.
- **Opening Grow can add a concern** about the script reviewer if its predictions are 5 or more points off over 10 or more videos. It changes no instruction.

## Commits

| Commit | Milestone |
|---|---|
| 37b0337 | PE3.2 outfits, places and props |
| 8f5566c | PE3.3 continuity report |
| aa2937e | DQ.1 screenplay structure |
| 4fd8a08 | DQ.2 shot type, angle and place |
| 7a424df | PE5.1 takes per dialogue line |
| d9c92a3 | PE5.2 audio checks |
| fa24592 | PE5.3 voice against captions |
| d630d08 | DQ.3 music per scene |
| 73ad0ab | DQ.4 production report |
| 5aaf6ca | PE4.1 queued steps survive a restart |
| 3458340 | faster tests |
| 801e077 | PE4.2 pause, cancel, no duplicates |
| 4fa56ee | PE4.3 Monitor |
| 64e3486 | fix: lost resumed step |
| fbf4569 | fix: D4, U4 |
| ff3da9f | fix: Resume; A1 rehearsal |
| 48c91ea | M2 (T07-T12) |
| 9a63f69 | PE6 production learning |
| 82a2bc2 | M3 (T13-T18) |
| 34fd6f0 | M4 (T19-T25) |
| 26aed50 | M5 (T26-T29) |
| c5eb04b | M6 (T30-T32) |

## Faults found and fixed

| Fault | Cause | Fix (each with a regression test) |
|---|---|---|
| Resume before the first script bought research you had turned off | Resume did not read the setting | Reads it |
| The Monitor asked you to approve skipped research | It listed skipped steps as waiting | Skipped is not waiting |
| Resume after an interrupted merge wrote a script for the long video itself | The container was treated as a video | Treated as a container |
| A resumed step could be dropped | Re-queuing swept up every waiting step | Only the named steps are re-queued |
| The first take of a test picture could not be deleted | It was filed under the test name | Records are followed |
| Replaced intros, endings and logos were lost; unused takes could not be removed | D4 | Kept aside; delete to Trash |
| Two writers could collide on a YouTube data file | Shared temporary name (U4) | A name per writer |
| Looped music lost 0.025 s per cue | MP3 trim by time | Trimmed by sample count |
| The channel page overflowed by 42 px at 1280 with the BHIM panel open | Grid did not wrap | It wraps |
| The story list did not show the new score | A second list was in use | Shown there |
| A thumbnail change was missing from its history | The file keeps its name | Told apart by content |

Improvements: the full suite went from about 28 minutes to about 5 (four parallel parts, small renders); `scripts/test.py quick` takes about a minute.

## Final verification

- Full suite on the tree of the last commit, from fresh copies: **1128 passed, 0 failed, 0 errors, 0 skipped**, no outside network calls.
- `ruff`: clean. JavaScript syntax: 0 failures.
- Browser, isolated copy with a fake Google: last milestone 11 of 11 at 1280, 1440 and 390 px; each milestone's figures are in its report.
- A1 rehearsal: an 18-minute request gave a 17.23-minute 1080p video in two parts through 5 forced stops; 227 requests matched 227 ledger entries.
- Real data at the last commit: projects (5020 files), earlier backups (360), memory (1569) and 178 paid media files unchanged; Economy batches off.

"Tested" here means with fakes. Nothing new has run against the real Gemini or YouTube.

## Waiting on you (paid or external)

| Gate | What it needs |
|---|---|
| D6: voice against captions (PE5.3) | Your acceptance. The model is downloaded and measured: 2 of 388 real lines flagged ([figures](BHIM_ADVANCED_AI_DRAMA_COMPLETION_PLAN.md#pe53-verification)) |
| D5: music | Licensed tracks in `assets/music/`; it is empty |
| A2: one real production | About $13 likely at 15 minutes, $17 at 20; ceilings $85 and $113. Past estimates ran about 22% low |
| Optional | M1 T03 catch-up reviews, M2 T12 live evaluation, PE7 local or cloud picture comparison, billing reconciliation |
| Merge | `restructure` into `main`, when you want it |

## Limits and inactive parts

- The ranking and length model (T29) is off until 100 videos are linked to YouTube.
- Production learning (PE6) concludes nothing under 5 videos; prediction correction nothing under 10.
- The advisor's citations show a record exists, not that it supports the claim.
- YouTube guidance was read on 14 December 2026 and is marked due after 90 days.
- Two differences from YouTube's pages, not changed: it recommends 3840×2160 thumbnails (the studio makes 1280×720), and it does not require the "altered content" label for clearly unrealistic content (the studio says to mark it).
- Do not turn on Economy batches: resume can still bill twice, and that fix is not authorized yet.

## Added after the milestones (14 December)

- **Speech model:** downloaded to `models/` and checksum-verified. Measured on copies of 12 projects: 388 lines in about 600 s, 926 MB peak memory, 2 flagged (1 a false alarm, 1 unclear).
- **Two faults it exposed, fixed:** the check crashed on a half-printed character, and long lines lost most of their text (17 of 18 lines over 28 s were wrongly flagged).
- **Limit:** it catches a wrong line or often a missing half, but usually not a missing last third.
- **Pushed, and CI passes on Linux** for the first time on this work: commit `2396799`, [run 49272842271](https://github.com/dipankar-kataki-trueleap/ai-video-studio/actions/runs/49272842271), 1131 passed in four parts, lint clean. On the way: the single CI job was cut off at 20 minutes after 44% of the tests, so CI now runs four parallel parts; and one test had assumed `whisper-cli` was installed.

## Ready to use: what is left for you

| Step | State |
|---|---|
| Code, tests, lint, Linux CI | Done |
| Database backup before the migrations | Done |
| Speech model | Installed; your acceptance of PE5.3 |
| Start the app once (applies migrations 004 to 006) | Yours |
| Music tracks in `assets/music/` when you make a video | Yours |
| The real video (paid) | Yours |

No blocker stops the work that was authorized; what remains is the list under "Waiting on you".
