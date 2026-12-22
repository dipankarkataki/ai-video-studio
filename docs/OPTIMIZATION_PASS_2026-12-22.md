# Optimization pass (22 December 2026)

Based on the external audit "AI Video Studio — Comprehensive Audit & Optimization Plan" (commit `19229e7`). The owner
authorized applying it on 22 December 2026. Every finding was checked against the code first. Where a finding claimed a
speed-up, it was measured before any change. The work is not committed.

## 1. Objective and scope

The goal was to apply the audit's 27 findings, after checking each against the code. This was out of scope:

- no paid calls;
- no production data changed;
- no change to the Master Engineering roadmap.

## 2. What was done, finding by finding

| # | Finding | Result |
|---|---|---|
| 1 | `requirements.lock` out of sync | **Done.** Regenerated as the exact dependency closure of `requirements.txt`: psycopg, psycopg-binary and psycopg-pool added; 14 unused packages removed. All other versions unchanged. A fresh venv installs it with no broken requirements. The BHIM packages stay in `requirements-bhim.txt`. |
| 2 | Misplaced `@asynccontextmanager` | **Done** (`app/main.py`). |
| 3 | File handles leaked by ZIP downloads | **Done.** The file handle is closed, and the temporary file is removed if writing the ZIP fails. The log handle in `scripts/test.py` is closed too. |
| 4 | `_touch()` race could re-enable a revoked device | **Done.** It now runs under the lock. A test reproduces the interleaving. |
| 5 | Gemini client singletons not thread-safe | **Done.** Double-checked lock. A test with 8 threads gets one client. |
| 6 | `preexec_fn` in the BHIM sandbox | **Done.** Limits are set inside the sandboxed process by a `-c` launcher that runs the script with `runpy`. Hard limit = soft limit, so the script cannot raise them. Line numbers and `from __future__` imports are unchanged. |
| 7 | Sticky database flag | **Done.** A database found down is looked for again every 60 s, under a lock. |
| 8 | Serial shot rendering | **Done.** Shots are planned in order (camera moves still alternate as before), rendered `RENDER_WORKERS` at a time, then scenes are built side by side. Dissolve chains are built in order. Workers run in a copy of the job's context: project, vertical/horizontal, Stop. |
| 9 | Repeated full-quality encodes | **Done, with a different setting than the audit proposed.** Intermediate files use **veryfast / CRF 14**. The audit's ultrafast / CRF 14 made 10× larger files. Measured over four encodes: half the encode time, and final SSIM 0.9801 vs 0.9800 today. Final output is still medium / CRF 18. |
| 9b | VideoToolbox | **Not added.** Measured slower here (0.9 s vs 0.6 s per clip) and lower quality. |
| 10 | No reuse of rendered clips | **Done.** `ffmpeg._render()` skips a render when the command and the inputs (size and time) are unchanged. The key file is written only after a successful render. |
| 11 | 1.5× oversizing for Ken Burns moves | **Rejected after measuring.** No faster on this Mac (1.2 s both). Lower quality (SSIM 0.972 vs 0.984) and more jitter. |
| 12 | Separate music and master passes | **Done.** Levelling is added to the music mix's filter graph. The old and new previews both measure −15.7 LUFS. |
| 13 | FFmpeg ignores Stop and can hang | **Done.** Stop ends it within 0.25 s. It is also ended after 3 hours. A step that was already stopped before it began still runs, so clean-up keeps working. |
| 14 | Project listing and save | **Done in part.** The listing caches summaries per file. `save()` takes the project lock and uses unique temporary names. **Rejected:** debouncing PROGRESS.md. It renders in 0.3 ms, and a debounce can leave it stale. |
| 15 | Spend ledger re-parsed on every call | **Done.** Only lines appended since the last read are parsed. The ledger is parsed in full again if earlier bytes changed. Callers get copies. 15 ms → 1.1 ms. Limits and holds are unchanged. |
| 16 | 53 separate files, all re-checked | **Done.** `/` serves two bundles named by a content hash, cached as `immutable` and gzipped (JS 554 KB → 165 KB). index.html still lists the separate files and still works on its own (`/static/index.html`). |
| 17 | MutationObserver on every DOM change | **Done.** Runs only at phone widths, only when a table part was added, once per burst. Checked in Chrome: 6 of 6 cells labelled at 390 px, none at 1440 px. |
| 18 | Polling in hidden tabs | **Done.** `everyVisible()` in core.js. BHIM polling pauses while the tab is hidden. |
| 19 | Device lookups on every request | **Done.** sw.js keeps the device in memory: never "no device", dropped on a 401 or a page message, re-read every 60 s. The server caches the device list per file version and parsed keys per key. |
| 20 | Reference images re-encoded per shot | **Done.** Cached by path, time, size and inode. `Image.open` is closed. |
| 21 | Gemini context caching, retry backoff | **Backoff done.** Retry-After and RetryInfo are honoured (capped at 120 s). Busy errors (429, 503) wait 8 s and double, as before. Dropped connections and 500/502/504 wait 2 s and double. **Explicit context caching not done:** it is a new paid operation (cache storage), which needs your approval. The ledger shows the large models already get 47–72% of their input from the automatic cache. |
| 22 | No connection pool | **Done.** `psycopg_pool`, 1–4 connections, each checked before use. Against the real database, one read-only `SELECT 1` takes 0.9 ms vs 5.6 ms. |
| 23 | Duplicate startup probes | **Done.** settings.json is read once. FFmpeg's filter list is asked once per binary. |
| 24 | Six `BaseHTTPMiddleware` layers | **Done.** All are plain ASGI classes, in the same order. `RemoteGuard` replays the signed body to the app. Timings are taken when the answer starts, as before. |
| 25 | CI | **Done.** Lint is its own job. The test speed-up the audit asked for was already in `tests/conftest.py`. |
| 26 | Split the large modules | **Not done; proposed as its own milestone.** Tests fake AI functions by module name, so a split risks letting real calls through untested. There is no user-facing gain. |
| 27 | `innerHTML` hygiene | **Done in part.** Added an `html\`\`` helper that escapes by default, plus `raw()`. A ratchet test stops the count of unescaped values (2,306 in 45 files, most of them numbers or HTML from other helpers) from growing. The existing 183 sites were not rewritten. |

Also fixed: a test-isolation bug in `tests/test_pe41.py`. Its child process wrote fake run records into the real
`workspace/tracking/spool.jsonl` on every full test run (see the blocker below).

## 3. Files

New files:

- `app/core/asgi.py`
- `app/core/ui_bundle.py`
- `tests/test_optimizations.py` (29 tests)
- `tests/test_html_escaping.py`
- `tests/html_unescaped_baseline.json`

Changed:

- **Back end:** main.py, config.py, costs.py, logs.py, metrics.py, remote.py, security.py, db/__init__.py
- **AI and sandbox:** gemini.py, bhim/sandbox.py
- **API:** api/files.py, api/bhim.py
- **Media pipeline:** media/ffmpeg.py, media/titlecard.py, pipeline/assemble.py, studio/storage.py
- **Front end:** sw.js, js/core.js, js/shell.js, js/assistant.js, js/remote.js
- **Dependencies and CI:** requirements*, ci.yml, .env.example, scripts/test.py
- **Docs:** docs/ARCHITECTURE.md
- **Tests:** conftest.py, test_takes.py, test_remote.py, test_pe41.py

The edits already in the tree before this work (llm.py, talking.py, cinema.py and the others in the starting
`git status`) were left as they were.

## 4–6. Tests and verification

- **Full suite** (4 shards, a clean run with no edits during it): 1,341 passed, 2 failed. Afterwards, `test_takes`
  was fixed (the reviewed-calls list) and passes. `test_prompts[script.reviewer]` already failed before this work,
  because of the uncommitted change in `app/ai/llm.py`, which this work did not touch.
- **Baseline before any change** (quick run): `test_prompts[script.reviewer]` failed, plus three `test_talking`
  tests. The `test_talking` tests pass in the shard runs.
- **Lint:** `ruff check app tests scripts` passes.
- **Real assembly**: an isolated copy of the project "2005-7-part-1" (19 scenes, 42 shots, 8 minutes), as a free
  preview with no API key:

  | Run | Old code | New code |
  |---|---|---|
  | First | 353 s | 248 s (other tests were running at the same time) |
  | Re-assembly | 343 s | 210 s |

  The remaining time is mostly the final subtitle burn (93 s, the full-quality encode) and the audio passes. The
  audit's 3–5× estimate left those out.
- **Old vs new output:** same length (486.5 s), same loudness (−15.7 LUFS), SSIM 0.987 between them. The new file is
  15% larger, because the CRF 14 intermediates keep more of the film grain.
- **Browser (headless Chrome, isolated copy on its own port, empty workspace):**
  - The page renders at 1440 px and 390 px.
  - No JavaScript errors were reported.
  - Only the two bundles are requested.
  - The bundle is rebuilt when a file changes.
  - Table labels behave as intended.
- **Not tested in a browser:** sw.js device caching, which needs a paired device over TLS. Its syntax is checked, and
  the server-side signing is still covered by `test_remote.py`.

## 7. Data preservation and security

- No paid call was made: AI calls were blocked (no API key) in every run.
- No file under `projects/` was changed.
- The only workspace writes were the 78 test rows above. Your running studio (port 8000) wrote its usual
  doctor, metrics and agent-task files.
- The database was used only for a read-only `SELECT 1`.
- Security behaviour is unchanged and covered by tests:
  - remote request signing, the Host check and the cross-site check;
  - the audit log;
  - sandbox limits (now also proven to be impossible to raise).

## 8. Limitations and open points

- **Blocker, your decision:** `workspace/tracking/spool.jsonl` now holds 78 fake run records for project "v". They
  come from three test runs today, all before the test fix. The studio imports this spool into the database at its
  next start. **Recommendation:** remove the file (or move it out of the way) before restarting the studio.
- On a phone-width screen the chat box is wider than the screen. This was already the case before these changes.
- The quality numbers come from two stills plus one 8-minute project. Other footage may differ slightly.

## 9. Acceptance checklist

- [x] Every finding checked against the code and, where it claimed speed, measured
- [x] Each change has tests; the full suite and lint pass (the one remaining failure was already there)
- [x] Browser checked; old and new output compared on a real project copy
- [x] Production data unchanged, except the 78 test rows reported above; no paid calls
- [x] Documentation updated (this report, ARCHITECTURE.md, .env.example)
- [ ] Explicit Gemini context caching: needs approval (a paid operation)
- [ ] Module splits (#26): proposed as a separate milestone

## 10. Git

Nothing committed or pushed: that needs your approval.

## 11. Recommended next step

- Remove the 78 test rows from the spool, then restart the studio.
- Then commit this work separately from the edits that were already in the tree.
