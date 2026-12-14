# BHIM M6: planning, other channels and the advisor

14 December 2026. Tasks T30 to T32, under the owner's directive of the same day. **Complete and self-accepted; verified with a fake YouTube and a fake AI only.**

## What exists now

| Task | What it does | Where |
|---|---|---|
| T30 | A content calendar you edit on Grow. Choosing its studio video sets the status (making, ready, published); a past date reads late. **Suggest from found stories** plans the best-scoring stories a week apart, with no AI call | `intelligence/planner.py` |
| T31 | Each watched channel's public subscribers, videos and uploads, with the change over up to 28 days. Asked at most every 12 hours, about 3 quota units a channel; one channel that fails doesn't lose the others | `studio/youtube.py` |
| T32 | **Ask about your channel**: records are found by search and by how they are linked (video, genre, lesson), then one AI call, only when you ask. A point that cites nothing, or a record it was not given, is not shown. With nothing stored there is no call | `intelligence/graph.py`, `intelligence/advisor.py` |

## Verification

Full suite from fresh copies (four processes): 1128 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean.

13 protections were broken on purpose; the first run missed one (a renamed story suggested again), a test was added and all are caught; a harmless change passes. Browser, isolated copy: 11 of 11 at 1280 and 1440 px with the BHIM panel open and at 390 px. Real data unchanged.

## Limits

- The advisor has never run on the real model. A citation shows the record exists and was given, not that it supports the point; read the record.
- A follow-up question carries only the previous question, not the answer. The thread is not saved.
- The graph has few kinds of link and is rebuilt on every question; fine for this size.
- Other channels' figures begin with the first sync after this change; there is no history before it.
