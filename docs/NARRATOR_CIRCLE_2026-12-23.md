# Narrator circle (23 December 2026)

The owner authorized this milestone on 23 December 2026 ("yes start building the rishi narrator milestone"). The decision was a dedicated AI narrator: an elderly rishi, the channel's only narrator, lip-synced on every narrator line. Nothing is committed.

## 1. Objective and scope

- A channel can have one narrator face.
- Every narrator line of a video is said by that face, lip-synced to the studio voice, in a circle at the bottom right.
- The circle hides in three cases: while a story character speaks, during YouTube's end screen, and wherever a clip is missing.
- Clips are paid talking clips, bought only on the owner's click at the price shown.
- A paid test of about 20 seconds comes before buying a whole video.

## 2. What was built

| Part | Where |
|---|---|
| A **Narrator face** slot per channel. It accepts PNG, JPG or WebP of at least 512 px. A replaced face is set aside in `previous/`, never deleted. | `app/studio/channels.py`, `static/channels.js` |
| **Planner** (read-only):<br>• narrator lines are cut into pieces one clip can say: sentences first, then clauses, then halves at the nearest pause, each at most about 7.9 s;<br>• each piece gets a stable key, clip length and price;<br>• pieces are grouped into appearances of the circle; pauses under 2.5 s keep it on, and a character's line always ends one;<br>• the end-screen time is kept free (9 s, minus any ending clip);<br>• the brief for the page. | `app/studio/narrator.py` |
| **Buying**:<br>• the face is centred on a wide frame, with the sides a blur of it;<br>• one Omni talking clip per piece, all starting from that same picture;<br>• `VEO_CONCURRENCY` clips at a time;<br>• earlier clips are never written over;<br>• each clip is recorded the moment it is on disk, then its lip match is measured (free);<br>• a failure keeps the earlier clip;<br>• a stop or an early failure always frees the buttons. | `app/pipeline/narrator.py`, `jobs._after_stop` |
| **Drawing**:<br>• one small transparent track as long as the story, laid over it in one pass;<br>• a round mask with a thin light ring;<br>• the circle fades in and out in 0.25 s;<br>• clips melt into each other in 0.2 s over the narrator's still;<br>• the sound is copied untouched. | `app/media/circle.py` |
| **Assembly**:<br>• each piece is fitted to the studio voice with the existing `lipfit`;<br>• a piece that can't be fitted is left out (the circle hides there);<br>• if drawing fails, the video is made without the circle;<br>• a "Narrator circle" quality check reports pieces lip-synced, appearances and average lip match. | `app/pipeline/assemble.py` (`_narrator_circle`) |
| **API**:<br>• `POST /api/projects/{slug}/narrator/make {usd, which: all\|test}`;<br>• `POST /api/projects/{slug}/narrator/use {use}`;<br>• the project read includes `narrator_circle`. | `app/api/approvals.py`, `app/api/projects.py`, `app/api/schemas.py` |
| **Project page card**:<br>• on the images, review and finished screens;<br>• shows the face, pieces made, seconds and price;<br>• buttons for the ~20 s test, Make all / the remaining, and the circle on/off;<br>• notes failed, outdated and too-long pieces. | `static/js/steps.js`, `static/js/tabs.js`, `static/js/bind.js` |
| A small refactor: `talking.timed()` is the shared pause-snapping timer, and the talking shots use it unchanged. | `app/studio/talking.py` |

Reused, not duplicated: the talking-clip path (`gemini.video(talking=True)`, the Omni model, the ledger and its "resumed work never buys" rule), `lipfit`, the job queue, project storage and the channel media slots.

**Money safeguards.** All of these existing safeguards apply:
- Talking shots must be on.
- The price must match the one shown.
- The model must be Gemini Omni.
- `costs.require_room` applies.
- Automatic or resumed work never buys a clip.

**Owner's channel.** The chosen rishi portrait (`~/Pictures/GyanHiMoksh/narrator-rishi.png`, byte-identical) was set as the Gyan Hi Moksh narrator face. No clip has been bought.

## 3. Tests

- **New `tests/test_narrator.py` (12 tests):**
  - cutting into pieces (every word once, in order; each piece fits one clip; character lines left out);
  - grouping and hiding;
  - end-screen time;
  - the channel face slot (size and type checks, replaced face kept);
  - pixel checks that the circle is round, in the corner, and shows clip, then still, then nothing;
  - no purchase without the setting or the confirmed price;
  - no circle without a face;
  - test-then-rest purchase within 20 paid seconds;
  - bought clips drawn in a full assembly, and the circle turned off;
  - a new face retires old clips without overwriting them;
  - a failure keeps earlier clips, and an early failure or stop frees the buttons;
  - prompt and start-picture content.
- **Full suite (final run): 1,370 passed, 1 failed, 0 skipped.**
  - The failure is `test_prompts[script.reviewer]`.
  - It is **pre-existing**: `app/ai/llm.py` has uncommitted reviewer wording from an earlier session that differs from `tests/snapshots/prompts.json`, and it is identical to the pre-milestone checkpoint.
  - Not touched, because it is out of scope.
- **First full run (before fixes): 3 failures.**
  - My new page code broke the HTML-escaping ratchet. I fixed it with `html```/`esc()`, adding no new unescaped values.
  - The prompt failure above.
  - `test_workspace` "restart needed", caused by my editing files during the run. It passes alone and in the final run.
- `ruff check` on all changed and new Python files: passed.

## 4. Browser and end-to-end checks (isolated copy, no keys)

The checks used a copy of the code on port 8791. It had copied settings, the copied Gyan Hi Moksh channel and the Aankh Phadakna project, no `.env`, and no API keys in its environment.

- **Project page (finished video), 1280 px and 390 px:**
  - the card shows the rishi, 60 pieces, 309.6 s and ≈ $26.60;
  - the test button shows ~$1.26 (3 pieces, 18 paid seconds);
  - no page errors.
- **Buy button:**
  - Cancel sends nothing.
  - Confirm sends nothing, because the server refused before queueing. The first attempt instead failed in the job and showed the flag-left-on bug, which was then fixed with an API-level check.
- **Circle on/off toggle and channel page Narrator face slot:** both work.
- **Full 6-minute build of the real video with stand-in clips** (the start picture plus the real voice, no AI):
  - 60 of 60 pieces lip-synced;
  - circle hidden during Aarav's opening line, the closing character line and the ending clip; shown during narration;
  - assembly took 12 min while the test suite ran alongside; the circle step about 6 min (fitting about 4 min, drawing about 2 min).
- **Two checks failed in that build, neither caused by the circle:**
  - "Runtime vs requested" was already failing.
  - "Starts without dead air": this project still has the 3 s on-video disclaimer, and with today's settings (disclaimer voice off) it is silent.

## 5. Data and money

- **No paid call in this milestone.**
  - The 4 rishi pictures (~$0.16) were made just before it, with the owner's yes.
- **Your real data:**
  - project, final video and settings unchanged;
  - the only change to real data is the new `workspace/channels/75b4da924b/narrator.png`.
- **Spending:**
  - this month is $570.09 of the $510 budget;
  - "Stop at the budget" is off, so the budget does not block purchases.
- **Checkpoint:** `refs/bhim-checkpoints/pre-narrator-2026-12-23` (`a55c632`). It holds the uncommitted work as it was before the milestone. No reset or clean was used.

## 6. Limitations

- **Not yet verified with real clips.** Lip quality on the rishi is unknown until the paid test. Omni makes its own speech, and `lipfit` retimes the picture to our voice.
- **Takes effect only after a restart.** The running studio has to be restarted to load this code.
- **Approved videos must be re-opened and re-made** to get the circle. For Aankh Phadakna, turn off its on-video disclaimer first, or the opening 3 s will be silent.
- **Pauses show a still face.** During pauses under 2.5 s the face is a still picture, chosen to avoid blinking at scene changes.
- **One narrator per channel**, with no per-video face.
- **Vertical videos** place the circle above the phone's buttons (12% from the bottom, 28% of the width). This is untested on a real vertical video.
- **Clip counts round up.** Each piece is billed at 4, 6 or 8 seconds, so a 6-minute video costs about $26–27, not 309.6 s × $0.07.

## 7. Acceptance checklist

- [x] A narrator face per channel, set to the rishi
- [x] Every narrator line cut into one-clip pieces and priced, with the total shown before buying
- [x] Clips start from the same portrait (consistent face) and are lip-fitted to the studio voice
- [x] Circle at the bottom right, about 16% of the width, round with a ring, fading in and out, clips melting into each other
- [x] Hidden for character lines, the end screen and missing or failed clips; no circle if drawing fails
- [x] Bought only on a click, at the shown price, with the existing safeguards
- [x] Tests, full regression run, browser check and real-length end-to-end build (stand-in clips)
- [ ] Paid ~20 s test with real clips (**$1.26**), which needs the owner's yes
- [ ] Owner's acceptance after watching it

## 8. Git

Nothing committed or pushed.

| | Files |
|---|---|
| New | `app/studio/narrator.py`, `app/pipeline/narrator.py`, `app/media/circle.py`, `tests/test_narrator.py`, this report |
| Changed | `app/pipeline/assemble.py`, `app/pipeline/__init__.py`, `app/pipeline/jobs.py`, `app/studio/talking.py`, `app/studio/channels.py`, `app/api/approvals.py`, `app/api/projects.py`, `app/api/schemas.py`, `static/channels.js`, `static/js/steps.js`, `static/js/tabs.js`, `static/js/bind.js`, `docs/USER_GUIDE.md`, `docs/BHIM_ADVANCED_AI_DRAMA_COMPLETION_PLAN.md` |

## 9. Next step

Restart the studio. Then, on the next Gyan Hi Moksh video, or on Aankh Phadakna after re-opening it and turning off its disclaimer, press **🧪 Test the first ~20 s ($1.26)**, re-assemble and watch the lips. If they look good, buy the rest.

## 10. Paid test, 24 Dec 2026

- **First try:** 1 of 3 clips made ($0.42, lip match 0.84). The other 2 were refused before sending, so nothing was charged for them. Cause: the clips were sent side by side. All narrator clips start from the same picture, and the paid-video ledger refuses a second request from a picture while one is still open, which is the double-billing guard.
- **Fixes:**
  - Narrator clips are now made one at a time (`app/pipeline/narrator.py`). The guard is unchanged.
  - The test is always the same first ~20 paid seconds, minus clips already made, so a retry never adds pieces (`app/studio/narrator.py`).
  - The test button stays until the test pieces exist (`static/js/steps.js`), and the test-only "nothing left" message is clearer (`app/api/approvals.py`).
  - New test `test_clips_from_the_one_narrator_picture_are_made_one_at_a_time`, and a fixed-test assertion.
- **Tests:** narrator 13/13 pass. In the full suite, the only failures are the pre-existing `test_prompts[script.reviewer]` and `test_workspace` restart_needed. The workspace test fails only while code changed after the studio started, and passes alone.
- **Second try:** 2 of 2 made ($0.84). The test total is $1.26, with lip match 0.47, 0.84 and 0.80 (average 0.70).
- **Video:** Aankh Phadakna was re-opened, with its disclaimer and burned subtitles turned off, then re-assembled with replace. The old final was copied to `publish/previous/`. The circle is shown from 10.9 s to 24.1 s, the first narrator lines right after Aarav's cold-open lines, and is hidden elsewhere. The face is consistent and the mouth moves with speech. The YouTube upload is unchanged.
- **Still open:** the owner's acceptance, and whether to buy the remaining 57 pieces (about $25).
- **Accepted by the owner on 24 Dec 2026:** "it looks fine". The remaining 57 Aankh Phadakna pieces were not bought, at the owner's choice. Future Gyan Hi Moksh videos will keep showing the narrator, and each video's clips are still bought only on a confirmed price.
