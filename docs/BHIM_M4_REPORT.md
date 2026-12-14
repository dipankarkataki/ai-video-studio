# BHIM M4: YouTube figures, autopsy, command centre and packaging

14 December 2026. Tasks T19 to T25, under the owner's directive of the same day. **Complete and self-accepted; verified with a fake YouTube and a fake picture model only.** No new AI call was added.

## What exists now

| Task | What it does | Where |
|---|---|---|
| T19 | Subscribers lost, each video's traffic sources and its views from subscribed and unsubscribed people, each with a definition. A report YouTube refuses is left out and listed under problems | `studio/youtube.py`, migration `006_youtube_more.sql` |
| T20 | A repeat sync asks for nothing it already has (3 days; videos older than 90 days once), and a passing YouTube failure (429, 5xx) is asked again twice | `studio/youtube.py` |
| T21 | **Autopsy** on any video in Grow: each figure with your median of the other videos of its kind, at least 3; scene drops and the publish-time prediction when the video is linked | `intelligence/autopsy.py` |
| T22 | The Monitor's top line: age of YouTube's figures, last 28 days, what is waiting to be uploaded | `studio/monitor.py` |
| T23 | Three thumbnail concepts and the figures at each title or thumbnail change. A concept is drawn only on your click, after a confirmation saying it is paid; the picture it replaces is kept | `intelligence/packaging.py`, Publish tab |
| T24 | Next videos in the series, a spoken ending line and moments for Shorts, in the existing publishing-kit call | `ai/llm.py`, Publish tab |
| T25 | Six points of YouTube's own guidance with source page and day read; marked due after 90 days | `intelligence/knowledge.py`, Guidelines |

## Verification

Full suite from fresh copies (four processes): 1105 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean.

17 protections were broken on purpose and all are caught; a harmless change passes. Browser, isolated copy: 13 of 13 at 1280 px with the BHIM panel closed and open and at 390 px. Real data unchanged.

## Found while building

- A thumbnail change was not recorded in the history because the file keeps its name; versions are now told apart by content.

## Differences from YouTube's pages, not changed

- YouTube recommends 3840×2160 thumbnails; the studio makes 1280×720.
- Clearly unrealistic AI content is listed as not needing the "altered content" disclosure; the studio says to mark Yes.

## Limits

- Never run against the real YouTube API. Migrations 001 to 006 and the ingest were run twice on a throwaway Postgres 18, not on your database.
- The history records what YouTube showed at that moment. It is not a controlled A/B test.
- The autopsy says how a video differs from your usual, not why.
- The guidance is read by hand; the studio never refreshes it.
