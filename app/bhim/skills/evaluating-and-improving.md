---
name: evaluating-and-improving
description: How to judge whether an instruction change really helped - golden examples, free checks first, human review, one change at a time.
agents: *
---
Without measurement, "improving" a prompt is guessing. Use this order:

1. **Free checks first.** Plain text checks (a greeting opening, digits in speech, very long sentences) and counts (pictures
   redrawn, issues raised, drafts needed) cost nothing and never get tired. Use them before any AI judge.
2. **Keep real failures.** When something goes wrong in a real video, keep the example. A set of real failures is the best test
   for the next version of an instruction: it must not repeat them.
3. **One change at a time**, with the version recorded, so a difference can be tied to it. Compare videos made under the
   new version with those made under the one before, and say how many there are on each side. Three or fewer can only
   suggest a difference.
4. **An AI judge is a screen, not a verdict.** It prefers long answers, its own style, and gives different scores on different
   runs. If you must use one, use a different model than the one being judged, score several times, and check a few by hand.
5. **Never judge only on what you wrote the instruction for.** A change that fixes one mistake can create another; compare
   the other numbers too.
6. **Prefer small examples to long rules.** One right and one wrong example in an instruction usually does more than a paragraph.
7. **Decide what "better" means before looking**: fewer redraws, fewer review issues, higher watch time. Then look.
8. Report the numbers and the number of videos. Do not report a pattern you did not count.
