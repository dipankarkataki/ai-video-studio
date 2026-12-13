# BHIM Milestone 1 completion report: make the learning data true

13 December 2026. Branch `restructure`. **Not committed or pushed.** M2 has not been started.

## Tasks

| Task | Done | Notes |
|---|---|---|
| T01 Projects matched to channels | Yes | `list_projects` carries `channel_id`. Title matching only suggests. No automatic reviews |
| T02 Link and backfill | Yes | 11 links recognised (6 episode parts); 41 scene retention rows from 2 videos |
| T03 Catch-up reviews | Built, **not run** | 2 videos due, at most about $0.05 |
| T04 Lint | Yes locally | ruff pinned to 0.17.6 |
| T05 Freshness and failures | Yes | Details appear after the next sync |
| T06 Stored data | Yes | Owner-only files; no duplicate attention rows |

## Changes
- **Code:** `studio/storage.py`, `growth.py`, `warehouse.py`, `youtube.py`, `attention.py`, `references.py`, `tracking.py`; `api/grow.py`; `core/remote.py`; `pipeline/script.py`; `static/js/grow.js`; `requirements-dev.txt`.
- **API:** `GET /api/grow` adds `suggestions` and `reviews`. `POST /api/grow/link` accepts `reject` and returns 409 if the video already belongs to another project. New `POST /api/grow/reviews` (a paid action from a phone).
- **Database structure:** none. **New dependencies:** none.
- **Data:** `yt_videos.project_slug` and `genre` filled for 11 videos; 41 `scene_retention` rows added. No project file was changed.
- **Permissions:** the three `workspace/youtube/data*.json` files 644 → 600; `workspace/youtube` and `accounts` 755 → 700.

## Verification

| Check | Result |
|---|---|
| Backup restored into a temporary folder and database | Checksums and row counts matched |
| Project files, daily statistics, retention curves, scene timings, analytics files | Unchanged (hashes before and after) |
| AI cost ledger | 4,291 lines before and after |
| Outside connections during the data step | Blocked in code; only the local database was reachable |
| Backfill run twice | Same result |
| Unlink, on a throwaway copy of the database | Removed that video's 23 scene rows and its link only |
| Attention model saved twice, on the copy | 11 rows, then 0 |
| App reads the files after the permission change | 22 videos, 2 sign-ins, client, connected |
| Full test suite | Passed (all AI faked) |
| `ruff check app tests` | Passed locally. **GitHub CI not checked**: results are not readable without signing in, and nothing was pushed |
| Grow page | The new card was checked by running its script; **not viewed in a browser**, because starting the studio would start the scheduled sync and analysis |

## Follow-up: pacing-data threshold

The first version of this report said mystery pacing would change from 28 s to 16 s per scene on 2 videos, "in the edit". That overstated it: it is narrower than that, though see the correction under *Final verification*: scene time only advises a new video's plan, while picture time is also used by new videos' edits.

| Linked videos with valid retention | Pacing | Shown as |
|---|---|---|
| Under 5 | Studio defaults, unchanged | default, low confidence |
| 5 to 9 | Blended with the videos' data | provisional, low |
| 10 to 19 | Blended, more weight | measured, medium |
| 20 or more | Blended | measured, high |

- **Weight** is n / (n + 10), where n counts videos, not scenes.
- **Outliers:** each video counts once (the median of its scenes); a length is judged only with 3 or more videos in it and another to compare with. Otherwise the default stays.
- **Shown:** sample size and confidence appear in the Grow table, its detail view and the planning prompt. Total-length advice keeps its old rule and now shows its own sample size and confidence.
- **Existing projects and settings:** not changed. A plan already made for a video is not recalculated.
- **Pooling:** retention is pooled by genre across channels, as before.
- **Real data now:** mystery has 2 videos (41 scenes), so it stays at the defaults: 28 s scenes, and 11 s or 8 s pictures by genre (your picture setting is 10 s).
- **Files:** `studio/attention.py`, `static/js/insight.js`, `tests/test_pacing.py`, `tests/test_cost.py`. No database change, AI call or YouTube call; project data unchanged, cost ledger still 4,291 lines. Full suite and local lint pass.

## Acceptance criteria
- Each channel sees only its own projects: tested with two channels and on real data (3 and 8 links).
- Confirmed links have scene rows only where YouTube provided a retention curve (2 of 11).
- A wrong link can be removed: yes. Nothing runs a review without a click: tested, including that no other code calls it.
- A failed report is visible: tested with a faked sync.

## Known limits
- Scene retention has large swings (rewatching can make a scene's loss negative).
- A manual link is checked for length, not content.
- Starting the studio runs the usual scheduled sync and analysis, which use AI as before. The analysis now sees which project each video came from.

## Rollback
Stop the studio first.
- **Data and permissions:** `bash backups/pre-m1-20261213-010810/restore.sh`
- **Code:** `git checkout -- . && git apply backups/pre-m1-20261213-010810/pre-m1.patch && rm tests/test_video_links.py tests/test_pacing.py` (returns to the state before M1, keeping the parts fix; it discards any later edits to tracked files).

## Remaining
Confirm the reviews on Grow when wanted. Commit when ready.

## Final verification (13 December 2026)

### Correction: where pacing is used
An earlier statement said pacing figures only reach planning and the Grow table. That is wrong for picture time.

| Figure | Used by |
|---|---|
| Scene time | The planning prompt of a new video, and Grow |
| **Picture time** | The same, **and** `still_seconds` of every newly created video (`api/projects.py`), which decides how many pictures are drawn and so affects cost |
| Framing interval | The editor; fixed per genre, never learned |

Existing projects keep the `still_seconds` stored when they were created. Under 5 videos, picture time is the same default as before. The saved `attention-*.json` files were computed before the backfill and hold no learned scene data.

### M1 tasks
T01, T02, T04 and T06 verified. T03 built and not run. T05 covered by a faked sync; its screen has not been viewed in a browser.

### Tests and lint
349 tests. `ruff check app tests` passes locally. GitHub CI has not run on this code.

One full run had **1 failure**: a test hit "A step is already running for this project" (409). The test's name was not captured. Repeat runs: see the last line of this report.

| Area | Tests |
|---|---|
| Thresholds 0, 4, 5, 9, 10, 19, 20 and confidence | `test_pacing.py::test_thresholds` |
| Weight grows with more videos | `::test_more_videos_move_pacing_further` |
| Unusual video | `::test_one_unusual_video_does_not_decide` |
| Too few in a length, nothing to compare, unusable rows | two tests in `test_pacing.py` |
| Confidence in the prompt | `::test_the_prompt_says_how_sure_it_is` |

**Missing coverage:** pooling across channels; a new video taking its picture time from the model; existing projects staying unchanged after a recompute; the pacing database query (run by hand only); the `link` and `reviews` API routes (the 409, reject); story scout and self-check after the channel fix; the upload-size check for edited videos; the Grow screens.

### Defect found
`youtube._write` uses one temporary file name per target, so two writes to the same file at once fail. A stress test failed 1,021 of 1,200 writes; the code before M1 failed 751, so the weakness is older and M1 made it worse. In normal use the writes rarely overlap. **Not fixed:** awaiting approval. The fix is a unique temporary name per write, with a test.

### Data safety
- Project files, growth data, playbook, analytics files and settings are byte-identical to the pre-M1 backup (61 files).
- Database changes are only those listed above; cost ledger 4,291 lines; no AI or YouTube call.
- Backup files and database dump pass their checksums; `restore.sh` is in place.

### Git
Nothing committed or pushed (`HEAD` is `4c3dadf`).
- **M1 and follow-up, modified:** `api/grow.py`, `core/remote.py`, `pipeline/script.py`*, `studio/attention.py`, `growth.py`, `references.py`, `storage.py`, `tracking.py`, `warehouse.py`, `youtube.py`, `requirements-dev.txt`, `static/js/grow.js`, `insight.js`, `tests/test_cost.py`, `test_growth.py`, `CHANGELOG.md`*
- **M1, new:** `docs/BHIM_M1_REPORT.md`, `tests/test_pacing.py`, `tests/test_video_links.py`
- **Earlier parts fix:** `api/approvals.py`, `api/autopilot.py`, `pipeline/publish.py`, `studio/part_labels.py`, `tests/test_part_labels.py` (* also holds part of that fix)
- **Phase 1:** the audit and roadmap documents
- **Not from this work:** `docs/REPORT_LOCAL_AI_DRAMA_VIDEO.md`
- **Deleted:** none

## Future considerations (not scheduled)
- Pacing learned per channel.
- Falling back to both channels combined when one channel has too few videos.
- Its own confidence calculation for total video length (today a simple video count).
- Clearer on-screen difference between provisional, medium and high confidence.

**Repeat runs:** 5 of 5 full runs passed (349 tests). The earlier failure did not recur and remains unexplained; it looks timing-dependent.
