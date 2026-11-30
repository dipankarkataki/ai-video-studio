# Changelog

## 2.4.0 — 30 Nov 2026 · A studio that plans, inspects, edits and learns

- **Economy is no longer one-way**: ⚡ Draw now instead (beside the waiting batch) cancels the batch and draws the pictures right away in the same job; Details → Pictures switches a video between economy and now (also for retries).
- **Sound**: a similar sound effect when the exact one isn't available (same calls; one broader search only when needed; library stand-in; ≈ similar badge); sound judging on the fast model. **Mix**: narration normalised to -16 LUFS in every scene, background sounds ~12 dB under it and music ~10 dB under it with a gentle ~3 dB dip while someone speaks (was ~15 dB), effects ~2 dB under the voice, master levelled to YouTube loudness; every scene gets a background (genre built-in when none was chosen).
- **Content rules**: hard safety rule in every content agent; safety verdicts with the plan/scout/brief (refused topics never made). **Story types** (scripture fact-checked / inspired ≈60:40 with names changed / fiction / factual) and a **disclaimer clip** after the intro + in the description.
- **Settings page**: every configuration in one place (accordions), editable in the app, stored in the database with history and a file copy, applied live where possible; videos keep the settings they were created with.
- **Economy pictures**: Gemini Batch mode, same pictures at half price (resumable, Stop cancels, fallback). Cost estimates count cached tokens.
- **Attention timing** learned per genre/channel from retention + market, applied to scripts and edits.
- **Studio database** (Postgres in Docker, migrations, warehouse: YouTube history, retention, scenes, demand snapshots, costs, attention model).
- **Evidence everywhere**: every Grow item opens to its reasoning, numbers with sources and confidence. **Fix next** accordion with an unfixed counter, Mark fixed / Dismiss. **Demand map** of what India watches per genre and emerging formats (supply vs demand, momentum). **Drama / Romance** genre. **How BHIM gets smarter**: measured facts + recommendations.
- **Story scout**: unique, web-researched story ideas with a YouTube crowding check; click for the full brief (story, timeline, facts with sources, plan, impact, similar videos, our angle); approve to start the video.
- **Length rules**: ≤ 15 min per video, never over 20; longer stories split into ≤ 15-min parts, published as self-contained episodes (own intro/ending, title, recap, teaser, kit) or joined.
- **Publish page**: ready to publish / almost ready / scheduled & published, with inline upload.
- **Responsive**: tablets and phones (slide-in menu, stacked layouts, full-screen BHIM panels).
- **Channel switcher** (sidebar): the whole studio follows one channel profile - projects, counts, attention, New video, and Grow with that channel's own YouTube data, analysis, ideas and playbook (stored per channel).
- **Upload to YouTube** from the Publish tab: private / unlisted / public / scheduled, made for kids, synthetic-content label, thumbnail, resumable chunks; Shorts too. Several YouTube channels can be connected; each channel profile picks the YouTube channel its videos go to.
- **Strategist** plans every video before production (viewer intent, promise, angle, genre, length, voice, hooks,
  retention structure, titles, thumbnail, next-video teaser); "🧠 Let BHIM plan it" on New video.
- **Attention-first scripts** and an **impact prediction** for every draft (scores, 30 s retention, average % watched,
  drop risks with one-click fixes), calibrated against real YouTube results.
- **Grow page**: connect YouTube (read-only, local OAuth), KPIs, channel health, what to make next (one click to
  New video), what to fix, videos with retention curves and the scene where viewers left, playbook, report card,
  trends, market watch (competitor outliers), viewer comments.
- **Agents**: Analyst, Trend scout, Post-mortem, Launch check (thumbnail + titles), Shorts editor; autopilot syncs
  daily and analyses weekly; picture-inspector problems become studio-wide rules.
- **Shorts** cut from finished videos (9:16, focal-point framing, captions) at almost no cost.

## 2.3.0 — 28 Nov 2026 · Stop, BHIM everywhere, mixed genres

- **Pictures like a professional editor would make them:** the shot planner lists exactly who is visible in each picture (each person once) and the real setting with its light sources; only those characters' sheets are sent, labelled (a sheet = one person, two angles; the style reference = look only, never its props). Fixes the same person appearing twice and props that don't belong (a lantern inside a car).
- **Picture inspector:** every new picture is checked by the fast model (duplicate person, wrong head count, out-of-place props, text, anatomy, wrong subject) and redrawn once automatically if needed; the shot shows "🛠 Auto-fixed". It also finds the focal points (faces, key object).
- **Picture = words:** in stills mode each picture stays on screen while its own words are spoken (by its share of the narration, snapped to the real pauses between recorded lines), instead of an equal split.
- **Attention editing for stills:** a picture on screen longer than ~5 s is cut between framings - wide shot with its move, then punch-ins on its focal points - a fresh view every 4.5-5.5 s at no extra picture cost.
- **Lower Gemini cost - only what the video uses:** in stills mode a picture now stays on screen ~14 s (choose 6-20 s per video in New video or Details; a long video uses one pace for all parts) instead of the AI-video 8 s limit: about 45% fewer images (a 22-min part: ~95 instead of ~180). Instagram/Status images are made only when you click their button on the Publish tab. Light tasks (script line sorting, sound design, prompt fixes, spoken-direction check) use the fast model `gemini-3.8-flash` (`GEMINI_FAST_MODEL`), priced separately on the spend page. New-video estimates use the measured ~$0.085 per image.
- **Approved videos stay editable:** approval no longer deletes images, clips, voice or uploads, and merging a long video no longer deletes its parts. Files are deleted only when the project is deleted (via the Trash). New **✏️ Re-open for editing** on an approved video or part (also via BHIM): back to review, edit, re-assemble, approve again. Re-opening a part re-opens the long video for a new merge. Videos approved earlier had their files deleted and can't be re-opened.
- **One channel per long video:** assigning a channel on the whole video or any part applies it to all parts; the channel's intro and ending go once on the complete video.
- Fixed: the 🧠 BHIM button inside a video didn't show its panel.
- **BHIM reads your script before it is voiced:** every line is sorted into spoken content and studio instructions (visual notes, sound/music cues, delivery and pause notes, scene headings, notes for the whole video). Instructions are applied (visuals, sound effects, delivery, scene breaks, the video's instructions) and are **never spoken**. The AI only points at lines and exact phrases; it never rewrites your words, and anything it gets wrong is kept and spoken rather than lost. Obvious notes (`[..]`, `Visual:`, `SFX:`, `Note:`, `(pause)`, `दृश्य 1`) are caught even without AI. The Script step lists what was separated. A last guard removes `[..]`/`{..}` notes from any spoken line. Length estimates count spoken words only.
- **Stop:** a **■ Stop** button on any running or queued step (the project's progress bar, running project cards, Runs & queue). Work stops before the next paid AI call; a call already in flight finishes and is kept (an AI video clip Google is already rendering is collected). Queued steps are dropped. Half-done shots go back to "not done", and **Resume** continues from the same point. A long video's Stop also stops its parts. A Stop that finds no live worker ends at once.
- **BHIM on every page:** a **🧠 BHIM** button in the top bar (⌘J). Inside a video it opens that video's BHIM panel; everywhere else it opens a BHIM drawer for the whole studio. BHIM can start videos, stop, resume, start the next part, merge parts (new `control_video_project` tool) and change any video. Approvals still wait for your click.
- Typing just "stop" / "रोको" / "band karo" to BHIM stops at once, without an AI call. "stop all" stops every running video. The project's BHIM panel stops right away when asked.
- **Mixed genres:** a main genre plus up to 2 mixed in (stored as `horror+mystery`). The main genre sets pace, narrator and research default; the others blend into tone, look, camera and sounds.

## 2.2.0 — 28 Nov 2026 · Episodes and Library

- **Episodes:**
  - **Next episode** continues an earlier video: the story so far and how it ended, the same characters and voices, the same look, and the same settings.
  - **Where to start one:** New video → Next episode, "▶ Make the next episode" on a finished video, or "＋ Next episode" on the Projects page, where a story's episodes are grouped.
  - **Look kept:** approved videos keep a small continuity kit (style reference and character sheets) in `publish/continuity/`.
- **Library:**
  - **Deleting files:** delete one or many (Select all, per group), moved to a 30-day trash. Files a project still uses are protected.
  - **Trash:** bulk Restore and Delete forever.
  - **Your own audio:** add background sounds, music and sound effects, with playback; choose the music for every video, or none.
- **Updates:** a banner asks you to restart when the studio's code has been updated, and the page's files are always re-checked so you never see an old screen.

## 2.1.0 — 28 Nov 2026 · New interface

- **New shell:** a sidebar with every page one click away, plus:
  - **⌘K search** across pages, projects and chats;
  - **light and dark themes**;
  - **monthly usage** in the sidebar;
  - **recent chats**.
- **Projects page:**
  - **Needs attention** lists every project waiting for you, with the exact next action as a button: review script, listen, start part 2, merge, resume.
  - Filters, search, channel and sort.
  - Long videos are grouped with their parts.
- **Long videos are easy to navigate:**
  - every main project and part page shows a **part switcher** (Whole video › Part 1 › Part 2 › Merge) with the one next action, e.g. "▶ Start part 2" or "🔗 Merge all parts";
  - an approved part says plainly what comes next, with the button right there.
- **Project page with tabs:**
  - **Overview** has the current step, Advisor, pipeline, details, intro and ending, and storage. A finished video shows the player with a timeline.
  - **Script.**
  - **Scenes** is a storyboard with the full scene editor alongside.
  - **Voice & audio.**
  - **Publish** has an editable title, description, tags and pinned comment (saved to the upload kit), thumbnails, social sizes, a "Before you publish" checklist and the ZIP.
  - **Files** and **History**.
- **New video:**
  - templates;
  - **attach a script file** (.txt, .md, .docx, .pdf);
  - **✦ Suggest 5 ideas**;
  - channel defaults and length presets;
  - a **What happens next** panel with the approval steps, an estimated cost and the queue.
- **Runs & queue:** what's running, waiting on you, queued or stopped, across projects and BHIM chats.
- **Library:**
  - all files by project and chat, with a preview;
  - brand assets;
  - music and sounds;
  - voices you can hear;
  - Trash.
- **Settings:** appearance, a monthly budget (a reminder only), keys status, video and render, models, backups and the system check.
- **Channels** has a two-pane layout. **Agents & tools** has a team list and a searchable tools list.
- **Left out on purpose:**
  - **Share and notifications:** the studio is local-only.
  - **The 9:16 / Shorts format:** not supported by the pipeline yet.
  - **Per-step "stop and ask me":** every approval step always applies.
  - **Version restore:** old renders aren't kept.
  - **Direct YouTube scheduling:** planned, not built yet.

## 2.0.0 — 28 Nov 2026

### Structure
- **Code split by area:** `app/` is now packages: `core`, `ai`, `media`, `studio`, `pipeline` (one module per production step) and `api` (one router per area). `main.py` only builds the app.
- **Front end:** `app.js` is split into 13 files in `static/js/`.
- **Tests:** pytest suite with every AI call faked. It covers:
  - security,
  - a full video,
  - research choices,
  - dialogue,
  - scene editing,
  - long videos,
  - spend,
  - the Advisor,
  - backups,
  - code structure.
- **Tooling:** `pyproject.toml` (ruff, pytest), `Makefile`, GitHub Actions CI, `requirements.lock` and `requirements-dev.txt`.
- **Startup:** FastAPI `lifespan` replaces the deprecated startup events.

### New
- **🧭 Advisor on every project:**
  - free rule checks with one-click fixes;
  - an AI check of each script draft (facts, safety, YouTube policy, hook, pacing, pronunciation);
  - automatic, recorded fixes for common mistakes.
- **💰 Spend:** every Gemini call is recorded per project, step and month; a soft monthly budget gives reminders only.
- **🗑️ Trash:** delete is now restorable for 30 days, including long videos with their parts.
- **🩺 System check** and **daily backups** (text data only, no media, no keys).
- **Cost savings:**
  - unchanged voice lines are reused when a scene is re-recorded;
  - an optional cheaper model for light tasks (`GEMINI_FAST_MODEL`);
  - a global limit on parallel AI calls avoids rate-limit pauses.
- **Long videos:** manual "Start part N" and "Merge all parts" buttons.
- **Research:** can be skipped before, during or after it runs.

### Security and reliability
- **BHIM's code:**
  - BHIM refuses to run code when no OS sandbox is available;
  - BHIM ignores instructions found in web pages, files and tool results.
- **Project ids:** validated before any file path is built.
- **Downloads and files:**
  - sound-effect downloads check the host again after redirects;
  - XML is parsed with defusedxml.
- **Errors:** they show an id; tracebacks are kept in `logs/app.log`.
- **Running the app:**
  - only one studio runs per projects folder;
  - `run.sh` installs locked versions only when they change, sets `.env` to `600` and starts one worker.
- **Project log:** `project.json` keeps its latest 300 log entries; older ones go to `log-archive.jsonl`.
