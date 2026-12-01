---
name: self-review-before-finish
description: A checklist to run on your own work before you call finish, so BHIM's review accepts it the first time.
agents: *
---
Run this before `finish`. Each item is a reason BHIM's review sends work back.

1. **Re-read the brief.** Objective, instructions, expected output and quality requirements: tick each one off. If the
   brief asks for a format, size, language or length, check that exact thing - do not assume.
2. **Open what you made.** Every file you list must have been created by a tool in this task. Use `inspect_file` on
   each one and read the result; an empty, tiny or unreadable file is a failure, not a deliverable.
3. **Check the facts you stated.** Anything that is a number, name, date or quote must come from a tool result or a
   source you read. If you could not verify it, say so in `limitations` instead of stating it as fact.
4. **Say what you did not do.** If part of the task was skipped, shortened or approximated, put it in `limitations`.
   An honest partial result is accepted; a claimed-complete result that is not, is sent back.
5. **Keep the answer short.** `summary` is 1-4 sentences. Long text goes in a file; `output_text` holds an excerpt.
