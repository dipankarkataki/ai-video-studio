# BHIM M2: shared context, records and evaluation

14 December 2026. Tasks T07 to T12 of [the implementation roadmap](BHIM_IMPLEMENTATION_ROADMAP.md), under the owner's directive of the same day. **Complete and self-accepted; verified with fakes only.**

## What exists now

| Task | What it does | Where |
|---|---|---|
| T08 | Every instruction sent for a structured answer is in the Guidelines catalogue, with an id and a version. 25 built-in prompts were moved, byte for byte the same; the catalogue now holds 48 | `studio/guidelines.py`, `tests/snapshots/prompts.json` |
| T07 | Each paid call's ledger line also records: instructions and versions, context sources, sizes, a fingerprint of the input and of the answer. No text is stored | `core/trace.py`, `core/costs.py`; `GET /api/projects/{slug}/ai-runs`; migration `004_execution.sql` |
| T09 | The review's prediction is kept per video and frozen when the video is uploaded or linked to YouTube; comparisons use the kept one | `intelligence/predictions.py`; migration `005_predictions.sql` |
| T10 | One builder for what an AI step is told about the channel and video, within 12,000 characters, naming its sources, reading only that channel | `intelligence/context.py` |
| T11 | Each BHIM agent gets the part that fits its work, at most 3,000 characters, for the channel of the chat's video | `intelligence/context.py`, `bhim/orchestrator.py` |
| T12 | Every structured answer is checked against the schema asked for; a fixed set of research, review, title and analysis cases | `ai/shape.py`, `intelligence/evaluate.py`, `tests/eval/`, `scripts/eval.py` |

## Changes you might notice

- With recent results for a channel, the script writer and others are now also told how its last three videos did. Without them, the text is exactly what it was.
- An answer with a wrong type, or missing a required top-level part, now stops the step with a clear message instead of being used.
- The post-mortem and report card compare with the prediction kept at publication.
- A new "performance" section can make prompts slightly longer, so a little dearer.

## Database

Two additive migrations. Everything works with the database off; the files are the record. The migrations have not been run against a real database.

## Verification

Full suite from fresh copies (four processes): 1074 passed, no failures or skips, no outside network calls; `ruff` and JavaScript syntax clean.

17 protections were broken on purpose; the first run missed one (context sources carrying into the next call), a test was added and all are caught. Browser, isolated copy: the Guidelines page lists the new instructions at 1280 and 390 px, 4 of 4 checks. Real projects, database, backups, memory and paid media unchanged.

## Limits

- Nothing was sent to Google. The evaluation answers are **written by hand**, not recorded: they prove the checks work, not that Google's answers pass them. `python scripts/eval.py --live --yes` would tell, and costs money.
- Paid video requests (Veo) do not carry the execution record; their asset records hold prompt and model.
- The shape check is deliberately lenient below the top level.
- Agents' own free-form model calls are not part of the Guidelines catalogue beyond their role instructions.
