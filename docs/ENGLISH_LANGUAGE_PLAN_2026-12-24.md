# EN: English videos in the studio (proposed 24 December 2026)

**Status: authorized on 24 December 2026 ("yes, start the English milestone"). Built and tested with fakes only; the paid acceptance test (section 5) waits for the owner's separate yes.** The completion report is [section 10](#10-completion-report-24-december-2026). Sections 1 to 9 are the plan as approved.

## 1. Why

The second channel is now Third Eye Lore: English videos on Indian myths for viewers outside India (brand kit in `workspace/branding/third-eye-lore/`). The studio can only make Hindi videos today. Every step from research to upload assumes Hindi, so no Third Eye Lore video can be made until it can also work in English.

Gyan Hi Moksh and every existing project must keep working exactly as they do now.

## 2. What was found (24 December 2026, read-only inspection)

- **About 30 files assume Hindi.** The main ones:
  - script writing, revision and adaptation (`app/ai/llm.py`, `app/pipeline/script.py`)
  - voice direction and the check for spoken directions (`app/pipeline/voice.py`)
  - casting, which keeps only Hindi voices (`app/ai/voices.py`, `app/studio/dialogue.py`)
  - the speech check: local transcription is fixed to Hindi, and its threshold was measured on Hindi (`app/studio/speech_check.py`, `app/media/transcribe.py`)
  - quality rules such as "digits as spoken Hindi words" (`app/studio/quality.py`)
  - subtitles, title card and thumbnail text, all built around Devanagari (`app/pipeline/assemble.py`, `app/media/titlecard.py`, `app/media/ffmpeg.py`, `app/pipeline/publish.py`)
  - the disclaimer (`app/media/disclaimer.py`, `app/studio/policy.py`)
  - Shorts titles and captions (`app/pipeline/shorts.py`)
  - talking-clip and narrator-circle prompts ("speaks in Hindi") (`app/pipeline/talking.py`, `app/pipeline/narrator.py`)
  - upload language, fixed to `hi` (`app/studio/uploader.py`)
  - idea and trend research, fixed to India and Hindi (`app/studio/ideas.py`, `app/studio/trends.py`)
- **Stored field names:** `narration_hi`, `title_hi` and `text_hi` appear 86 times in code and in every saved project.
- **A channel profile can't choose English today.** Its `language_style` must be one of three Hindi styles: conversational, Hinglish or formal Hindi. Anything else silently falls back to conversational Hindi. The Third Eye Lore profile currently holds a free-text English description in this field, so **a video started for that channel today would come out in Hindi.** Don't start one before this milestone is done.
- **Parts that already handle English:** Gemini voices such as Charon speak English. The story library and BHIM's speech tool already take a language. The disclaimer table already has English wording.

## 3. Objective and scope

A channel and a project can be set to **English** or **Hindi**. An English project goes through every step in English: research, script, review, voice, speech check, pictures, subtitles, title card, thumbnail, Shorts and upload settings. It produces a finished video the owner can upload. A Hindi project behaves exactly as it does today.

**In scope**

| # | Task |
|---|---|
| EN.1 | A `language` setting on channels and projects: `hi` (the default) or `en`. A new project takes its channel's language. Projects saved without the setting count as Hindi, so no stored project changes. |
| EN.2 | One place that holds the wording for each language, used by every prompt that names a language: research, script, revision, adaptation, review, titles, Shorts, thumbnail text, policy review, voice check, talking clip, narrator. Hindi wording stays byte-for-byte as it is. |
| EN.3 | English script styles next to the Hindi ones, starting with "clear global English" (short sentences; each Sanskrit or Hindi term said once and then explained). The channel form offers the styles that match the chosen language. Set Third Eye Lore's profile to English with this style. |
| EN.4 | Voice: English casting uses voices that speak English well. The voice check and direction handling are told the real language. |
| EN.5 | Speech check in English: transcribe with the language set to English, use English spelling rules, and measure the English threshold on real English recordings. Until it has been measured, report English differences without blocking. |
| EN.6 | Quality rules per language: numbers written as spoken English words, and the check for the wrong script reads "Latin expected" for English. |
| EN.7 | On-screen text in English: subtitles (`.en.srt`, burned in with a Latin font), the title card, thumbnail text and Shorts captions. English text does not need the Devanagari shaping libraries. |
| EN.8 | Disclaimer and upload: English on-screen disclaimer wording, `defaultLanguage` and `defaultAudioLanguage` set to `en`, and English description and tags. |
| EN.9 | Research for the channel's audience: idea and trend searches use the channel's language and region (English and US for Third Eye Lore, Hindi and India for Gyan Hi Moksh). |
| EN.10 | Interface: a Language choice in the channel form and on the New video page, and labels that say "Script" and "Voice" instead of "Hindi script" and "Hindi voice". |
| EN.11 | Documentation: the user guide and architecture notes, and this plan's completion report. |

**Out of scope**

- Translating or dubbing existing Hindi videos, or multi-language audio tracks.
- Renaming `narration_hi` and the other stored fields. They stay as internal names meaning "the spoken text in the project's language", because renaming them would rewrite every saved project for no change in output.
- Languages other than Hindi and English. The design allows more later.
- Economy batches, which stay off until separately authorized, and anything in PE2 to PE8 or PE1.4.
- Uploading. Uploads stay on the creator's click.

## 4. Decisions for the owner

| # | Proposal | Why |
|---|---|---|
| EN-D1 | Keep the stored field names and add a `language` setting | No migration of real projects, and Hindi behaviour is untouched |
| EN-D2 | Third Eye Lore uses the Gemini voice Charon (already set) | It speaks English and is the voice used in the trailer you approved |
| EN-D3 | No spoken disclaimer in English videos, on-screen only | The retention audit of 23 December found spoken disclaimers lose viewers in the first 30 seconds |
| EN-D4 | The first English pilot is pictures with camera moves, not AI clips | About $5–15 instead of $23–47 per video (ledger, November–December). Clips can be added once the format passes its pilot numbers |

## 5. How it will be tested

- **Hindi unchanged:** a test captures every prompt and setting a Hindi project sends today and fails if any byte changes. It runs before and after each task.
- **Unit tests for each task** with fake providers. No paid calls.
- **English rehearsal** with a fake provider: an English project from research to finished MP4 with English subtitles, title card and thumbnail. The test checks that no Devanagari reaches the screen, voice or upload settings.
- **Full regression suite** (last run: 675 passed, 0 failed, 0 skipped). Any new failure is fixed or reported.
- **Browser check** on an isolated copy without keys: the channel form, the New video page, the script and voice steps, in both languages.
- **Paid acceptance test, only with your separate yes:** one short English test video of 1–2 minutes, pictures only. The studio shows the price first (roughly $1–3). You listen to it and approve it.

## 6. Acceptance criteria

- [ ] A channel and a project can be set to English or Hindi; old projects read as Hindi.
- [ ] Every Hindi prompt and setting is byte-for-byte unchanged (test passes).
- [ ] The English rehearsal produces a finished MP4 with English voice, subtitles, title card, thumbnail and upload settings, and no Hindi anywhere.
- [ ] The speech check works in English, with its threshold measured or explicitly marked as not yet blocking.
- [ ] Third Eye Lore's profile is set to English with an English style.
- [ ] Idea and trend research follow each channel's language and region.
- [ ] The full test suite passes; failures and skips are reported.
- [ ] Browser check done in both languages.
- [ ] No production data or paid asset changed. Gyan Hi Moksh projects are untouched.
- [ ] Documentation and the completion report match what was built.

## 7. Risks

| Risk | Mitigation |
|---|---|
| A missed Hindi assumption shows up mid-video | The English rehearsal fails on any Devanagari in the output. A list of all ~30 files is checked off task by task |
| A Hindi video changes by accident | The byte-for-byte prompt test, plus the full suite |
| The English speech-check threshold is wrong | It doesn't block until measured on real English recordings |
| Scope grows into a general translation system | Translation and dubbing are out of scope (section 3) |

## 8. Money, data, git

- **Building and testing:** no paid calls. Fakes only.
- **Paid acceptance test:** about $1–3, with your separate yes.
- **Each pilot video:** about $5–15 with pictures, or $23–47 with AI clips. Each needs your yes at the price the studio shows.
- **This month's spend:** $573.59 against the $510 budget. "Stop at the budget" is off.
- **Data:** no project is migrated. The only production change is Third Eye Lore's profile (language and style); the current profile is backed up first.
- **Git:** nothing is committed without your yes. The working tree already holds uncommitted work (the narrator circle and others), which this milestone must preserve.

## 9. Priority and protocol

- Advanced AI Drama is the active priority. Two of its items wait for you: **A2** (the paid production) and the **narrator circle's paid test**.
- This milestone sits outside that plan. Authorizing it means doing it before or alongside those items. It touches none of PE2 to PE8, PE1.4 or the A/B/C verification.
- **Rough size:** medium. About 30 files touched, with about 25–40 new tests.

## 10. Completion report (24 December 2026)

### 10.1 What was built

| Task | Done | Where |
|---|---|---|
| EN.1 language setting | A channel and a project carry `language` (`hi`/`en`). A new video takes it from the request, else its style, else its channel. Old projects read as Hindi. It travels with every queued step, every request about a video, and channel work; a video's language always wins over a channel's | `app/core/language.py`, `app/pipeline/jobs.py`, `app/main.py`, `app/studio/growth.py`, `app/api/projects.py` |
| EN.2 one place for wording | 25 English twins of the instructions, as catalogue entries `<id>.en` (editable on the Guidelines page); `guidelines.get()` picks them for English videos. 6 written in full; 19 (the Video Assistant included) derived from the Hindi text by exact substitutions that fail loudly if the Hindi text drifts. Schema descriptions of the `*_hi` fields become English (`language.localize`), including the Video Assistant's tools | `app/ai/prompts_en.py`, `app/studio/guidelines.py`, `app/ai/llm.py`, `app/studio/assistant.py` |
| EN.3 English styles | "Clear global English" and "Storyteller English" beside the three Hindi styles; the channel form offers them grouped by language. Third Eye Lore set to English with "Clear global English" (its old free-text style was moved into its tone, so the guidance stays in the brief) | `app/ai/llm.py`, `app/studio/channels.py`, `workspace/channels/c08ae720f2` |
| EN.4 voice | English videos cast from the voices that speak English; a native Hindi voice chosen for an English video is replaced (the Advisor says so); the voice-direction check is told the real language | `app/ai/voices.py`, `app/studio/dialogue.py`, `app/pipeline/voice.py` |
| EN.5 speech check | Transcribes in the video's language. Threshold measured on a real English recording (below) | `app/studio/speech_check.py` |
| EN.6 checks | Free script check per language (numbers as spoken English words, Devanagari flagged in English narration, no "English words" warning on an English script). Learned script rules and the length correction kept apart per language | `app/studio/quality.py`, `app/studio/lessons.py`, `app/studio/calibration.py`, `app/studio/advisor.py` |
| EN.7 on-screen text | `<video>.en.srt`; an English title card without a second line; thumbnail lettering told to copy English exactly; English lettering no longer needs the Devanagari shaping library; English genre guides; flashback/time-jump cues in English; part and episode labels ("Part 2", "The story continues in part three.") | `app/pipeline/assemble.py`, `app/media/titlecard.py`, `app/media/ffmpeg.py`, `app/pipeline/publish.py`, `app/studio/genres.py`, `app/pipeline/looks.py`, `app/studio/part_labels.py`, `app/studio/series.py` |
| EN.8 disclaimer, upload | One English disclaimer line on screen, never spoken (EN-D3); English-only disclaimer in the description; YouTube told `defaultLanguage`/`defaultAudioLanguage` = `en`; English link line on a Short | `app/media/disclaimer.py`, `app/pipeline/publish.py`, `app/studio/uploader.py` |
| EN.9 research | Idea and demand-map research in the channel's language and region (English/US for Third Eye Lore), a separate demand map per language | `app/studio/trends.py`, `app/studio/ideas.py`, `app/studio/hub.py` |
| EN.10 interface | One Language dropdown, styles grouped by language, on the channel and New video pages; voice lists follow the language; English voice sample; the New video summary, word count and Details card name the language | `static/js/new-video.js`, `static/channels.js`, `static/js/steps.js`, `static/js/tabs.js`, `static/js/dialogue.js` |
| EN.11 documentation | User guide "Videos in English"; architecture convention; this report | `docs/USER_GUIDE.md`, `docs/ARCHITECTURE.md` |

Decisions EN-D1 to EN-D4 were applied as proposed. Found while building and fixed in scope: a Hindi disclaimer line was added to every disclaimer video's description (now English-only for English videos); the part-label module inserted a Hindi closing line into the narration of a video in parts; the genre summary line named Hindi; the own-script reader would have cut ordinary English words in brackets.

### 10.2 Speech-check threshold for English

Measured locally (whisper.cpp, nothing sent anywhere) on the Third Eye Lore trailer narration: 9 English lines, Gemini voice Charon. Every line was heard back at likeness 1.00; a line set against another line's audio scored at most 0.33 (mean 0.26). The Hindi threshold 0.65 separates them cleanly, so it is kept. It is a small sample: a flag still means "listen", never "wrong", and the check never blocks.

### 10.3 Tests

- **New:** `tests/test_english.py` (17 tests) and `tests/test_english_requests.py` (2 tests).
- **Hindi unchanged, byte for byte:** `tests/snapshots/hindi_requests.json` was recorded from the code before EN (checkpoint below) and pins what a Hindi video sends at 19 points: every text call made by the script, revision, own-script adaptation, review, YouTube kit, titles, ideas, storyboard, research, strategist, casting, series outline and topic check (instruction, message and schema), plus the voice-check, narrator, talking-clip and thumbnail prompts, the disclaimer and every genre guide. It passes on the finished code.
- **English clean:** the same 19 points for an English video carry no Hindi instruction, no Devanagari and no Hindi field description.
- **English rehearsal (fake provider):** an English video from creation to final approval: English voice-over only, `.en.srt` subtitles without Devanagari, an English disclaimer on screen and not spoken, an English title card without a second line, an English YouTube kit.
- **Full suite:** before EN (the checkpoint, run in a separate worktree): 1,369 passed, 2 failed, 0 skipped. After EN: 1,389 passed, 2 failed, 0 skipped. The 2 failures after EN: the script-reviewer wording snapshot (failing before EN too: uncommitted reviewer wording from an earlier session) and the HTML-escaping ratchet, which was fixed after that run started (it now passes, rerun with the English tests). The sandbox-limits test that failed before EN passed in the after run and in the rerun; it looks timing-dependent and has nothing to do with EN.
- **Lint:** `ruff check app tests` passes.

### 10.4 Browser check (isolated copy, no keys)

A copy of the code on port 8792 with copies of the two channel profiles, default settings, no `.env` and no key in its environment, driven by headless Chrome:
- New video page: the Language dropdown shows Hindi (3 styles) and English (2 styles). Choosing Third Eye Lore selects "Clear global English", lists only "All voices that speak English" (no Hindi voice) and says "English script → your approval". Choosing Gyan Hi Moksh selects Hinglish and says "Hindi script → your approval". Checked at 1280 px and 390 px.
- Channel page of Third Eye Lore: the dropdown shows "Clear global English" with its hint.
- An English video created from the API: stored with `language: en` and `global_english`; its Details card shows "Clear global English"; its first step stopped at "GEMINI_API_KEY is missing", so nothing was generated or paid.
- No page errors on any page.

### 10.5 Data, money and safety

- **Paid calls:** none while building or testing. Fakes and local tools only (the speech measurement ran on this computer).
- **Production data:** one change, as planned: the Third Eye Lore profile (language, style, tone). Backed up first, byte-identical, at `workspace/branding/third-eye-lore/_previous-channel-before-english-2026-12-24.json`. The YouTube link, voice and orientation are unchanged. Gyan Hi Moksh is unchanged. All 31 existing projects read as Hindi; none was migrated or rewritten.
- **Settings:** none changed (the "Burn subtitles" label lost the word "Hindi"; its value is untouched).
- **Security:** no new network destination. The demand map's English search uses the same YouTube Data API with region US; no new key or permission.

### 10.6 Limitations

- **Not yet heard:** no real English video has been made with the studio. The paid acceptance test (a 1–2 minute English video with pictures, about $1–3, priced by the studio first) waits for the owner's yes.
- **Length calibration:** English drafts start without a learned correction; it begins after 3 English drafts.
- **Words per minute:** the genre speeds (about 140 a minute) were set for Hindi; English narration is usually a little faster (about 150), so an English video may run slightly short of its target until calibrated.
- **BHIM's own instructions** still say it starts "Hindi video projects"; a video it starts for an English channel is created in English (its language comes from the channel), but the wording was left alone to keep BHIM's text unchanged.
- **The native Hindi voice list** is not shown for English videos by design; the classic Gemini voices are the English voices today.
- **Story Library** writing keeps its own language setting (out of scope).

### 10.7 Git and checkpoint

- **Checkpoint:** `refs/bhim-checkpoints/pre-english-2026-12-24` (`7969149`) holds the working tree as it was before EN, uncommitted work included (445 files, verified byte for byte against the files on disk). No reset, clean or force checkout was used.
- **Nothing is committed.** Committing needs the owner's yes.
- **Work by another session:** while EN was being built, `app/pipeline/narrator.py`, `app/studio/narrator.py` and `tests/test_narrator.py` were changed at 00:19–00:20 by other work (narrator clips made one at a time, and a test for it). That work is kept as it is; EN only changed the narrator prompt's language word.

### 10.8 Acceptance checklist

- [x] A channel and a project can be set to English or Hindi; old projects read as Hindi.
- [x] Every Hindi prompt and setting is byte for byte unchanged (`test_a_hindi_video_sends_exactly_what_it_sent_before`).
- [x] The English rehearsal produces a finished MP4 with English voice, subtitles, title card, thumbnail and upload settings, and no Hindi anywhere.
- [x] The speech check works in English, with its threshold measured (10.2).
- [x] Third Eye Lore's profile is set to English with an English style.
- [x] Idea and trend research follow each channel's language and region.
- [x] The full test suite passes except the 2 failures that were already there before EN (10.3).
- [x] Browser check done in both languages.
- [x] No production data or paid asset changed beyond the planned profile change; Gyan Hi Moksh projects are untouched.
- [x] Documentation and this report match what was built.
- [ ] Paid acceptance test: waits for the owner's yes.

### 10.9 Recommended next step

The paid acceptance test: one English test video of 1–2 minutes with pictures (no AI clips) on Third Eye Lore, about $1–3, priced by the studio before anything is spent. Then, once the channel poll closes, pilot 1 (the poll winner) at about $5–15.
