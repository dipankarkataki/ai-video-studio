# BHIM M3: topic, genre, length and script intelligence

14 December 2026. Tasks T13 to T18, under the owner's directive of the same day. **Complete and self-accepted; verified with fakes only.** No new AI call was added.

## What exists now

| Task | What it does | Where |
|---|---|---|
| T13 | Each found story has an opportunity score out of 100 from demand (35%), room among similar videos (25%), channel fit (20%) and your results in that genre (20%). A missing input is named and left out, and confidence says how much is backed. Best first | `intelligence/topics.py`, Grow |
| T14 | Per genre and per length: videos, views, share watched, subscribers per 1,000 views and cost; under 5 videos on YouTube reads "low" confidence | `intelligence/evidence.py`, Grow |
| T15 | The script check can name the weakest line of a risky scene and a replacement, shown with its time. **Use this line** swaps exactly that line, at no cost. Never on your own script, never by itself | review call's schema, `approvals.py`, `impact.js` |
| T16 | Each researched fact is labelled verified, interpretation, tradition, folklore or unverified, in the existing research call; the script writer receives the label | research schema, research step |
| T17 | Subscribers per 1,000 views, per video and per genre, counted in code; "not measured" when unknown | `intelligence/evidence.py`, Grow |
| T18 | The guides now say a video is made in parts above 15 minutes (they said 30); the layout in ARCHITECTURE matches the code | `docs/` |

## Verification

Full suite from fresh copies (four processes): 1093 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean.

10 protections were broken on purpose; the first run missed one (a line said twice), a test was added and all are caught. Browser, isolated copy: 11 of 11 at 1280 and 390 px; it found that the Grow page's story list did not show the score, which was fixed. Real data unchanged.

## Limits

- Verified with fakes. Whether Google fills the new fields well needs a paid run.
- The score's weights are judgement, not measured, and two inputs alone can give a high score at low confidence.
- Your history counts only videos linked to YouTube that the studio made.
- The research labels are the model's judgement, not a check.
- A rewrite replaces one line; a weak scene as a whole is still "Fix it", which is a paid rewrite.
