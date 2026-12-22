# New picture style: Cinematic Semi-Realistic (22 December 2026)

The owner authorized this on 22 December 2026, following their written specification. Nothing is committed.

## 1. Audit: how picture styles work today

- **Defined in one place.** `app/studio/art_styles.py` holds `STYLES`, which maps each id to three things: the name
  shown, the one-line description and the look text given to the picture model. The same file holds `BEST`, the genre
  recommendations.
- **Chosen in two places:**
  - when a video is created (`NewProject.art_style`, via `art_styles.known()`);
  - later, with `POST /api/projects/{slug}/art-style` (`art_styles.apply()`).

  The interface shows the choice as cards (`styleCards` and `askPictureStyle` in `static/js/new-video.js`) built from
  `/api/system`. The Details tab shows the style's name (`static/js/tabs.js`).
- **Saved** as `settings.art_style` in `project.json`. "" means Auto, the genre's own look.
- **Reaching every step:** the chosen look becomes `script.style_bible`, the one style text every step reads.

  | Step | Where it reads the style |
  |---|---|
  | Script writer (told in the call it already makes) | `pipeline/script.py` |
  | Shot planner, which writes the picture and motion prompts | `llm.plan_shots` |
  | Character turnaround and expression sheets | `images.SHEET_PROMPT`, `FACE_PROMPT` |
  | Every shot picture | `images._shot_prompt` |
  | Scene plan | `images.write_scene_plan` |
  | Thumbnails | `pipeline/publish.py` |
  | Later parts and episodes | `series.py`, `episodes.py` |

  Video clips are animated from the approved picture, using the planner's motion prompt.
- **Character identity is already kept apart from the style.** Each character's description, sheet and expression
  sheet are their own fields. A change of style only changes `style_bible`.
- **Filmed or drawn:** `cinema.DRAWN` lists the drawn styles. Every other style gets the film grade and the
  photographic picture line.

## 2. What changed

| File | Change |
|---|---|
| `app/studio/art_styles.py` | The new `STYLES` entry: id `cinematic_semi_realistic`, name, description and the specified base prompt, which includes the "Avoid..." part. It is added last to the `BEST` lists of devotional, history, mystery, fantasy, motivational and drama. |
| `tests/test_semi_realistic_style.py` | 16 new tests (below). |

Nothing else needed to change. The style reaches every step through `style_bible`, and the interface lists whatever
`/api/system` returns. It is not in `cinema.DRAWN`, so it is treated as filmed, the same as Realistic.

**Mapping the specified genres to the studio's genres:**

| Specified genre | Studio genre |
|---|---|
| Mythological, spiritual, folklore | devotional |
| Indian historical drama | history |
| Historical mysteries | mystery |
| Fantasy drama | fantasy |
| Motivational | motivational |
| Emotional drama | drama |

The studio has no separate folklore or action genre. The style can still be chosen for any genre.

No database change, no new dependency, no new subsystem, and no change to the other nine styles or to any saved
project.

## 3. Tests (all fake providers; no paid call)

The new file covers:
- registration;
- the stable id;
- the exact text;
- the "avoid" list;
- the style text living in one file only;
- treatment as filmed, not drawn;
- the nine styles unchanged;
- each genre's earlier recommendations still first and in order;
- the style listed in `/api/system`;
- the writer being told the style, once;
- the choice surviving a rewrite;
- choosing it later, and Auto restoring the old look;
- saved projects not being rewritten;
- character sheet and expression sheet prompts: style once, plus the character's exact description;
- a change of style leaving the characters untouched;
- the shot planner receiving the style;
- every shot in every scene: style once, plus the character and the film picture line;
- redrawing one shot: style kept, other shots unchanged.

Results:
- **New tests:** 16 passed.
- **Related files:** art_styles, cinema, quality_upgrades, html_escaping, structure, orientation, series and
  library_reuse all pass.
- **Full suite (4 parts):** 1,358 passed, 1 failed. The failure, `test_prompts[script.reviewer]`, was there before
  this work. It comes from the earlier uncommitted edit to `app/ai/llm.py`.
- **Lint:** `ruff check app tests` passes.

## 4. Limitations

- **No example picture yet.** The card shows "No example yet". Making one is a paid picture (about $0.085) and needs
  approval. Once one is approved, saving it as `static/img/styles/cinematic_semi_realistic.jpg` shows it on the card.
- **The style is one text, not separate settings.** The specification's separate lighting, camera and colour settings
  are not added, because the studio has no structured style settings. The base prompt already carries those qualities.
  The genre's camera language and each shot's own instructions still apply on top of it.
- **Character views:** the turnaround sheet shows front, three-quarter, profile and back, plus an expression sheet.
  The specification also lists a separate full-body rear view and portrait plates. Those would be extra paid pictures
  for every character, so they are not added.
- **Not checked in a browser this time.** The interface code is unchanged, and the data it is built from is tested.
  The running studio shows the new style after a restart.
- **Picture quality has not been judged yet.** That needs one paid test picture.
