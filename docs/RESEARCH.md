# Research notes: realistic pictures, characters, scripts, and how the studio can learn

2 Dec 2026. What was read, what it means for this studio, and what was done about it. Sources are mostly vendor and
practitioner pages; where a number comes from a summary and not the page itself, it says so. **Check any price on the
official pricing page before budgeting.**

## 1. Hyper-realistic pictures at low cost

| Finding | Source | What we did |
|---|---|---|
| Write the prompt like a photographer: shot type, subject, action, place, one real light, lens, textures. Describe the scene in sentences, not keywords. | [Google developers blog](https://developers.googleblog.com/en/how-to-prompt-gemini-2-5-flash-image-generation-for-the-best-results/), [image generation docs](https://ai.google.dev/gemini-api/docs/image-generation) | The storyboard planner now writes a photographer's brief (shot, light source, lens feel, textures) and uses "what is there" wording. |
| "Flawless", "perfect", "symmetrical" and "ultra-detailed" push pictures toward a plastic look; ask for real texture (pores, fabric weave, dust). Vendor advice, treat as a starting point to test. | [Skylum](https://blog.skylum.com/ai-portrait-prompts-for-art-ideas/), [Cloudinary](https://cloudinary.com/guides/image-generation/how-to-make-ai-images-look-real) | Added to the storyboard planner and the new `photoreal-pictures` skill. |
| Use positive descriptions, not "no X". | Google blog and docs | Same. The "no text in pictures" rule stays, because it is a fixed rule. |
| Newer image models draw at the model's default size; ours was enlarged to 1080p with a filter and then zoomed in by the editor, which softens it. A 2K picture shrunk to 1080p keeps real detail. | measured: every picture in the projects is a resized 1920×1080 | New setting **Picture detail**: standard, sharper for the opening scene only, or sharper for every picture. Default unchanged. If a model rejects the size, the normal size is used. |
| Price depends on the size: per the pricing page summary, a 2K picture costs about 50% more than a 1K one on the same model, and Batch is half price. | pricing page (summary, unverified) | The setting says "+50% on those pictures". Batch (Economy) already halves the price and now carries the size too. |
| Cheaper models exist: the pricing page summary lists a "flash-lite" image model and a newer model at about half the price of the one we use. | pricing page (summary, unverified) | **Not changed.** A different model changes the look of every picture. Test one picture side by side before switching (`GEMINI_IMAGE_MODEL`); the potential saving is large. |
| The image models accept up to 4 character pictures and up to 14 references in total. | image generation docs (summary) | References are capped at 4 character pictures (turnaround sheets first, then faces). |
| Thinking tokens are billed on the 3-series image models. | docs (summary) | Not changed; one more reason to get the picture right the first time. |

## 2. Character design
Silhouette, shape language, a fixed palette, distinctive features, a turnaround sheet and an expression sheet are the
standard tools; teams lock shape and proportion before expressions
([StudioBinder](https://www.studiobinder.com/blog/what-is-character-design/), [Clip Studio](https://www.clipstudio.net/how-to-draw/archives/164740),
[Creative Bloq](https://www.creativebloq.com/art/character-design/how-to-design-instantly-recognisable-characters-using-strong-silhouettes)).
- The script writer now describes characters with fixed facts only (age, build, face shape, skin, eyes, hair, one or two
  distinctive features, outfit with exact colours and materials, silhouette).
- The turnaround sheet prompt now asks for fixed proportions, a readable silhouette and clear distinctive features.
- The expression sheet and the sheet reuse across parts were already in place (earlier today).
- New `character-design` skill.

## 3. Script design
Every scene is a small story (a want, an obstacle, a change); show through action and the senses; stakes must be clear;
beat sheets are a map, not a template ([Save the Cat](https://savethecat.com/), [No Film School](https://nofilmschool.com/story-beats-every-great-screenplay),
[Craig Mazin notes](https://nofilmschool.com/2019/06/chernobyl-craig-mazin-how-to-write-movie)).
- The script writer now follows the scene rule and the "don't force a template" rule; the beat sheet stays as the map.
- New `screenwriting-craft` skill. Earlier today: cold open, open loops, spoken Hindi, no repeated openings.

## 4. How the studio can learn ("train" it without fine-tuning)
Good practice: a golden set of real examples, free checks before any AI judge, versioned instructions, one change at a
time, drift checks on a schedule, and production failures fed back into the examples. An AI judge is only a screen: it
prefers its own style and long answers, and its scores vary between runs
([DEV: golden sets and judges](https://dev.to/aiarch_wibo/how-to-evaluate-an-llm-agent-evals-golden-sets-and-llm-as-judge-1e2g),
[arXiv: evaluation-driven iteration](https://arxiv.org/html/2601.22025v2)). Automatic prompt optimisers such as
[GEPA](https://arxiv.org/abs/2507.19457) work by reflecting on failures and testing edits; they need an evaluation set
and many paid calls.

| Piece | Status |
|---|---|
| Versioned instructions with who/why/expected, stamped on every video | built earlier today (Guidelines) |
| Free script lint (greeting opening, digits, long sentences, repeats, scene length, stage directions) | **done**: `app/studio/quality.py`; shown on the script step with a fix button |
| Per-video quality numbers (pictures redrawn, issues, drafts, lint), compared by instruction version | **done**: shown on each Guidelines page |
| Self-audit: a concern is raised on an instruction when videos made under its newer version are clearly worse than under the one before (3 videos each at least, wording says it is a hint) | **done**: `guidelines.audit()`, run by the Doctor for free |
| Real failures kept as examples | **done**: `workspace/evals/script-failures.jsonl` (capped) |
| Doctor check of the instructions | **done** |
| Draft a change from a concern (one AI call, on click) | built earlier today |
| An AI judge and automatic prompt optimisation (GEPA, DSPy) | **not built**: they spend AI calls on every trial and need a human-checked set of examples first. The pieces above collect that set; the optimiser can be added when there are enough failures kept. |

## 5. What others do (summary)
Faceless channels and AI-drama pipelines lock a reference set per character, keep scenes to one or two characters, and
check every picture; the "AI slop" policy risk is real, so variation across videos matters (the variation guard covers it).
See [REMOTE_ACCESS_PLAN.md](REMOTE_ACCESS_PLAN.md) for the paused remote-access work.

## 6. AI videos made for posting online (2 Dec 2026)

What was read: a quality-check checklist for AI video ([Magic Hour](https://magichour.ai/blog/ai-video-quality-assurance-checklist)),
a story-and-character guide ([Genra on DEV](https://dev.to/genra_ai/how-to-create-ai-animated-stories-complete-guide-to-ai-storytelling-videos-in-2026-i1j);
vendor article), and YouTube's own pages ([disclosing GenAI content](https://support.google.com/youtube/answer/14328491),
[monetization policies](https://support.google.com/youtube/answer/1311392)). Two other pages could not be read (one 404, one
403) and a checklist behind a sign-up form was not read. Almost all production advice is from vendors; the YouTube pages are
the firm part.

| What the sources say | What the studio already did | Gap | Done |
|---|---|---|---|
| Freeze the brief; split hard requirements from preferences; approve in order (story, identity, motion, text, sound, delivery) | Content rules, checks and an approval step at every stage | The order and the accept / fix-once / reject rule were not written down for the agents | New skill `accept-or-reject` |
| Settle still pictures before motion; storyboard as quality control | Pictures are inspected and approved before the video is made; one automatic redraw | none | - |
| Identity must hold at start, middle and end; hands, text, clothing are where AI breaks | Picture inspector, character sheets, same-person check | none | - |
| Fewer characters for short videos (1-2 for a minute, 2-3 for 3-5 min, 3-5 for 8-15 min); extra characters are the main cause of drift | Nothing | **Gap** | Advisor tip when the cast is larger than the length suits |
| Loudness near YouTube's playback level; audible at the start; check the finished file | Clipping, narration level, black and frozen frames | Overall loudness and a silent start were not checked | Two new free checks (measured on two finished videos: -15 LUFS, both pass) |
| Disclose realistic AI content; exempt: clearly unreal content and small edits; disclosing does not cost reach | Every upload declares altered/synthetic; a line in the publish notes | none (the default is the safe one) | Written into skill `youtube-ai-rules` |
| Not paid: template-like, repetitive, same-situation-same-outcome, stitched clips with no arc, AI "experts" | Variation guard compares each script with the channel's last 8 | The review did not look for a missing arc, the same situation repeated, or an AI expert persona | Added to the existing script review (no extra call); skill `youtube-ai-rules` |
| Log tools, versions, settings, rejected attempts | Guideline versions and every paid call are kept | Which models made a video was not kept | `made_with` is stored on every new video |
| Good news should be visible | Only failures were shown | - | "All quality checks passed" with a final watch-once reminder |
| Use your own channel's retention as the baseline; no universal number | Report card measures predictions against real results | none | - |

Not done, on purpose: AI-video generation settings (out of scope for now), a vision-model check of every picture beyond the
existing inspector (paid calls), and automatic audio fade checks (both finished videos end with the outro clip at normal
level, so such a check would only raise false alarms).
