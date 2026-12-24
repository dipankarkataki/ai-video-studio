# BHIM Advanced AI Drama: completion plan

13 December 2026, at commit `124fea6`. **The authoritative completion plan. It authorizes nothing by itself.** Each milestone needs its own authorization under [the engineering protocol](BHIM_AEP.md).

**Status:** decisions D1 to D6 approved. **F1 is accepted and closed**, verified with fakes only ([report](#f1-verification)). **F2 is accepted and closed** (commit `1bcf72e`, [report](#f2-verification)). **PE2.1 is accepted and closed** (commit `a7ec890`, [report](#pe21-verification)). **PE2.2 is accepted and closed** (commit `e5c77df`, verified with fakes only, [report](#pe22-verification)). **PE2.3 is accepted and closed** (commit `ecea5a2`), verified with fakes only ([report](#pe23-verification)). **PE2.4 is accepted and closed**, verified with fakes only ([report](#pe24-verification)). **PE3.1 is accepted and closed**, verified with fakes only ([report](#pe31-verification)). **PE3.2 is complete**, verified with fakes only ([report](#pe32-verification)), self-accepted under the owner's directive of 14 December. **PE3.3 is complete**, verified with fakes only ([report](#pe33-verification)), self-accepted. **DQ.1 is complete**, verified with fakes only ([report](#dq1-verification)), self-accepted. **DQ.2 is complete**, verified with fakes only ([report](#dq2-verification)), self-accepted. **PE5.1 is complete**, verified with fakes only ([report](#pe51-verification)), self-accepted. **PE5.2 is complete**, verified with fakes only ([report](#pe52-verification)), self-accepted. **PE5.3 is built and measured on real recordings** with the approved model ([report](#pe53-verification)); it waits for your acceptance. **DQ.3 is complete**, verified with test tones ([report](#dq3-verification)), self-accepted. **DQ.4 is complete**, verified with fakes only ([report](#dq4-verification)), self-accepted. **PE4.1 is complete**, verified with fakes only ([report](#pe41-verification)), self-accepted. **PE4.2 is complete**, verified with fakes only ([report](#pe42-verification)), self-accepted. **PE4.3 is complete**, verified with fakes only ([report](#pe43-verification)), self-accepted. **The open items (D4 remainder, U4, the YouTube temp file) are closed** ([report](#open-fixes-verification)). **A1, the rehearsal, passed with a fake provider** ([report](#a1-verification)). **A2, the paid production, waits for your approval.** **PE6 is complete**, verified with fakes only ([report](#pe6-verification)), self-accepted. Economy stays switched off until separately authorized.

This is the one place for what remains. It replaces the PE2–PE8 outline in [the production engine roadmap](BHIM_PRODUCTION_ENGINE_ROADMAP.md), which stays as the record of PE0 and PE1. It does not change [the master implementation roadmap](BHIM_IMPLEMENTATION_ROADMAP.md), which is on hold.

Evidence used: source code read today, three simulated-provider probes, the milestone reports, and read-only counts of local projects. Nothing was run against a paid service.

## 1. Goal

Give BHIM a story idea and receive a finished **15–20 minute Hindi drama**: consistent characters, planned cinematic shots, convincing voice performances, music, sound effects, captions and final editing, within an amount you approved, with you acting as creative director. The measurable test is in [section 10](#10-final-acceptance).

## 2. Where BHIM is today

**Produced so far:** dramas and explainers up to 9.2 minutes. No 15–20 minute video has been made. The long-video path (parts of 5 to 7.5 minutes, then joined) exists.

| # | Capability | Exists | Missing |
|---|---|---|---|
| 1 | Story and screenplay | Research, Hindi script, own-script adaptation, review, predicted impact, parts and episodes | A drama structure check across the whole 15–20 minutes (acts, arcs, payoffs) |
| 2 | Character identity | Turnaround and expression sheets, up to 4 references per picture, inspector | A library across projects, outfits, a consistency measure |
| 3 | World and props | Per-scene ledger (place, time, props, wardrobe), style reference | Saved locations and props across scenes and videos |
| 4 | Shot planning | Shots timed from speech, camera moves, per-shot redraw | Shot type, camera angle and location reference as stored fields |
| 5 | Image and video | Stills with camera moves; test-then-batch; AI clips exist but are switched off | See decision D1 |
| 6 | Takes and regeneration | Selective redraw; rejected clips kept | **A rejected picture is deleted**; a re-record overwrites; no comparison or lock |
| 7 | Voice | Casting per character, delivery tags, line cache, per-scene re-record | Takes per line, pronunciation controls in one place, a speech check |
| 8 | Music and effects | Licensed effect library, ambience, ducking, loudness | **`assets/music` is empty**, so videos have no music; no music cues per scene |
| 9 | Captions and assembly | Captions from approved text, FFmpeg assembly, intro and ending, preview | Captions are not checked against the audio |
| 10 | Quality and approval | Step approvals, `quality_check`, picture inspector | Continuity across scenes, one production-level report |
| 11 | Cost safety | [PE0](BHIM_PE0_REPORT.md), [PE1](BHIM_PE1_REPORT.md) | The faults in section 4; figures unverified against Google billing |
| 12 | Memory and improvement | Playbook, lessons from redos, guidelines, calibration | Production facts tied to outcomes, with measured effect |

The fuller audit is in [the gap analysis](BHIM_PRODUCTION_WORKFLOW_GAP_ANALYSIS.md) and [architecture proposal](BHIM_UNIFIED_ARCHITECTURE_PROPOSAL.md). Both predate PE0, so their findings P1 to P4 on billing and video mode are out of date.

## 3. Completed

| Milestone | State | Report |
|---|---|---|
| M1, learning data and part labels | Committed (`dfcdb83`) | [M1](BHIM_M1_REPORT.md) |
| PE0, no duplicate video billing | Closed | [PE0](BHIM_PE0_REPORT.md) |
| PE1, spending gate, estimates, approvals | Accepted, with two faults outstanding | [PE1](BHIM_PE1_REPORT.md), [1.2](BHIM_PE1_2_REPORT.md), [1.3](BHIM_PE1_3_REPORT.md) |
| NC, narrator circle (authorized 23 Dec 2026) | Built, paid test done ($1.26), accepted by the owner 24 Dec 2026 | [NC](NARRATOR_CIRCLE_2026-12-23.md) |
| EN, videos in English (authorized 24 Dec 2026) | Built and tested free; paid acceptance test waiting for the owner | [EN](ENGLISH_LANGUAGE_PLAN_2026-12-24.md) |
| MS, music rises in intense pauses (authorized 24 Dec 2026) | Built and tested free (no paid call); waiting for the owner's acceptance | [MS](MUSIC_SWELL_2026-12-24.md) |

Last full run: 675 passed, 0 failed, 0 skipped. Commits are local; the GitHub CI has never run on them.

**Stage 0 (safety preparation) is met:** default picture mode is Now; no batch is saved, running or held in the ledger; "Stop at the budget" is off; commits and checkpoints are intact. The counts above are from before F1.

## 4. Defects known today

| ID | Defect | State |
|---|---|---|
| B1 | Resume with library reuse leaving under 3 pictures abandoned the saved batch and redrew | Fixed (F1) |
| B2 | Resume with one pending picture outside the saved batch sent a second batch that included the first one's pictures | Fixed (F1) |
| B3 | "Draw now" while no job ran, then Resume: all pictures redrawn at full price, batch neither collected nor cancelled | Fixed (F1) |
| B4 | A lost answer, or a kill before the batch's number was saved, sent the pictures again | Fixed (F1) |
| B5 | Found during F1: Stop cancelled the batch without asking | Fixed (F1) |
| B6 | Found during F1: a cancellation Google did not confirm was ignored and the pictures redrawn | Fixed (F1) |
| B7 | Found during F1: deleting a video abandoned its batch | Fixed (F1) |
| B8 | Found during F1: a failed batch was redrawn at full price without asking; Autopilot could redraw behind a pause | Fixed (F1) |
| B9 | Found at F1 review: results of a failed, expired or cancelled batch were never read, and every picture was drawn again | Fixed (F1) |
| B10 | Found at F1 review: collected pictures were drawn again if their check was interrupted (records from the old code) | Fixed (F1) |
| U1 | Video page unusable at about 1280 px with the BHIM panel shown | Fixed (F2) |
| U2 | The Storage card said working files are removed on final approval. They are kept | Fixed (F2) |
| U3 | Rejecting a picture deleted it, and redoing a picture or voice line replaced the old one (against D4) | Fixed (PE2.2). Removing takes by hand and showing their disk use separately are still open |
| U4 | Replacing the studio-wide default intro, ending or logo still overwrites the old file | Open; a separate issue, outside takes |

"Fixed" means tested with fake providers only.

**Outstanding limitations and unverified areas (after PE2.3):**
- **Unverified against live providers & CI:** all verification from PE0 through PE2.3 used fake providers locally on macOS; live Google billing (including cancelled batches, 429s, and estimate shortfalls) and Linux GitHub Actions CI remain unverified.
- **Take deletion & disk growth (D4):** individual takes cannot yet be deleted through the Library, and `takes/` disk usage is not reported separately from working files.
- **Concurrency & crash recovery (PE2.4):** accepted; its limits are in [the PE2.4 report](#pe24-verification).
- **PE2.3 scope limits:** voice locks cover the scene recording and `-sfx.wav` track (not background-sound settings, subtitles, or assembly); voice takes are per scene rather than per dialogue line (`PE5.1`); pre-PE2.3 voice recordings restored from `takes/` lose saved line timings; replanned shots reusing shot numbers share a slot's take list; locks stop studio actions only, not external tools or whole-project deletion; previously lost assets cannot be recovered.
- **Separate open issues:** `U4` (studio-wide default intro/ending/logo overwrite) and `youtube._write` concurrent temp-file collision ([M1 report](BHIM_M1_REPORT.md)).

## 5. Decisions

All approved on 13 December 2026.

| ID | Decision |
|---|---|
| D1 | "Complete" means stills with camera moves. AI video clips are outside the acceptance test |
| D2 | Each milestone builds only the part of T07, T09, T10, T19 or T22 it needs, as files in the project folder. No second execution log, no database migration |
| D3 | The DQ milestones are added |
| D4 | Unused takes are kept until the project is deleted; disk use is shown; nothing is deleted automatically; you remove takes by hand |
| D5 | Music comes from your licensed files in `assets/music`, selectable per scene, with source and licence recorded. No generated music. Nothing is bought or downloaded without separate authorization |
| D6 | A local speech model may be evaluated. **Download needs your approval of the exact model** |

### D6: speech model (approved, downloaded and checksum-verified on 14 December)

| Item | Finding |
|---|---|
| Model | Whisper `large-v3-turbo`, 5-bit: `ggml-large-v3-turbo-q5_0.bin` |
| Source | [ggerganov/whisper.cpp on Hugging Face](https://huggingface.co/ggerganov/whisper.cpp), a conversion of [openai/whisper-large-v3-turbo](https://huggingface.co/openai/whisper-large-v3-turbo) |
| Listed checksum | `e050f7970618a659205450ad97eb95a18d69c9ee` (the page does not name the hash type; its length matches SHA-1) |
| Download and disk | 547 MiB (574 MB). `whisper-cli` is already installed. 78 GB free |
| Memory | **Not published** for this model. The [whisper.cpp](https://github.com/ggml-org/whisper.cpp) table gives about 852 MB (small), 2.1 GB (medium), 3.9 GB (large). To be measured |
| Licence | MIT for the model and for whisper.cpp; MIT permits commercial use. OpenAI's card advises against transcribing people without consent and against high-risk decisions |
| Apple Silicon | Supported: whisper.cpp runs on the GPU through Metal. Core ML is optional and not proposed |
| Speed | **No figure found for an M4 Pro.** To be measured |
| Hindi accuracy | **No Hindi figure published.** The card warns of uneven accuracy across languages, invented text and repetition |

Recommendation: approve this one download, and measure memory, speed and Hindi accuracy on your own recordings before building PE5.3. The smallest size keeps the trial cheap; if Hindi accuracy is poor, the 8-bit (834 MiB) or full (1.5 GiB) file would be a new request.

## 6. Milestones

Size is relative (S, M, L). Every milestone also meets section 7. "Paid" means a step needs a real provider call, which needs your approval each time.

### F: fix first

**F1. Economy batch double spend** (M, no paid calls)
- One owner for a saved batch: it is settled (collect, keep waiting, or cancel on your word) **before** reuse, drawing or a new batch.
- Record every picture's batch, fingerprint and state. A picture covered by an open batch is never drawn or sent again.
- Only pictures outside every open batch may be drawn or batched.
- "Draw now" says the batch may still be billed, and asks before redrawing.
- Before sending, write what is about to be sent, so a restart can see an unnamed batch and stop for you (B4).
- A result for a picture that changed meanwhile is saved, not discarded.
- Block the economy option, Autopilot's use of it and the Doctor's suggestion until verification passes.
- **Accept:** B1 to B4 each have a test that fails today and passes after; across resume, restart, stop, draw-now, added and removed shots, and two videos at once, no picture is sent twice; every hold ends settled or is shown to you.
- **Limit:** verified with fakes only. Google's billing of cancelled and failed batches stays unverified.

**F2. 1280 px layout and stale storage text** (S). Fix U1 and U2. **Accept:** main column usable at 1280, 1440 and 390 px with the panel open and closed; browser checks that measure column width, not only scrolling.

#### F1 verification

**What changed.** One owner per video for a saved batch (`app/pipeline/economy.py`): it is written with its picture fingerprints before anything is sent, settled before any drawing, and never cancelled without your yes. Result files are read whatever state the batch ended in; each collected picture is recorded on its shot until checked, and picture files are written whole or not at all. Economy is switched off in code (`ECONOMY_BATCHES = False`): no button, no new batch, no Autopilot use, no Doctor suggestion. A batch already outstanding is still collected.

**Results.** 744 passed, 0 failed, 0 skipped from a fresh copy (675 before F1, 31 in `tests/test_economy.py`, 32 in `tests/test_batch_recovery.py`, 6 in `tests/test_listing.py`), outside connections blocked and none attempted; lint and page syntax clean. The tests for B1 to B4 (five) fail on `124fea6`; 27 of the 32 recovery tests fail on the first F1 version (the other 5 cover interruptions that were already safe). Protections were broken on purpose and the tests caught each. Page checks: 16 of 16 at 1440 and 390 px on an isolated copy. Two setup changes to existing tests: `conftest.py` switches Economy on so that they still exercise the batch code, and the fake in `test_cost.py` now reports a cancelled batch as over.

**Also fixed with F1.** Listing projects crashed if a file vanished from the projects folder mid-listing, which made one earlier test fail about once in 40 runs. Only that case is skipped (`studio/storage.py`); other errors still surface. A project whose `project.json` cannot be read is still left out of the list without a message, as before; that is not changed.

**Behaviour changes to accept.**
- Stop no longer cancels a batch; Resume collects it.
- A failed, expired or cancelled batch is collected as far as it got; the step pauses only if pictures are missing, and Resume draws just those.
- "Draw now" waits for Google to say the cancellation is over (up to five minutes, then asks you).
- Pictures left unchecked by the earlier code are never redrawn on a guess: you choose to keep them or draw new ones.
- A video with an outstanding batch cannot be deleted, and its pictures cannot be rejected, until it is collected or given up.
- A result for a picture that changed or was removed is kept in `images/kept`.
- A video saved as Economy now draws at the normal price.

**Not verified.**
- Nothing ran against Google. Finding a lost batch relies on Google listing it with its label; if it is not found, the studio stops and asks you, and sends nothing.
- How Google bills cancelled or failed batches is unknown. Those charges stay counted as uncertain for you to reconcile.
- Pictures redrawn after a cancellation you confirmed may be paid twice. The question says so.
- Whether Google returns result files for unsuccessful or cancelled batches, and how long a cancellation takes.
- If you give up on a batch whose results cannot be read, or whose cancellation never finishes, anything it made is drawn and paid again.
- The picture inspector can still redraw a collected picture once when it finds a serious fault, as for any picture; that replaces the file.

**To switch Economy on again** after acceptance is a one-line change that needs your authorization.

#### F2 verification

**What changed.** The two columns of a video's page now follow the space they actually have: side by side while the main one gets at least 520 px, stacked otherwise (`static/ui.css`). The voice card's sliders wrap instead of being squeezed. The Storage card states what happens to files. The messages about Economy say it is off, that F1 is accepted, and that switching it on waits for authorization. No behaviour changed.

**Main column width, BHIM panel closed / open:**

| Window | Before | After |
|---|---|---|
| 1280 px | 548 / **168** | 568 / 552 |
| 1440 px | 708 / 328 | 728 / 712 |
| 390 px | 366 / full-screen panel | 366 / full-screen panel |

With the panel open at 1280 and 1440, the side cards sit below the main column.

**Results.** 749 passed, 0 failed, 0 skipped from a fresh copy (744 before, 5 in `tests/test_f2.py`). Browser, isolated copy: 66 page measurements with no letter-wrapped labels, clipped or covered controls, or sideways scroll; 75 of 75 interaction checks. The layout is checked in the browser only, not by the test suite.

**Limits.** Checked in Chrome on the desktop, not on a real phone. The action bar at the foot of a step stays on screen while scrolling and covers what is behind it until you scroll further, as before.

### PE2: takes, history and locks

| ID | Work | Accept |
|---|---|---|
| PE2.1 (M) | Asset record per picture, clip and voice line: stable id (shot ids are reused on replan), file, prompt, model, settings, cost, time, source, state. Old projects are read as they are | Every new asset has a record; old projects open unchanged; nothing rewritten |
| PE2.2 (M) | A new take gets a new file; rejected pictures and re-records are kept | No code path deletes or overwrites a paid file; a test fails if one is added |
| PE2.3 (M) | Compare, approve, lock, replace, roll back, with your confirmation | A locked asset survives redraw, replan, resume, Autopilot and BHIM; rollback restores the exact bytes |
| PE2.4 (S) | Concurrency and recovery: two jobs cannot write one asset; a crash mid-take leaves a consistent record | Forced-concurrency and kill tests pass |

Needs F1 and D2, D4. No paid calls: extra takes are paid only when you ask for them.

#### PE2.1 verification

**What exists now.** Every generated picture, clip and voice take in a project gets a record in that project's `asset-records.jsonl` (`app/studio/assets.py`). The file is only appended to; `project.json` is not used for it, and there is no database or migration.

| In a record | |
|---|---|
| Identity | Its own id (`a_…`), type, project, file path. Shot, scene or character are references only |
| How it was made | Prompt, model, provider, settings, the files that went in (with their asset ids), operation id, step, whether the studio started it by itself, time |
| Money | Ledger references, noted **before** the request is sent. Status and BHIM's estimate are read live: confirmed, uncertain, not charged, none (a reuse), unknown |
| Life | made, moved, copied, approved, rejected, failed. State is worked out on reading: available, replaced, removed, failed, unconfirmed, not made |

The record is written before the provider is asked; if it cannot be written, nothing is sent. Batch results and reuses are recorded once however often they are collected.

**Not covered.** Files made in BHIM chat folders, voice samples and the shared disclaimer clips are not project assets and get no record. Assembled files (a scene's joined voice track, the video, locally drawn thumbnail titles) are not generated takes. Projects made earlier get no records; only what is generated from now on does.

**Changed by PE2.2.** A redraw, re-record or rejection no longer loses the earlier file (below).

**Results.** 771 passed, 0 failed, 0 skipped from a fresh copy (749 before, 22 in `tests/test_assets.py`), outside connections blocked. The real `gemini.image`, `tts` and `video` ran over a fake network. Protections broken on purpose were caught. Browser, isolated copy: a video run from script to review left its records; an older project opened with every file unchanged.

**Limits.** Verified with fakes only. The record file appears in the video's Files tab, beside `project.json`. There is no screen for the records yet (PE2.3, PE4.3).

#### PE2.2 verification

**What changed.** Each generation is written to its own file under the project's `takes/`, named after its content, and only then copied to the working name the studio already used (`images/scene-001-part-001.png` …). Takes are never written, moved or removed again. Whatever is about to be replaced or removed, including files made before this, is preserved in `takes/` first; if that fails, the file is left alone. Records gain `take`, and reading them gives `file`: where that exact content is now.

| Action | Before | Now |
|---|---|---|
| Redraw a picture | Old file replaced | Old take stays |
| Reject a picture, remove or re-plan a scene | File deleted | Taken out of use, kept |
| Re-record a voice | Old line and scene audio replaced | Both kept |
| New, rejected or approved clip | Kept in `video/kept` when rejected or remade | Also has its own take |
| Your upload over a drawn sheet, thumbnail redrawn | Replaced | Kept first |
| Picture memory | Entries removed after 60 days; a new take wrote over the old | Pictures are never removed or written over |
| Shared voice memory | A new recording wrote over the old | Old one set aside |
| Library, Delete | Unused files could be trashed | Takes are refused |

**Results.** 798 passed, 0 failed, 0 skipped from a fresh copy (771 before, 27 in `tests/test_takes.py`), outside connections blocked and none attempted; lint and page syntax clean. One wording test in `tests/test_f2.py` changed with the Storage card, and the whole-video test in `tests/test_assets.py` now leaves `takes/` out of its file scan. 15 protections were broken on purpose and the tests caught every one (the first run missed three; tests were added). Browser, isolated copy, 10 of 10. The guard test lists every call that can delete or replace a file and fails on a new one; it reads source code, so it cannot see a write made some other way.

**Limits.**
- Verified with fakes only. How Google bills these requests remains unverified.
- Disk use grows: a generated file in use is stored twice, and every replaced or rejected one stays. Project backups and "Download everything" include `takes/`.
- Individual takes cannot be deleted through the Library. They stay until the project is deleted, and their disk use is counted with working files, not shown apart. D4's "you remove takes by hand" waits for a later milestone.
- There is no comparison or rollback screen yet (PE2.3). Earlier takes are in the Library's Files list.
- Takes are not locked against you: a tool outside the studio can still change them.
- Your own uploads get no take when added. A video's intro, ending or music that you replace is preserved first; the studio-wide default intro, ending and logos are replaced as before. Renders are remade as before (scene audio is preserved; previews and Shorts are not). Rejected script drafts are preserved but have no records.
- Files already deleted or replaced before this cannot be brought back.
- Files you move to the Trash yourself are still purged after 30 days.

#### PE2.3 verification

**What exists now.** A **Takes** tab in each video (`app/studio/takes.py`, `static/js/takes.js`). For every shot picture, clip, scene voice-over and character sheet it shows the takes side by side, with preview or playback, prompt, model, settings, time, BHIM's cost estimate, which one is in use, which is or was approved or rejected, and the history. Locks, approvals, rollbacks and recording details are appended to the PE2.1 record file; there is no new store and no database.

| Action | What it does |
|---|---|
| Approve, reject | Marks one take. No file changes. The take in use is rejected with "Reject & redraw", not here |
| Lock, unlock | A locked file cannot be redrawn, re-recorded, replanned, replaced, removed or trashed by the buttons, Resume, Autopilot, the Video Assistant or BHIM. Actions that would are refused before anything is changed or sent; "do all" steps skip it and say so |
| Use this take | Copies the earlier take back byte for byte and keeps the one it replaces. A scene voice-over gets its timing, words and sound-effect track back. A clip made from a replaced picture is taken out of use and kept |
| Replace approved work | The server refuses until you confirm, and Autopilot cannot confirm. The Video Assistant does not do it by itself |

**Results.** 839 passed, 0 failed, 0 skipped from a fresh copy (798 before, 41 in `tests/test_pe23.py`), outside connections blocked and none attempted; lint and page syntax clean. Six earlier tests that redo approved work now give the confirmation the page would ask for. 22 protections were broken on purpose and the tests caught every one (the first run missed four: two tests were tightened, one added and one check corrected). Browser, isolated copy, 20 of 20 at 1280 px with the BHIM panel open and at 390 px.

**Behaviour changes to accept.**
- Redoing anything you approved (including by approving a step) now asks once more.
- With something locked, you cannot go back to the script or have the shots planned again, and a scene containing a locked picture cannot be redrawn or removed, until you unlock it.
- Approving a step now also notes which take was in use in each file it covers.

**Limits.**
- Verified with fakes only. How Google bills these requests remains unverified.
- A lock covers the recorded voice and its effect track, not the scene's background-sound settings, subtitles or assembly.
- Voice takes are compared per scene. Single dialogue lines are kept (PE2.2) but cannot be chosen one by one.
- Voice recordings replaced before this have no saved timing: using one restores the exact audio, measures its length and drops the line timing.
- Shot numbers are reused when a scene is planned again, so a shot's takes can include pictures of an earlier plan; the prompt shows which.
- A lock stops the studio, not a tool that writes to the folder directly. It is not a lock against deleting the whole video.
- Takes cannot be deleted through the Library; disk use keeps growing. Previously lost assets cannot be recovered.
- Two writers of one file are handled by PE2.4. Take actions are still refused while a step is running.

#### PE2.4 verification

**What changed.** No new store or queue: `app/studio/assets.py`, `app/studio/takes.py` and the existing job runner.

| Problem | Now |
|---|---|
| A job, a button or the assistant could write one file at the same time | A working file is claimed by one writer at a time. A second writer is refused before anything is sent (it does not wait, which would pay twice). The page says the file is being written |
| Two clicks on "Reject & redraw" could start two paid redraws | One starts; the other is refused |
| The voice mix was written straight onto the recording in use | Mixed aside, then swapped in whole |
| Test picture or clip approval moved the file before recording it | Copied, recorded, then removed |
| Publish pictures, the picture memory, shared voice and disclaimer caches were written in place | Appear whole or not at all |

**After a kill, at the next start** (only where there is evidence of an interrupted operation; running it twice changes nothing):

| Killed | Recovery |
|---|---|
| Before the whole file had arrived | Partial file stays under `takes/…/incoming-…`, the take reads failed; asked for again. The first charge stays counted |
| After it arrived, before it was kept, recorded or placed | Kept and recorded; placed only if nothing stands there and it is not locked; not paid for again |
| Placed, before `project.json` was saved | The picture is inspected rather than redrawn; a clip or test take is attached |
| During a voice re-recording | The earlier recording stays whole, or the record is brought up to the new one |
| During "Use this take" | Finished if the file had changed; otherwise dropped |

**Results.** 873 passed, 0 failed, 0 skipped from a fresh copy (839 before, 34 in `tests/test_pe24.py`), outside connections blocked and none attempted; `ruff check` and page syntax clean. Overlaps were forced between threads; kills were real (a child process exiting with no cleanup) at each step of a picture, clip, voice recording, approval and rollback, over fake providers. 20 protections were broken on purpose and the tests caught every one (the first run missed two; tests were strengthened). Startup recovery, run over the 17 real projects with writing blocked, found nothing to do. No browser run: the only page change is one history label.

**Behaviour changes to accept.**
- An action on a file that another step is writing is refused with that message, instead of running over it.
- Starting the studio after a crash can now change a project: it finishes the interrupted take and notes it in the project's log.

**Limits.**
- Verified with fakes on macOS only. How Google bills a request cut off by a crash remains unverified.
- Claims are held by the running studio. A second studio on the same projects folder is already refused; other programs are not stopped.
- Two identical requests queued one after the other (for example "re-record" clicked twice) both run. Removing duplicate queued work is PE4.2.
- A kill in the middle of removing or re-planning a scene leaves its shots unfinished, so Resume draws them again; the earlier pictures are in Takes.
- Recovery runs only when the studio starts. It covers takes, rollbacks and voice records, not assembled videos or files in BHIM chats.
- One PE2.2 test that expected 12 simultaneous takes of one file now draws 12 different files, because that overlap is refused.

### PE3: character and world library

| ID | Work | Accept |
|---|---|---|
| PE3.1 (M) | Channel library of characters (sheets, expressions, voice, structured appearance, things to avoid), imported from existing projects and episode kits (`episodes.save_kit`, `series.asset`) | A new project reuses a saved character and voice; editing the library changes no finished video |
| PE3.2 (M) | Outfits, locations and props as named variants; chosen at planning with no extra AI call | An intentional change is a named variant; anything else is compared with the default |
| PE3.3 (M) | Continuity check across scenes and episodes: inspector results recorded per character and location | A report lists mismatches by shot; it never changes a picture by itself |

Needs PE2. New sheets are paid.

#### PE3.1 verification

**What exists now.** Each channel has a character library (`app/studio/characters.py`, on the Channels page). It is files under `workspace/channels/<channel>/characters/`; there is no database, migration or second store.

| In an entry | |
|---|---|
| Who | Name, description, gender, age, personality |
| Look | Turnaround and expression sheets (named by content, never written over); structured appearance: build, face, hair, eyes, skin, distinctive features, outfit |
| Sound | Voice |
| Rules | Things never to draw them with |
| Origin | The video, character and visual style it was saved from |

| Action | What happens |
|---|---|
| Save from a video | Sheets are found in the video, its episode kit or its long video. No AI call. An entry with the same name is replaced only when you say so |
| Pick on New video (up to 6) | The new video takes its own copy. The script writer is told about them in the one call it already makes; the result is held to the library's id, name, description and voice |
| Drawing and casting | A library sheet is used as is, and a voiced character is not cast. An entry with no expression sheet gets none |
| Edit or remove | Affects new videos only. A removed entry's folder is moved aside, not deleted |

Long videos hand the copies to each part.

**Results.** Full suite from a fresh copy of the code: 890 passed (873 before PE3.1 and 17 new tests in `tests/test_pe31.py`), no failures, no skips, no outside network calls. `ruff` and JavaScript syntax checks pass. Browser checks on an isolated copy with a fake provider, desktop and 390 px: 15 of 15, no page errors. Breakage checks: 18 protections removed one at a time. The first pass caught 15; tests were added for the other three (six-character limit, renaming onto a taken name, an id pointing outside the library), and all 18 are now caught. Real projects, settings, database, earlier backups, memory, channels and 178 paid media files are unchanged.

**Behaviour changes to accept.**
- A picture of a character with "never draw" entries carries that rule in its prompt.
- Deleting a channel now also deletes its character library. Videos keep their copies.
- "Things to avoid" now carries over to later parts and episodes.

**Limits.**
- Verified with fakes only. Whether pictures and voices actually stay consistent across real videos is not proven; that needs a paid sample.
- A sheet keeps the visual style it was drawn in. Using it in a video with a different style can mix looks.
- The structured fields are filled by you: importing does not split the description into them, because that would need an AI call.
- Backups keep the character details but not the sheet pictures, as for all pictures.
- Only videos made for a channel can use a library. Characters are picked on the New video page, not through the BHIM chat.
- The cost estimate before a video starts does not yet subtract the sheets you will not pay for.
- "Re-cast all with AI" in a video still changes a library character's voice in that video.

#### PE3.2 verification

**What exists now.** `app/studio/world.py`. Library characters keep named outfits; each channel keeps places and props with named variants, as files under the channel. A new video takes a copy. The shot planner is offered the names inside its existing call (the call is unchanged when a video has none). The saved wording is then put into the continuity ledger:

| Planner answers | Ledger and picture |
|---|---|
| A saved variant's name | That variant; recorded as deliberate; the picture inspector is told |
| Anything else for a saved outfit | The usual outfit; what the planner wrote is kept for the continuity report |
| A saved place or prop | Its saved wording |

**Fixed on the way.** The channel page's main column shrank to 42 px at 1280 px with the BHIM panel open (the fault F2 fixed on the video page). It now stacks, and is 320 px or more at every width checked.

**Results.** Full suite from a fresh copy: 899 passed (890 before and 9 new in `tests/test_pe32.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 13 of 13, including 1280 and 1440 px with the BHIM panel open and closed and 390 px, no page errors. 16 protections were broken on purpose and the tests caught all. Real projects, database, earlier backups, memory, channels and 178 paid media files are unchanged.

**Limits.**
- Verified with fakes only. Whether the picture model follows "not the clothes on the sheet" while the sheet is attached needs a paid sample.
- No sheet is drawn for an outfit variant.
- Only channel videos. The planner sees up to 30 places, 30 props and 8 variants each, which lengthens that one call.
- A change of outfit the story makes without a saved variant is replaced by the usual outfit.

#### PE3.3 verification

**What exists now.** `app/studio/continuity.py`, `GET /api/projects/{slug}/continuity-report` and a **Continuity** tab. The report is worked out when you open it, from the inspector's findings kept on each shot, the scene ledgers and up to six earlier parts or episodes. Nothing is stored or changed, and there is no extra AI call: the inspector's existing answer may now name the character concerned.

**Fixed on the way.** The test picture was inspected but its verdict was dropped, so that shot never counted as inspected in quality figures.

**Results.** Full suite from a fresh copy: 905 passed (899 before and 6 new in `tests/test_pe33.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 10 of 10 at 1280 and 1440 px (BHIM panel open and closed) and 390 px, no page errors. 10 protections were broken on purpose and the tests caught all. Real data and paid media unchanged.

**Limits.**
- Verified with fakes only. The inspector compares each picture with the character sheets; how well it judges real pictures is unproven, and it does not compare one picture of a place with another.
- Outfit changes are found by wording, so two phrasings of the same clothes can be listed.
- Pictures made before this have only a one-line verdict, and it is not known whether some were inspected at all.

#### DQ.1 verification

**What exists now.** `app/studio/structure.py`. For story videos of 10 minutes or more: three acts and five timed turns (the climax where the beat sheet already puts it), given to the script writer in its one call, to the outline of a video made in parts, and to the review call, which now also reports each turn and character arc. Dialogue share, characters who drop out or arrive late and narrator-only stretches over two minutes are counted in code. The script step shows both before approval. Short and factual videos are asked exactly as before.

**Results.** Full suite from a fresh copy: 911 passed (905 before and 6 new in `tests/test_dq1.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 8 of 8 at 1280 and 1440 px (BHIM panel open and closed) and 390 px, no page errors. 13 protections were broken on purpose and the tests caught all. Real data and paid media unchanged.

**Limits.**
- Verified with fakes only. Whether the writer follows the structure, and whether the review judges it well, needs a paid sample.
- The thresholds (35-70% dialogue, two minutes of narrator) are judgement, not measured from your videos.
- For a video in parts, arcs are not judged across parts.

#### DQ.2 verification

**What exists now.** The shot planner returns `shot_type`, `angle` and `location` for each shot in its one call; they are stored on the shot and shown in the scene plan. `app/studio/framing.py` flags, per scene, neighbouring shots with the same size, angle and people, and scenes of four or more shots where one size is three quarters or more. Older plans are read from the picture descriptions.

**Results.** Full suite from a fresh copy: 916 passed (911 before and 5 new in `tests/test_dq2.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 11 of 11 at 1280, 1440 and 390 px, no page errors. 11 protections were broken on purpose; the first run missed one, a test was added and all are caught. Real data and paid media unchanged.

**Limits.**
- Verified with fakes only. It judges the plan, not the drawn picture.
- Reading older descriptions is by keywords; a shot that says nothing is left unjudged.
- It reports; it does not replan a scene.

#### DQ.3 verification

**What exists now.** `app/studio/music.py`. Source, licence and moods per file in `workspace/music.json`; a music choice per scene; a mood match (licensed files only) when a scene has none. When any scene differs from the usual track, one music track following the scenes is built and mixed with the existing ducking. The audio check reports a used file with no source and licence.

**Fixed on the way.** Cutting looped MP3 by time lost about 0.025 s at each cue, which would have drifted over a long video; segments are cut by sample count.

**Results.** Full suite from a fresh copy: 943 passed (938 before and 5 new in `tests/test_dq3.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 12 of 12 at 1280, 1440 and 390 px, no page errors. 10 protections were broken on purpose and the tests caught all. Real data and paid media unchanged.

**Limits.**
- `assets/music` is empty, so there is nothing to hear until you add licensed files. Verified with test tones; how cues sound with real music is not judged.
- Mood matching is by shared words.
- The licence note is what you type; it is not verified.

#### DQ.4 verification

**What exists now.** `app/studio/readiness.py`, `GET /api/projects/{slug}/readiness` and a **Production report** card at the review step. It reads what the other checks already hold and whether the video, pictures and recordings are really there. *Not ready* means something is broken, missing or out of date; a different length from the one asked for, and the script, structure, continuity, framing and caption points, are *worth a look*. It never blocks approval.

**Results.** Full suite from a fresh copy: 956 passed (943 before and 13 new in `tests/test_dq4.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 7 of 7 at 1280, 1440 and 390 px, no page errors. 13 protections were broken on purpose and the tests caught all. Real data and paid media unchanged.

**Limits.**
- Verified with fakes only. It is only as good as the checks it gathers.
- A missing speech model shows as one point to look at on every video.
- Autopilot does not read it.

### PE4: saved queue and Monitor

| ID | Work | Accept |
|---|---|---|
| PE4.1 (M) | Save each queued job with target, dependencies, priority and attempts, inside the existing `jobs.py` and `revive.py` | Kill with three queued steps, restart: each runs once; stopped stays stopped |
| PE4.2 (M) | Pause, cancel, safe retry; no completed paid work repeated | A fake-provider count shows no duplicate across kill points |
| PE4.3 (M) | One Monitor view: project, part, scene, shot; waiting, running, done, failed, needs approval; estimate, spend, uncertain charges | Numbers match the ledger; browser checks at desktop and phone width |

PE4.1 and 4.2 need F1; PE4.3 reads PE2 records.

#### PE4.1 verification

**What exists now.** `app/pipeline/saved.py`, inside the existing `jobs.py` and `revive.py`. Each queued step is saved in `project.json` (`saved_queue`) as operation, arguments, what it waits for, priority and attempts. After a restart the cut step resumes from its checkpoint and the waiting ones are queued again, once, under the auto-resume setting and budget, unable to buy paid video. Only the studio's own step modules can be saved; an upload and Autopilot's sound search are not repeated. No new queue.

**Results.** Full suite from fresh copies, split over four processes: 972 passed (956 before, 15 new in `tests/test_pe41.py`, 1 in `tests/test_structure.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. The first parallel run failed one video-billing test: the test app's start-up thread could re-apply saved settings over a test's own, a fault in the test setup that predates PE4.1; the tests now apply settings at once, with a test that failed before the fix. 11 protections were broken on purpose; one first went uncaught, a test was added and all are caught. Real data unchanged.

**Limits.**
- Verified with fakes; the kill is a real process exit, not a power cut.
- A waiting step older than a day is not run by itself.
- With auto-resume off, waiting steps stay saved and are not run; the Resume button continues from the checkpoint only.

#### PE4.2 verification

**What exists now.** In `jobs.py` and `saved.py`: a step identical to one already waiting or running is not queued; pause holds what waits (through restarts) and continue queues it again in order; one waiting step can be removed; a waiting picture or clip step is narrowed to the shots still missing. Routes under `/api/projects/{slug}/queue`; the buttons come with the Monitor (PE4.3). Retrying a failed step stays the existing Resume.

**Results.** Full suite from fresh copies (four processes): 981 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. 11 protections were broken on purpose; one first went uncaught, the test was tightened and all are caught. Real data unchanged.

**Limits.**
- Verified with fakes.
- Two different requests that overlap (for example two different sets of pictures) are both run.

#### PE4.3 verification

**What exists now.** `app/studio/monitor.py`, `GET /api/monitor` and a **Videos** section on the existing Runs & queue page (no second screen). Per video and part: state, queue with pause, continue and remove, scene and picture counts, ledger money (counted the way the spending limits count it), uncertain charges and the approved amount; opened, each scene and shot and the estimate of what is left.

**Results.** Full suite from fresh copies: 985 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 10 of 10 at 1280, 1440 and 390 px, no page errors. 8 protections were broken on purpose and the tests caught all. Real data unchanged.

**Limits.**
- Verified with fakes. "Spent" is the studio's ledger, not Google's bill.
- Shows up to 40 videos; chats and agent runs stay in the table below.

#### Open fixes verification

**What changed.** A take that is not in use can be moved to the Trash from the Takes tab (never a locked one; an approved one asks); takes are counted apart from working files. Replaced or removed studio-wide intro and ending, and channel intro, ending and logo, are kept in `previous/` (there are no studio-wide logos). Each write of a YouTube data file uses its own temporary file.

**Found by the browser check and fixed.** The first take of the test picture is filed under the test's name, so it could not be deleted; a test now fails without the fix.

**Results.** Full suite from fresh copies: 1002 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 6 of 6. 10 protections were broken on purpose and the tests caught all. An earlier full run exposed a fault from PE4.2: a step resumed after a restart could be swept up with the waiting ones and dropped before it ran; fixed, with a test that fails without the fix.

**Limits.** `previous/` folders are never cleared by the studio. Channel deletion still removes its whole folder.

### PE5: voice and audio

| ID | Work | Accept |
|---|---|---|
| PE5.1 (M) | Takes per dialogue line with emotion, pace and pronunciation; compare and approve | Approved lines survive re-record of the scene; unchanged lines cost nothing |
| PE5.2 (S) | Audio checks in code: missing lines, gaps, clipping, music and effect timing, extending `quality_check` | Each fault injected into a test video is reported |
| PE5.3 (M) | Local speech-to-text compared with captions (D6) | First measured on your recordings; shipped only if false alarms are acceptable to you; flags only |

Needs PE2.

#### PE5.1 verification

**What exists now.** `app/studio/lines.py` and a **Lines and takes** panel. A recording is identified by model, voice and words; its takes are the files already kept in `takes/`. Approval (`line_takes`) and per-line pace and pronunciation (`line_settings`) are in `project.json`, apart from the script. Changing a line records only that line; the scene is put together again from the others.

**Fixed on the way.** The delivery-tag listening check (a paid call) ran again for every unchanged tagged line on each re-record; only new recordings are listened to now. A line whose tag was read aloud is remembered, so it is not recorded with the tag again.

**Results.** Full suite from a fresh copy: 925 passed (916 before and 9 new in `tests/test_pe51.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 11 of 11 at 1280, 1440 and 390 px, no page errors. 11 protections were broken on purpose; the first run missed one, a test was added and all are caught. Real data and paid media unchanged.

**Limits.**
- Verified with fakes only; how takes differ in performance needs a paid sample.
- Takes made with a different delivery, voice or wording belong to that wording: they are listed again when you switch back.
- Two identical lines by the same speaker share settings and takes.
- The narration of an old scene without lines is one line.

#### PE5.2 verification

**What exists now.** `app/studio/audio_check.py`, run at assembly after `quality_check`; five more rows in the checks and in `production/quality-checks.md`: every line recorded (and unchanged since), no silence over 3 s between sounds or 2.5 s inside a line, voice and effect tracks not clipped, effects found and inside their scene, music present, readable and not above 50% volume.

**Results.** Full suite from a fresh copy: 933 passed (925 before and 8 new in `tests/test_pe52.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. 15 faults were removed from the checks one at a time and the tests caught all. No screen changed. Real data and paid media unchanged.

**Limits.**
- Verified on generated test tones. The thresholds are judgement; real voices may need them tuned.
- It cannot tell whether the right words were spoken (that is PE5.3).
- The checks describe the video when it was assembled.

#### PE5.3 verification

**What exists now.** `app/media/transcribe.py` (runs `whisper-cli` with a model file in `models/`; never downloads), `app/studio/speech_check.py` and a **Voice against captions** card. Each line is cut by its timing, transcribed in Hindi with one model load, and flagged when its likeness to the caption is under 0.65 (spelling variants such as nukta are treated as the same). Run only when you press the button; it changes nothing.

**Results.** Full suite from a fresh copy: 938 passed (933 before and 5 new in `tests/test_pe53.py`), no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. The first run failed the file-operation guard until the check's own temporary folder was added to the reviewed list. Browser with a stand-in program: 6 of 6 at 1280 and 390 px. 10 protections were broken on purpose; two first went uncaught or unapplied, were corrected and are caught.

**Measured on 14 December** with `ggml-large-v3-turbo-q5_0.bin` (574,041,195 bytes, SHA-1 `e050f7970618a659205450ad97eb95a18d69c9ee`, as listed), whisper.cpp 1.9.6, on an Apple M4 Pro with 24 GB. The app's own `speech_check.run` ran on copies of the voice recordings of 12 projects, with no network and no write access to `projects/` (the 201 source files are unchanged).

The first run found two faults that the stand-in could not show. Both are fixed, with regression tests:

| Fault | Effect | Fix |
|---|---|---|
| The program can print half a Devanagari character | The check stopped with a decoding error | Its printout is read as bytes |
| With `-nt`, and on long audio, the model drops the rest of the clip | 17 of 18 lines over 28 s were flagged | No `-nt`; lines over 15 s are cut at pauses, then joined |

Longest piece, compared on all 388 lines: 28 s flagged 7, 20 s flagged 5, **15 s flagged 2**, 10 s flagged 1 (with three cuts in the middle of speech and about 40% more pieces).

| Figure (15 s, all 12 projects) | Observed |
|---|---|
| Lines and audio | 388 lines, 4706 s (78 min) |
| Time | about 600 s, 7.8 times faster than real time; 28 to 68 s a project |
| Peak memory | 926 MB (peak footprint of `whisper-cli`) |
| Likeness to the caption | median 0.940, 5th percentile 0.830; 14 lines under 0.8 |
| Character difference from the script | 10.1% (spelling, digits, English words and recognition errors together) |
| Flagged at 0.65 | 2 of 388 (0.5%) |

Of the two flags, one is a false alarm: the model skipped the rest of a 14.7 s line that it heard in full with 10 s pieces. The other (a 5.6 s exclamation) is unclear from the text and needs your ear. So false alarms are 1 or 2 in 388.

**What it can catch,** simulated on the heard text, not on altered audio: the wrong line, 388 of 388; the second half missing, 304 of 387; the last third missing, only 22 of 380. It finds gross errors. It is not a proofreader, and a line that passes may still have a wrong word.

**Threshold and spelling rules: unchanged.** `ALIKE = 0.65` and `_plain()` caused no clear false alarm, and raising the threshold would mostly add flags for spelling. A larger model is not needed for this purpose.

**Not verified:** nobody listened to the recordings, so there is no true accuracy figure and no count of faults the check missed. One machine, one voice source.

**Recommendation:** accept PE5.3 as a free check for gross errors.

### DQ: drama quality (proposed, D3)

| ID | Work | Accept |
|---|---|---|
| DQ.1 (M) | Screenplay structure for 15–20 minutes: acts, turns, character arcs, dialogue share; checked inside the existing script and review calls | The plan and its check are visible before you approve the script; no added call |
| DQ.2 (M) | Store shot type, angle and location in the existing shot plan; rules against repetitive framing | Every shot has the fields; variety measured per scene |
| DQ.3 (S) | Music per scene from your files, with ducking (D5) | Cues follow scene mood; licence recorded per file |
| DQ.4 (M) | Production report before final approval: all checks and open problems on one page | A deliberately broken video is reported as not ready |

DQ.1 and DQ.2 share `ai/llm.py`; do them one after the other. Judging quality needs a paid sample, once, with your approval.

### PE6: production learning (M)

Store per video: redraws, takes, inspector passes, production time, actual and uncertain cost, your approval. Join to YouTube results already collected. **Accept:** every claim shows its video count; under 5 reads "not enough data"; a change is called an improvement only if it beats the earlier baseline on later videos. Needs PE2 and D2.

#### PE6 verification

**What exists now.** `app/intelligence/production.py`, kept on a video at final approval and shown on Grow. A figure is compared only with five or more videos having it: the median of the latest third (at least two) against the earlier ones, "better" or "worse" only beyond 5%. YouTube figures are joined for linked videos.

**Results.** Full suite from fresh copies: 1083 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean. Browser, isolated copy: 6 of 6 at 1280, 1440 and 390 px. 8 protections were broken on purpose and the tests caught all. Real data unchanged.

**Limits.**
- Verified with made-up videos. With today's history most figures will read "not enough data".
- It shows that two groups of videos differ, not why.
- Videos finished before this are counted from their files when you look.

### PE7: local AI trial (M)

One task at a time on this Mac: speech check first (shared with PE5.3), then one still-picture model on 20 real multi-character shots. Record time, memory, pass rate, your blind preference, licence and disk. Analysis: [local AI feasibility](BHIM_LOCAL_AI_FEASIBILITY_REPORT.md). **Accept:** a written go or no-go. Downloads need approval.

### PE8: local motion, lip-sync, LoRA

**Deferred.** Today's evidence says impractical on 24 GB. Reopen only if PE7 shows otherwise or hardware changes. Not part of acceptance.

## 7. Test strategy (every milestone)

- **Automated:** fake provider under the real Google library, so requests are counted; outside connections blocked; fresh clean clone for the final run; no test weakened or skipped.
- **Break it on purpose:** remove each new protection in a scratch copy and confirm a test fails.
- **Integration:** a fake-provider production from idea to final file, with kills at each step.
- **Browser:** isolated copy, desktop and phone width, screenshots looked at.
- **Data:** checksums of projects, paid media, ledger, settings and backups before and after; a checkpoint before risky changes; old projects still open.
- **Cost:** number of requests and ledger entries asserted; no new AI call unless the milestone states it.
- **Report:** what was tested, partly tested and not verified.

## 8. Sequence and dependencies

```
F1 → PE2.1 → PE2.2 → PE2.3 → PE2.4 ┬→ PE3 ───────┐
F2 (any time)                      ├→ PE5 ───────┤
F1 ────────→ PE4.1 → PE4.2 ────────┴→ PE4.3 ─────┤
DQ.1 → DQ.2 (after PE2.1);  DQ.3 (any time)      ├→ DQ.4 → A1 → A2
PE6 (after PE2);  PE7 (any time, separate script)┘
```

**Recommended order:** F1, F2, PE2, PE3, PE5, DQ, PE4, A1, A2, then PE6 and PE7.

PE4 comes later than in your stage list: the queue already resumes the interrupted step, and takes and character continuity matter more to the result. PE6 needs several finished productions to say anything.

**Never in parallel** (same files): F1, PE2.2 and PE4.1 (`images.py`, `jobs.py`); DQ.1, DQ.2 and PE3.2 (`llm.py`).

## 9. Risks and approval gates

**Gates that need your word each time:** paid calls; changes to real projects or paid media; spending limits and the "Stop at the budget" switch; deleting anything; database migrations; downloads and installs; commits and pushes; starting each milestone.

| Risk | Response |
|---|---|
| Fakes cannot show picture, voice or story quality | Small paid samples at DQ and A2 only, amount approved first |
| Google's prices and billing rules are assumed | Compare the ledger with one month's bill before A2 |
| Estimates ran about 22% low; a limit can be passed by one call that costs more than its hold | Approve with headroom; keep the gate on during A2 |
| Second system creeping in (second queue, asset store, execution log, memory) | Extend `jobs.py`, project storage, the ledger, `guidelines`, `playbook`, `lessons`; a new store needs a written reason |
| Old projects break when records are added | Records are additive; test on copies of real projects |
| Disk fills with takes | D4; show usage; no automatic deletion |
| One disk holds the repository and all backups | Push, or copy `backups/` elsewhere, on your approval |
| Linux differs from this Mac | CI runs on every push (first green on 14 December, commit `2396799`) |

## 10. Final acceptance

**A1, rehearsal (no paid calls):** an isolated project with a fake provider runs idea to exported file at 15–20 minutes, is killed at five chosen points, and finishes with no duplicate request and a correct ledger.

#### A1 verification

**How.** `python scripts/rehearsal.py run <empty folder>`: an isolated copy, the real google-genai library over a fake Google, sandboxed with no network. An 18-minute drama request (made in two parts, joined), with the studio killed (SIGKILL) while writing the script, recording the voice, drawing pictures, assembling a part and joining the parts. The driver only approved, started part 2, merged and pressed Resume where the studio does not resume by itself.

**Result (fifth run, all fixes in).** 17.23 minutes, one 1920×1080 file with burned and separate Hindi captions, -15 LUFS. All five kills happened. 86 shots and every voice present; both parts passed every quality and sound check. 227 requests (63 text, 114 speech, 50 pictures) and 227 ledger entries: 223 charged, 4 left open for the 4 requests cut off by a kill. No request was paid twice without a kill to explain it. Fake-price total $5.89. 13.7 minutes to run.

**Found by the rehearsal and fixed, each with a test that fails without the fix** (`tests/test_a1.py`):
- Resume before the first script, on a video with research off, ran the paid research you had turned off (also by itself after a restart). The Monitor likewise asked you to approve it.
- Resume on a long video after an interrupted merge wrote a paid script for the whole-video container and left the video at the script stage.

**Not shown by it.** Picture, voice and story quality, Google's real billing and behaviour, and a power cut. The pictures and words were placeholders.

**A2, one real production (paid, approved first).** Estimate today for stills: about **$13 likely at 15 minutes and $17 at 20** (ceilings $85 and $113), before the 22% shortfall seen in past estimates.

Proposed thresholds, for you to set:

| Criterion | Proposed measure |
|---|---|
| Length and format | 15:00–20:00, one 1920×1080 file, passes `quality_check` |
| Story | You judge it coherent from start to end, with no missing or repeated scene |
| Characters | At least 95% of character shots accepted without a redraw; none unresolved in the final cut |
| World continuity | No unexplained change of place, costume or prop that you notice |
| Voice | Every line present; you accept each main character's voice |
| Captions | Match the approved script; speech-check flags all reviewed |
| Music and effects | Present, licensed, never covering speech |
| Manual work | Only approvals, chosen redos and upload; count them and the time you spend |
| Cost | Within the approved amount; no unexplained uncertain charge |
| Recovery | One deliberate restart mid-production repeats no paid work |
| History | Any shot can be traced to its takes, prompt, model and cost |

Advanced AI Drama is complete when A2 passes. Limitations found then are written into its report.

## 11. Testable without paid calls or production changes

Everything in F1, F2, PE2, PE4 and A1; the structure and storage of PE3, PE5, DQ and PE6; PE7's local runs (after download approval). **Needs paid samples:** new character sheets, voice performance quality, screenplay quality, and A2.
