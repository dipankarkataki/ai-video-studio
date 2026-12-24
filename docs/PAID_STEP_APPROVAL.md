# Your approval for every paid step the studio starts by itself

When the studio works by itself (a commissioned draft, a video's Autopilot, automatic resume after a restart or sleep,
a horizon post-mortem, background refreshes), it may only pay for a step you approved for that video. This includes
videos you created yourself, and paid video requests. Free work still runs by itself.

## What happens

1. Before every such paid call, `costs.reserve()` and `costs.open_request()` call `autonomy.guard_spend()`, which now also calls
   `paid_steps.check()`. The call is identified by its video and its step (`research`, `script`, `voice`, `images`,
   `horizon post-mortem`, ...).
2. If you have not approved that step for that video, or the call would pass the amount you approved for it, the call
   is refused before anything is sent or written to the ledger. The job is paused with the message
   "Waiting for your approval", and the video shows a card at the top of its Overview tab.
3. On the card you enter the most that step may cost for this video and press **Approve and continue**. The work goes
   on from its checkpoint, still as the studio's own work, so the amount you approved is enforced. The next different paid
   step asks again.
4. Paid work of this kind that belongs to no video is refused: there is nothing you could have approved. So the
   background growth sync only syncs YouTube (start the analysis and the demand map on the Grow page), an auto-resumed
   BHIM chat with no video stops before paying, and the weekly voice refresh rates new voices by rules until you
   refresh the voices yourself.

## Rules

- Only your own confirmed click approves. Automatic work, the autopilot and BHIM agents get "Only you can approve
  spending" (HTTP 403 through the API).
- An approval is per video and per step, with a total amount. Spent, held and uncertain calls of that step all count.
- Taking an approval back: `POST /api/projects/{slug}/paid-steps` with `max_usd: null`. The step waits again.
- An approval does not expire. It ends when its amount is used up or you take it back.
- A video waiting for your approval keeps its place in "simultaneous commissions", so the studio does not start new
  videos behind it.
- Everything else still applies on top: for autonomy's own work the autonomy switch, the daily and monthly unattended
  ceilings and the provider cool-down, and (when "Stop at the budget" is on) the per-video ceiling, job limit and monthly budget.
- Work you start yourself (your own clicks) is not asked a second time; its existing confirmations are unchanged.

## API

- `GET /api/projects/{slug}/paid-steps` - the waiting step (with a suggested amount) and the approved steps.
- `POST /api/projects/{slug}/paid-steps` - `{step, max_usd, confirm: true, resume}`.
- `GET /api/projects/{slug}` includes `paid_steps.waiting` for commissioned videos and any video with a waiting step.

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
