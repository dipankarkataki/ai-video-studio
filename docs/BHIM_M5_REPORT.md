# BHIM M5: learning from outcomes

14 December 2026. Tasks T26 to T29, under the owner's directive of the same day. **Complete and self-accepted; verified with fakes only.** No AI call is made unless you click **Test** on a proposal.

## What exists now

| Task | What it does | Where |
|---|---|---|
| T26 | Predicted against measured share watched, with the number of videos. From 10 videos, a correction (your usual miss) is shown beside new predictions, only if it would have done better on each video left out. A miss of 5 points or more is raised as a concern about the reviewer's instruction | `intelligence/calibration.py`, Grow, script step |
| T27 | **Keep as a proposal** stores a changed instruction without using it. **Test** asks the fixed evaluation question with both texts and lists what each answer got wrong (two paid calls, after a confirmation). Only **Approve** saves it; a hard rule still needs its extra confirmation; a proposal written for an older text is refused | `intelligence/amendments.py`, Guidelines |
| T28 | Search over YouTube guidance, channel lessons, repeated mistakes and your videos, each with its source. Postgres full-text when the database is on, the same in code otherwise. No new table | `intelligence/retrieval.py`, `/api/knowledge/search` |
| T29 | Ranking of genres and lengths. **Off until 100 linked videos**, and then only if it misses at least 10% less than "your usual figure" on your newest fifth | `intelligence/models.py`, Grow |

## Verification

Full suite from fresh copies (four processes): 1118 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean.

14 protections were broken on purpose; the first run missed one (testing the model on what it had learned from), the test was rewritten and all are caught. Browser, isolated copy: 14 of 14 at 1280 and 1440 px with the BHIM panel open and at 390 px. Real data unchanged.

On the hand-written search questions (10 questions, 11 documents) the wanted item is in the first three 10 times, both in code and on a throwaway Postgres 18; taking the first three stored items finds 3 or fewer.

## Limits

- Three instructions have a test question (research, script review, titles). One answer each is weak evidence; the others you judge yourself.
- The search measure is small and written by hand. It shows the search works, not how good it is on real questions.
- The T29 model has only seen made-up figures. With your data it is off.
- The correction is a single shift for the channel; per-genre misses are listed but not applied.
- Real AI answers to the test questions have never been run.
