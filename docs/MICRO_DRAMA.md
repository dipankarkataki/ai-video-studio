# Micro-drama mode

A micro-drama is a vertical show watched on a phone: about a minute an episode, spoken by its characters, ending on a
cliffhanger, one episode after another. Choose **Format → Micro-drama** on the New video page (API: `format:
"micro_drama"`). Everything runs on the Gemini models the studio already uses; no other provider is added.

| Step | Model setting |
|---|---|
| Script, story check, show notes | `GEMINI_TEXT_MODEL` |
| Character sheets, shot pictures (the storyboard) | `GEMINI_IMAGE_MODEL` |
| Talking shots (image to video with the spoken line) | `VEO_MODEL` - must be a `gemini-omni…` model for lip-synced lines |
| Studio voice | `GEMINI_TTS_MODEL` |

## What the format sets

- Vertical 9:16, no narrator, shot like a film, 1 minute unless you give a length, captions burned in.
- The writer is told: 4-6 second moments, one action and at most one line each, a hook in the first 3 seconds, a
  cliffhanger last, at most 4 characters and 2 places, one signature detail per character.

## The five story rules

Question first · Make us care · The viewer knows more · Every beat turns · Pay off, then reopen.

The script check that already runs fills a beat table (time, what happens, open question, who we hope for, what the
viewer knows, before → after, but/therefore) and marks each rule passed or failed. It is the same AI call, not a new
one. The card sits above the script.

- With you at the desk a failed rule is advice: you may still approve the script.
- An unattended release (Autonomy) is refused while any rule fails, or while the current draft has no check.

## Storyboard before video

The Images step shows every shot on one page: picture, seconds, camera, action, line, and anything the Picture
Inspector found. Redraw the wrong ones, then **Approve storyboard**. Until then the studio buys no AI clip and no
talking clip for a micro-drama. Redrawing a picture after approval asks for a new look at the board.

The board also lists a place or prop seen in two or more shots that has no saved entry in the library, so you can save
it (Library → Places and props) and keep it the same. Character sheets work as in [CHARACTER_SHEETS.md](CHARACTER_SHEETS.md).

## Talking-shot prompt

A micro-drama's talking clip is asked for with seven fixed fields:
`LOOK`, `CAST` ("…and nobody else"), `WHERE`, `ACTION` (one action), `DIALOGUE` ("exactly as written"), `CAMERA`,
`SOUND` ("room sound only, no music").

## Show notes

The same script check writes the show notes: what happened, who knows which secret, who holds which prop, the open
questions, and the moment the next episode opens on. **Next episode** of a micro-drama is a micro-drama too and its
writer is given those notes along with the story so far, characters, voices and look.

## The finished episode

- Each character's name appears for about 2 seconds the first time they are seen.
- Captions sit in the lower middle, above the app's buttons.
- The episode ends on its last frame frozen in black and white with the show's name and the episode number.

## Not covered

- Music hits, a heartbeat or an off-screen voice are not added automatically; use the scene's sound layers.
- Place and prop reference pictures are not drawn automatically; the board tells you which to save.
- Nothing here has been run against live Gemini; the tests use faked AI answers.
