# Your approval for every paid step of unattended work

When the studio makes a video by itself (a commissioned draft, its automatic follow-ups after a restart, a horizon
post-mortem), it may only pay for a step you approved for that video. Free work still runs by itself.

## What happens

1. Before every paid call of unattended work, `costs.reserve()` calls `autonomy.guard_spend()`, which now also calls
   `paid_steps.check()`. The call is identified by its video and its step (`research`, `script`, `voice`, `images`,
   `horizon post-mortem`, ...).
2. If you have not approved that step for that video, or the call would pass the amount you approved for it, the call
   is refused before anything is sent or written to the ledger. The job is paused with the message
   "Waiting for your approval", and the video shows a card at the top of its Overview tab.
3. On the card you enter the most that step may cost for this video and press **Approve and continue**. The work goes
   on from its checkpoint, still as unattended work, so the amount you approved is enforced. The next different paid
   step asks again.
4. Unattended paid work that belongs to no video is refused: there is nothing you could have approved.

## Rules

- Only your own confirmed click approves. Automatic work, the autopilot and BHIM agents get "Only you can approve
  spending" (HTTP 403 through the API).
- An approval is per video and per step, with a total amount. Spent, held and uncertain calls of that step all count.
- Taking an approval back: `POST /api/projects/{slug}/paid-steps` with `max_usd: null`. The step waits again.
- An approval does not expire. It ends when its amount is used up or you take it back.
- A video waiting for your approval keeps its place in "simultaneous commissions", so the studio does not start new
  videos behind it.
- Everything else still applies on top: the autonomy switch, the daily and monthly unattended ceilings, the provider
  cool-down, and (when "Stop at the budget" is on) the per-video ceiling, job limit and monthly budget.
- Work you start yourself (your own clicks) is not asked a second time; its existing confirmations are unchanged.

## API

- `GET /api/projects/{slug}/paid-steps` - the waiting step (with a suggested amount) and the approved steps.
- `POST /api/projects/{slug}/paid-steps` - `{step, max_usd, confirm: true, resume}`.
- `GET /api/projects/{slug}` includes `paid_steps.waiting` for videos the studio made by itself.

## Stored

`project.json`: `approvals.paid_steps[step] = {max_usd, at, by}` and `approvals.paid_wait = {step, need, counted, at}`.

## Tested / not tested

Tested with faked providers in `tests/test_paid_steps.py`: refusal before dispatch, approval, amount limit, taking
back, who may approve, concurrent calls, the unattended ceilings, job pause and resume, commissioning capacity, API.
Not tested: the Overview card in a browser, and any live Gemini call.

## Known limit

A step that was stopped half-way starts again from its own beginning after your approval, like every paused step in
the studio. If the amount ran out in the middle of a step (rather than before it), work that step had already paid
for can be paid for again. Approving the suggested amount, which leaves room for the whole step, avoids the pause.
