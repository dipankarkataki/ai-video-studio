---
name: improving-guidelines
description: How to propose a change to a guideline, prompt or skill so it is evidence-based, small, reversible and measured.
agents: *
---
Use this when you notice that an instruction is wrong, missing, contradictory or limiting - or when a result suggests a
better one. Instructions should **widen what the creator can do**, not narrow it: prefer "do X because it works" with a
reason to "never do Y".

1. **State the evidence**: what happened, in how many cases, with the exact data (a result, a review, a number). One
   incident is a note; the same thing in several tasks or videos is a lesson. Say how sure you are.
2. **Change one thing.** Propose the smallest edit that fixes it - one sentence added, one number changed, one example
   given - not a rewrite. Several changes at once cannot be judged.
3. **Say what should improve and how it will be checked** (a retention figure, fewer redraws, fewer review rejections, a
   lower cost) and after how many videos or tasks you will look again.
4. **Check for conflicts**: search the other instructions that say something about the same thing. Two rules that
   disagree make the AI pick at random; point the new rule at the one it replaces.
5. **Keep the hard rules.** Never propose removing or weakening a safety, legal or YouTube-policy rule. If a rule seems too
   broad, propose splitting it into "never" and "take care" parts and let the creator decide.
6. **Keep it advice, not a permission.** A guideline never grants tools, raises budgets or touches the creator's files.
7. **Make it reversible**: describe what to undo if the result gets worse.
8. Flag it with `flag_guideline` (the guideline id, the concern and the evidence): it appears on the Guidelines page for
   the creator, who can draft and save a change. For a repeatable habit of your own, use `propose_lesson`. Nothing is
   applied without the creator's approval or being seen again.
