# How BHIM Studio creates and keeps character sheets

As of 2026-12-16

## Summary

Every character in a script gets reference pictures once, and BHIM Studio attaches them each time it draws that character. This keeps the same face, build and clothes across scenes, parts and episodes.

- The pictures are ordinary image files in the video's own folder.
- The video's record (`project.json`) stores which file belongs to which character.
- Every version is kept; a sheet is never silently overwritten.

## What is drawn, and when

Sheets are drawn during scene planning, after the shots are planned and before the test picture. A video whose script has no characters gets none.

| Sheet | What it shows | Drawn from | When it is made |
| --- | --- | --- | --- |
| Turnaround sheet | Four full-body views: front, three-quarter, side, back | The video's visual style and the character's English description | Always |
| Expression sheet | Six faces: neutral, happy, sad, afraid, angry, surprised | The turnaround sheet, so it is the same person | When the setting "Expression sheet for each main character" is on (default; about 4 cents each) |

The instruction for the turnaround sheet, where `{style}` is the video's visual style and `{who}` the character's description:

```
{style}

Character design turnaround sheet of {who}. Four full-body views side by side in one row: front, three-quarter, side profile and back - the SAME person with identical face, hair, build, wardrobe, colours and accessories in every view, in the same proportions (head-to-body ratio) and with a clear, readable silhouette. Show the distinctive features (a mark, an accessory, a signature item of clothing) clearly. Neutral pose, even soft light, plain light background.
```

The instruction for the expression sheet:

```
{style}

Expression sheet of this exact character ({who}): six head-and-shoulders portraits in a grid of 3 by 2 - neutral, happy, sad, afraid, angry, surprised. The SAME person as the reference sheet in every portrait (face, hair, wardrobe, colours); only the expression changes. Plain light background.
```

## How a sheet is created

A sheet is drawn only when none can be reused.

```
From the channel's character library?  -- yes -->  copy the saved sheet (free)
        | no
Drawn in an earlier part or episode?   -- yes -->  copy that sheet (free)
        | no
Draw it (paid, then kept)

In every case: save the file, and note ref_image / face_image on the character in project.json
```

The expression sheet follows the same order, with two differences. A library character saved without one gets none, and a failed drawing is skipped while the character stays usable.

If the picture model refuses the turnaround sheet, the instruction is reworded and tried again. An identical earlier drawing request is reused from the picture memory at no cost.

The code is `_draw_character` in `app/pipeline/images.py`.

## Where it is saved

| Location | What is there | Purpose |
| --- | --- | --- |
| `projects/<video>/images/` | `char-<id>.png`, `face-<id>.png` | The sheets the video is using now |
| `projects/<video>/project.json` | `ref_image` and `face_image` on each character | Links a character to its files |
| `projects/<video>/takes/images/` | `char-<id>-<fingerprint>.png` | Every version, named by its content |
| `projects/<video>/asset-records.jsonl` | Instruction, model, reference pictures and charge, or where it was copied from | History and cost of each sheet |
| `projects/<long video>/assets/` | Copies of the sheets | Later parts of a long video reuse them |
| `projects/<video>/publish/continuity/` | Turnaround sheets and the style picture | The next episode looks the same |
| `workspace/channels/<channel>/characters/<id>/` | `character.json`, `sheet-<fingerprint>.png`, `face-<fingerprint>.png` | The channel's reusable character library |
| `projects/<new video>/library/` | That video's own copy of a library character | Later library edits do not change the video |

Sheets are plain files on your computer, not database rows. Approving a video keeps them; they go when the project is deleted.

## How it is reused

**In each picture**

- The turnaround sheet of every character in that shot is attached as a reference.
- Expression sheets are added when the shot has one or two characters.
- At most four character pictures are attached, turnaround sheets first, plus the style picture.
- The instruction says each character appears once and looks exactly like the sheet. A planned outfit change is stated in words.
- With picture checking on, the result is compared with the sheets. A clear mismatch is redrawn once.

**Across videos**

- **Parts of a long video:** later parts copy the sheets. A returning character also keeps its description and voice.
- **Next episode:** it takes the previous episode's sheets and style.
- **Channel library:** you save a character from a video on the Channels page. A new video can use up to six. Removing one moves it aside rather than deleting it.

As of this date, no channel has a character saved in its library.

## Changing a sheet, and current gaps

You can replace a turnaround sheet by uploading your own picture through the Video Assistant. You can return to an earlier version from the Takes tab. A locked sheet cannot be replaced. Pictures already drawn change only if you redraw them.

| Gap | Effect |
| --- | --- |
| No button to redraw one sheet | You must upload a replacement |
| Uploading a new sheet leaves the old expression sheet | One or two-character shots get two references that may disagree |
| Uploading does not update the copy used by later parts | Later parts can still use the old look |
| Editing a character's details does not redraw its sheet | The sheet and the description can drift apart |
| `PROGRESS.md` says sheets are deleted after final approval | The note is wrong; the files are kept |
