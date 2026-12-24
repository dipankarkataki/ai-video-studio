# MS: music rises in the pauses of intense scenes (24 December 2026)

The owner authorized this milestone on 24 December 2026 ("yes, start the music milestone - just don't do any paid task
without my approval"). No paid call was made. Nothing is committed.

## 1. Objective and scope

- In a tense, frightening or climactic scene, the background music rises in the silence between lines, and is back
  under the voice before the next word.
- Calm scenes, and the music under the voice, stay exactly as before.
- Free: plain rules on what the studio already knows, no AI call.
- A setting turns it off or changes the amount; each video keeps the value it was created with.

## 2. What was built

- **`app/media/swell.py`** (new):
  - `intense(scene)`: a scene is intense when its mood (from the sound designer) names dread, terror, suspense, a
    climax, a chill, a reveal, a battle and similar words; or a line is delivered urgent, gasps, scared, menacing,
    nervous or crying; or a loud sound effect (volume 0.85 or more) has its own pause of 0.5 s or more.
  - `windows(lines, scenes, total)`: the pauses of at least 0.8 s between spoken lines, in an intense scene or leading
    into one. The rise starts 0.15 s after the last word and is back 0.3 s before the next.
  - `gain_expr(windows, db)`: a smooth volume curve for the music (half-second ramps).
  - `setting(video)`: the video's amount; a video created before this setting existed keeps its old mix.
- **`app/media/ffmpeg.py`**: `mix_music` takes the curve and applies it to the music track in the same pass as before
  (no extra encode). The voice track, the ducking and the final loudness levelling are unchanged.
- **`app/pipeline/assemble.py`**: measures the pauses from the same line timings the subtitles use, and logs
  "Music rises in N pause(s) of intense scenes (+6 dB)".
- **Setting** `MUSIC_SWELL_DB` (Settings → Video defaults): 0–10 dB, default 6, 0 = off, kept per video.
- **Docs:** user guide (Background music).

## 3. Tests

`tests/test_music_swell.py`, 6 tests, all passing:
- intense and calm moods, delivery and sound effects recognised correctly (real moods from past videos);
- the rise only in long enough pauses of intense scenes, including a pause leading into one and the end of an intense
  ending;
- the curve is exactly 1 under the words and +6 dB in the pause;
- **measured on real audio with FFmpeg:** music in the pause −28.01 dB → −22.01 dB (**+6.00 dB**); under the voice
  −34.04 dB → −34.04 dB and −33.73 dB → −33.73 dB (**unchanged**);
- old videos keep their mix; a new video keeps its own value;
- a whole video made with the fake provider and a frightening scene asks the mixer to rise and logs it.

Full suite: 1,396 passed, 1 failed (the script-reviewer snapshot, failing before this milestone), 0 skipped.

## 4. Dry run on a real video (nothing changed)

The Third Eye Lore test video "The Woman on the Road Leaves Backward Footprints": both scenes count as intense
("eerie midnight mystery", "chilling supernatural dread"). The music would rise in 13.2–16.1 s (the pause between the
two scenes), 26.2–26.6 s (before "Keep your third eye open") and 29.7–32.4 s (after it). It was made before the setting
existed, so it keeps its old mix.

## 5. Data and money

- No paid call. No project, channel or finished video was changed. Only new videos get the swell.
- Checkpoint: `refs/bhim-checkpoints/pre-music-swell-2026-12-24` (448 files, verified byte for byte).

## 6. Limitations

- Intensity comes from words and delivery marks. A scene the sound designer calls "quiet" but that is frightening on
  screen won't rise.
- The rise follows pauses only; music doesn't build under the voice itself.
- Very short pauses (0.8–1 s) get only a small bump because of the ramps.
- Not yet heard on a real video: the measurement uses test tones. To hear it, a new video (or an existing one with the
  setting given to it) must be assembled.

## 7. Acceptance checklist

- [x] The music rises in the pauses of intense scenes, measured +6.00 dB.
- [x] Under the voice, and in calm scenes, the mix is unchanged (measured 0.00 dB).
- [x] Free: no AI call; no extra audio encode.
- [x] A setting turns it off or changes it; each video keeps its value; old videos keep their mix.
- [x] Tests added and passing; lint passes; full suite: 1,396 passed, 1 failed, 0 skipped. The one failure is the script-reviewer wording snapshot, failing since before EN (uncommitted reviewer wording from an earlier session).
- [ ] Heard by the owner on a real video.

## 8. Git

Nothing committed. Committing needs the owner's yes.
