# AI Video Studio (BHIM Studio): user guide

Make finished Hindi YouTube videos from a topic or your own script, with your approval at every step, and get other creative work done by BHIM, the studio manager. It runs on your computer. Only your computer can open it, unless you switch on [remote access](REMOTE_SETUP.md) for your own paired devices.

**Quick start:** `brew install ffmpeg` → put `GEMINI_API_KEY` in `.env` → `./run.sh` → open http://127.0.0.1:8000.
Developers: see [docs/ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](../SECURITY.md) and [CHANGELOG.md](../CHANGELOG.md).


The app opens on the **BHIM dashboard**. **BHIM**, the Studio Manager, is the single person you talk to. Describe anything in the prompt box: a video, an e-book, a report, an image, a spreadsheet, research, a presentation. BHIM understands the request, plans it, briefs his agents, runs independent work in parallel, reviews every result (sending it back for one fix if needed) and delivers the files with previews and downloads.

| Agent | Does |
|---|---|
| ✍️ **Content Writing Agent** | Web research, fact-checking (flags fake, misleading or outdated claims), articles, books, reports, scripts, stories |
| 🎨 **Media Agent** | Images, image edits, voice-overs, ambience, image-to-video, GIF, SVG, PDF/DOCX/EPUB/HTML, XLSX/CSV, conversions |
| 🎬 **Creator Agent** | Complete deliverables (e-books, videos, courses…): briefs the writer and media agents and assembles the result. Starts full Hindi video projects in the Video Studio |
| 🛠️ **Tools Manager Agent** | When an agent lacks a capability: reuses a tool, or **installs a proven Python package** and writes a thin tested tool around it |

- **Navigation:** the sidebar has Chat with BHIM, New video, Projects, Runs & queue, Channels, Library, Agents & tools and Settings; press **⌘K** to jump to any page, project or chat. Long videos show a part switcher on every page, with the next action (start the next part, merge) one click away.
- **While BHIM works:** you can type further instructions (they're passed to the running agents) or press **■ Stop**.
- **Packages, not home-made code:** agents never re-implement standard formats (QR codes, PowerPoint, barcodes…). Vetted packages (qrcode, python-pptx, pypdf, pandas, reportlab, ebooklib…) install automatically into `.venv` and are recorded in `requirements-bhim.txt`. **Any other package shows an Approve / Decline card in the chat first.**
- **Safety:** AI-written code is checked (no subprocess, sockets, eval…), then runs in a macOS sandbox. It has no internet, can't read your files or `.env`, can only write in the chat's folder, gets no API keys and has a 3-minute limit. **Where no OS sandbox exists, code is not run at all.** Text from web pages, files and tool results is treated as data: BHIM won't follow instructions hidden in it.
- **Storage:** chats and files live in `workspace/bhim/sessions/`, agent-made tools in `workspace/bhim/tools/`.

#### How BHIM runs the agents

- **Agents are specs, permissions are one source of truth.** An agent is a declarative spec (role, tools, rounds, model tier `main`/`fast`, budget). What an agent may call is exactly what it is shown: a tool's permission set.
- **Budgets are hard caps.** Every agent task runs under a spending meter (`costs.meter`), its spend tagged `agent: <name>` on the Spend page. It stops before the next paid call once the task's budget is reached (*Settings → Cost*: per standing-agent task, and the cap for temporary agents); a budget stop is never retried.
- **Agent Factory** (`app/bhim/factory.py`). When no standing agent fits, BHIM designs a temporary specialist in the planning call it already makes. The factory validates it (only allowed tools - never the studio's own controls; the fast model unless needed; the smallest budget), creates it, runs the task and **always destroys it** (also on failure or Stop). Every agent is recorded in `workspace/bhim/agent-history.jsonl`. Tools made for it are retired with it unless another agent used them. A design that recurs and succeeds can be made permanent (Doctor / Runs & queue). Temporary agents can't create further agents, and no agent changes the studio's own code - that becomes a reviewed brief for Claude Code.
- **Skills and guidelines** (`app/bhim/skillbook.py`, skills in `app/bhim/skills/`). Each agent sees an index of the skills that fit it and opens one with `use_skill` (free). Lessons learned from BHIM's reviews wait as proposals and are used once seen in 2 tasks or approved on the Agents & tools page; they are advice only and linted (no links, code or overrides).
- **Responsive** on phones, tablets and large monitors (`static/responsive.css`); `scripts/responsive_audit.py` checks every page at ten widths in headless Chrome. The page can be added to a phone's home screen.
- **Guidelines** (`app/studio/guidelines.py`, page `#guidelines`). Every instruction the studio gives to an AI is listed, readable, amendable as a numbered version, undoable and stamped on each new video; the built-in text is always the fallback and the hard rule is locked. See [docs/GUIDELINES.md](GUIDELINES.md).
- **Tools lifecycle.** Agent-built tools record owner, uses and last use; failed and long-unused tools are retired by the Doctor (archived; Restore brings them back).
- **Studio agents** (sync, analysis, story scout, demand map, self-check, attention, Doctor) are defined once in `app/studio/hub.py` and run on the task runner (`app/core/tasks.py`): side by side, same-data agents take turns, a repeated request joins the running one, history survives restarts. BHIM sees them and starts them with `studio_status` / `run_studio_agent`.
- **Queues leave nothing behind.** Video steps and chat turns run on keyed serial executors (`app/core/executors.py`): one video's steps in order, videos in parallel, on a bounded pool - no thread kept per video or chat.

---

# Video Studio (Hindi and English videos)

A personal web app that turns a topic into a finished **narrated animated YouTube video, in Hindi or in English**
(see [Videos in English](#videos-in-english)). The steps below are the same in both languages.

```
Topic + length → Gemini researches the web (Google Search) (sources saved)          ──► YOU APPROVE
  → Gemini writes the Hindi script from verified facts only            ──► YOU APPROVE
  → Gemini records the Hindi voice-over (each scene measured)          ──► YOU APPROVE
  → Gemini plans the shots → Gemini draws ONE test image               ──► YOU APPROVE (or reject → kept aside, redrawn)
  → Gemini draws all other images in the approved style                ──► YOU APPROVE (reject any → kept aside, redrawn)
  → Veo makes ONE test video                                           ──► YOU APPROVE (or reject → kept aside, redone)
  → Veo makes all other clips → FFmpeg assembles + quality checks      ──► YOU APPROVE the final video
  → YouTube kit (titles, description, chapters, tags, thumbnail) → all files kept (re-open to edit)
```

The workflow follows the production rules in your spec, with these deliberate differences:
- **Gemini does all the AI work**, including research and script writing, which the spec assigned to Claude. Only a Gemini API key is needed. The text model is set by `GEMINI_TEXT_MODEL` in `.env` (default `gemini-4-carbon`).
- **The voice is recorded before the images and videos.** Each scene's real spoken length decides how many clips it needs, so picture and voice stay in sync.
- **Each clip starts from its own approved image**, not from the previous clip's last frame.

## Setup (once)

1. Install ffmpeg: `brew install ffmpeg`
2. Put your keys in `.env`:
   ```
   GEMINI_API_KEY=...
   ```
3. Check that the model names in `.env` work with your keys:
   ```
   .venv/bin/python -m app.ai.check_models
   ```
   If a model shows ❌, copy one of the listed candidates into `.env`.
4. Start the app:
   ```
   ./run.sh
   ```
   Then open http://127.0.0.1:8000. `run.sh` installs the exact tested package versions (only when they change), makes `.env` readable only by you, and starts one copy of the studio (a second copy refuses to start, so two can never overwrite each other's projects).
5. Open **🩺 System check** to confirm everything is in place.

## Making a video

| Step | What you do | Cost |
|---|---|---|
| 1. Research | Read the fact brief, facts and sources. Ask for more research, or approve. Sources whose URL wasn't in the real search results are flagged *verify manually*. | Cents |
| 2. Script | Edit scenes or ask Gemini to revise (the rejected draft is deleted). **Approve.** | Cents |
| 3. Voice | Listen to each scene. Fix pronunciations (`AI → ए आई`) and re-record a scene. **Approve.** | Cents |
| 4. Test image | One image for one shot. Reject with feedback (Gemini rewrites the prompt) until it's right. **Approve.** It becomes the style reference. | Cents |
| 5. All images | Reject any wrong image. Optional free animatic preview. **Approve.** | Cents |
| 6. Test video | One Veo clip. Reject with feedback until it's right. **Approve.** | One clip |
| 7. All clips | Veo makes the rest (2 at a time). Reject any bad clip. | **Most of the cost** |
| 8. Final review | Watch the review copy and check the automated quality checks. Fix shots and re-assemble, or **approve**. | Free |
| 9. Done | YouTube kit is written. Every working file is kept: **✏️ Re-open for editing** takes the video back to review to change scenes, voice or images, re-assemble and approve again. Files are deleted only when you delete the project (and empty it from the Trash). | Cents |

**Changing scenes after the script is approved:** in the Voice, Images, Clips and Final review steps (inside **✏️ Edit scenes / fix something**), every scene has:
- **✏️ Edit:** change its Hindi narration and/or visual. New narration re-records only that scene's voice and keeps its images. A changed visual, or the "Also redraw this scene's images" option, plans new shots and redraws them.
- **＋ Scene after:** add a new scene. Its voice is recorded, then its shots are planned and its images drawn.
- **🗑️ Remove:** removes the scene and takes its voice, images and clips out of use. Their files are kept.

Other scenes are never touched. The review copy is marked out of date, so click **🧩 Re-assemble** before approving. `script/script-approved.md` and `production/scene-plan.md` are updated to match. If the approved test image (the style reference) belongs to a removed or redrawn scene, a copy is kept, so new images still match the look. These buttons aren't shown during the test image and test video steps.

Rejected images and videos leave the video **as soon as you reject them**, and their files are kept (see Takes below). If a provider runs out of quota, the step **pauses** at its checkpoint; click **Resume** later. Finished work is never redone.

## Genres

Pick a genre when you create a video: 🙏 Devotional, 📚 Educational, 🏛️ History, 👻 Horror, 🕵️ Thriller/Mystery, 🐉 Fantasy, 🚀 Sci-Fi, 😂 Comedy, 🧸 Kids or 🔥 Motivational. The genre sets:
- **Script:** tone, structure and pacing (e.g. horror is slow and suspenseful with "…" pauses and a twist; comedy is fast with punchlines; kids stories use simple words and end with a moral). It also sets the length in words per minute.
- **Voice:** a suggested narrator, a small speed change (horror 0.93×, comedy 1.07×) and the pause after each scene. The voice model reads every word it gets, so pace comes from how the script is written, not from instructions.
- **Images:** the visual style and the camera language. Zoom/pan strength and scene fade length also follow the genre.
- **Research:** factual genres (devotional, educational, history, motivational) research the web first. Stories (horror, comedy, fantasy…) skip it. You can override this with the checkbox.
- **Background sounds:** see below.

## Claude as your operator
Claude can run the studio for you: look, make videos, approve steps, instruct BHIM, upload and change settings.

- **Claude Code** (IDE or terminal): open this folder. The first time, it asks to use the `video-studio` server
  (from `.mcp.json`) - allow it.
- **Claude Desktop**: add to its config file (Settings → Developer → Edit Config), with your real folder path:

      {"mcpServers": {"video-studio": {"command": "/path/to/hindi-video-studio/.venv/bin/python",
                                       "args": ["/path/to/hindi-video-studio/scripts/studio_mcp.py"]}}}

The studio must be running (`./run.sh`). Then say what you want, e.g. *"Make a 2-minute horror Short for OG Virtual
Box and show me the script before approving it."*

**What protects your money and channel:** Claude's own permission prompt (keep it on for the tools that act:
`studio_create_video`, `studio_approve`, `studio_instruct`, `studio_call`; the others only read), and the studio's
checks. **Settings → Stop at the budget** is the hard limit: while it is off, budgets only warn.

## Vertical or horizontal
New videos are **vertical (9:16)**, for Shorts and Reels. Change the studio's default in **Settings → Video defaults →
Video orientation**, give a channel its own under **Channels → Defaults**, or pick the shape on **New video**. A video
keeps its shape for life; the project header can change it only while no picture has been drawn. Videos made before this
setting are horizontal (16:9).

- YouTube treats a vertical video as a Short only up to **3 minutes**; a longer one gets a note on the review step.
- A horizontal intro or ending is left out of a vertical video. Upload vertical clips on the channel.
- The studio learns the two shapes apart: predictions, attention timing and length or pacing lessons from horizontal
  videos are never applied to vertical ones.

## 💰 Earnings
The sidebar's **Earnings** page shows, for the selected channel (or all):

- **Revenue** exactly as YouTube reports it (US$): last 28 days, 12 months, each month, top earning videos and countries,
  and the 12 months minus the studio's AI spend. It needs **Reconnect to see earnings** once (read-only permission), and
  YouTube reports money only for channels in the Partner Program. Nothing is estimated in its place.
- **Road to monetization:** where you stand on each tier, the date your pace of the last 28 days gets there (or "not at
  this pace"), the daily pace that would, and how many videos like your average that means. The figures are counted from
  YouTube Analytics; the official count is on YouTube Studio's Earn tab. The thresholds are in
  `app/studio/earnings.py` with the date they were checked.

## 💾 Backing up your videos and pictures
The daily backup zip keeps text and records only. To keep videos, pictures, audio and books: plug in an external drive, open **Settings → System check, storage & backups**, give a folder on that drive and press **Copy new files**. Run it again whenever you like: only new and changed files are copied, and nothing is deleted from the drive. `.env` and sign-in tokens are not copied, and the projects' temporary `work` folders are skipped.

## 📖 Story Library: new stories from your story books
Think of your books as recipe books: the same dish in each, with different ingredients. **Story Library** (sidebar) cooks your own.
1. **Add a book** (PDF, Word, text or Markdown) and say what your rights to it are. It is **processed by itself** when the estimate is $1 or less; a dearer book shows its price on a button and waits for you.
2. **What processing does:** a scanned book is first typed out from its pages; the book is split into its separate stories (the studio cuts the text where each begins, so nothing is rewritten); front matter and fragments are set aside; each story gets a summary and its characters, themes, conflicts, settings and twists; everything is saved in `workspace/storybooks/` and in the database (`storybooks`, `book_stories`). If it stops, **Continue** carries on without paying again for finished pieces. If the AI will not type out a book's text, the stories are read straight from the pages and marked "text not typed out".
3. **Find a story** searches your stories by the words in them, in any language.
4. **Tick ingredients** under any stories, or press **Surprise me**. Choose minutes and genre, add any wishes, and press **Cook the story** (the price is shown before anything is sent).
5. Read the story, then **Make a video from it**: it opens New video with the story as your own script, so the usual approvals apply.

**Rights matter.** For a book that is *copyrighted, or not sure*, only a name-free description of each ingredient is sent to the writer, so you get new characters and new words. The story is checked for that book's names and for any run of 8 words copied from a source. The check counts words, not plots: read a story before you publish it, and do not publish one that closely follows a copyrighted book.

## 🎭 No narrator, and shot like a film
On **New video**:
- **Who tells the story → No narrator:** the story is written as dialogue only, each character in their own voice. Write the idea as a topic (your own script is spoken as written, so its narration is still read). The studio tells you on the script step if a narrated line slipped in.
- **How it is shot → Like a film** (the default): pictures are staged like frames from a film (nobody looks into the lens, people are doing something, conversations are shot over the shoulder with reactions), and the whole video gets one gentle grade and grain.

**Lips:** ordinary pictures and clips do not move their lips to the voices; the studio shows the listener, hands or the room while someone speaks. For a character who should be seen saying a line, use a talking shot.

## 🗣 Talking shots: characters say their lines on camera
1. Switch on **Settings → Video defaults → Talking shots**.
2. Once the voices are recorded and the pictures drawn, a shot where a character speaks shows their words and **Make talking clip (~price)**. Check that the face is clearly seen in the picture, then confirm. Each clip is paid, also in still-picture mode, and bought only on your click.
3. The AI animates the picture saying the words. Its own sound is thrown away and the picture is retimed to the character's studio voice, so the voice is the same in every scene. Your background sound and music are added as usual.
4. Watch the preview under the shot. **Show the picture instead** sets the clip aside; **Make again** buys a new one (the earlier file is kept in `video/talk`). Then **Re-assemble**.

**Limits:** one speaker per shot; a sentence longer than 8 seconds can't be a talking shot; if the script line or the picture changes, the old clip is no longer used and the card says so. The lip match warning is a rough guide: always watch the preview.

## 🧘 Narrator circle: your narrator, lip-synced, in the corner
A channel can have its own narrator face. The narrator then says every narrator line in a circle at the bottom right of the video, lip-synced to the studio voice, like a presenter in a tutorial video.
1. **Channels → your channel → Brand assets → Narrator face**: upload one portrait (PNG, JPG or WebP, at least 512 px on its short side; head and shoulders, facing the camera, mouth closed, plain background). Replacing it keeps the old one in the channel's `previous/` folder.
2. Keep **Settings → Video defaults → Talking shots** on: narrator clips are talking clips, so they are paid the same way ($0.07 a second) and only on your click.
3. Once the voice is recorded, the project page shows the **Narrator circle** card: how many narrator pieces the video has, and the price of all of them. **🧪 Test the first ~20 s** buys only the first few pieces, so you can judge the lips cheaply; **🗣 Make all narrator clips** buys the rest. Clips already made are never bought again.
4. **Re-assemble** (for an approved video: Re-open, then re-make). The circle shows only while the narrator speaks: it hides while a story character speaks, for the last 9 seconds (YouTube's end screen) and wherever a clip is missing. The quality checks say how many pieces were lip-synced and their average lip match.
5. **Turn the circle off** makes the video without it; the clips are kept.

**How it works:** each narrator line is cut at its sentences (a sentence longer than about 8 seconds at a pause) into pieces one clip can say. Every clip starts from the same portrait, so the face stays the same; its sound is thrown away and the picture is retimed to the studio voice. One clip melts into the next.
**Limits:** a new narrator face, or a re-written or re-recorded narrator line, retires the clips made before (they are kept, not used, and the card says how many). The lip match is a rough guide: watch the video. A video set to characters only has no narrator, so no circle. For a ~6 minute video expect about 60 pieces and about $25-27.

## 🎞 Video Studio: what is being made
**Video Studio** (sidebar, or the button at the top of **New video**) lists every video that is being made, waiting for you, queued or stopped. Each row shows its step, a progress bar and the latest message; **Open** goes to the video, **Stop** stops it (nothing more is spent), and a stopped or failed video has its **Resume** button here. A video that BHIM started from a chat says which chat, with a link back, and a box at the top lists chats where BHIM is still working before it has started a video. The sidebar number is how many videos are being made right now. Finished videos are on **Projects**.

## 📚 Knowledge: the library in shelves
**Knowledge** keeps the pages, books and research the studio has read. Each item is filed on a **shelf** (Scriptures & Sanskrit texts, Astrology & Jyotish, Himalayan places & travel, Folklore & legends, Ayurveda & Indian science, Film & AI video craft, YouTube & audience growth, News & local reports, or Other) and a **sub-shelf**, with its main topics, a short summary and bullet points. The summary and bullets are sentences taken from the item itself, so they are free and never invented; text saved in an old Hindi font shows a note instead.
- **Searching:** a search picks the shelves that fit your question and looks there first; if that gives fewer results than asked for, the rest come from the whole library. Pick a shelf with the buttons to search **only** there (that is never widened). Results say which shelves were searched.
- **Moving an item:** use *Move to…* on its card. Your choice is kept when the library is filed again.
- **File the library** files every item again (free, on this computer). New items are filed when they are saved.
- BHIM's agents use the same search and can name one shelf.

## Long videos without a full video
When every part is approved you can press **No long video needed**: the long video moves to **Complete** with its parts
(published one by one), nothing is made or deleted, and **I want the full video after all** undoes it.

## Channels

**📺 Channels**, in the navigation dropdown, stores a profile per YouTube channel:
- **Profile fields:** name, handle, what it's about, target audience, tone and brand voice, visual brand, call to action, default hashtags and things to always avoid.
- **Defaults for new videos:** genre, narrator voice, language style and length.
- **Media:** logo, intro video and ending video.

**✨ Draft the rest with AI** looks the channel up on Google and suggests a profile from its name, handle and your notes. It only fills empty fields; you edit and save.

- **Video for a channel:** in the Video Studio, pick the channel at the top of **New video**. Its defaults, intro and ending are filled in automatically, and the research, script, shot planning, title, description, hashtags and thumbnail are written for that channel's audience and tone.
- **Without a channel,** everything is written for a broad, general audience interested in the topic.
- **BHIM** knows your channels too, e.g. "make a video for Gyaan Yatra about Hanuman".
- **Storage:** `workspace/channels/`.

### 🎭 Characters you can use again
Each channel keeps a library of characters.
- **Save one:** on the Channels page, under **Characters**, pick a video and press **Save to library**. Its turnaround sheet, expression sheet, voice and description come with it.
- **Refine it:** **Edit** lets you change the description and voice, note details (build, face, hair, eyes, skin, distinctive features, outfit) and list things never to draw them with.
- **Use it:** on **New video**, choose the channel and tick the characters. The video is written for them, their sheets are used as they are and their voices are kept, with no extra AI call. Each video can use up to six.
- **Changing the library** never changes a video you have already made or started. **Remove** takes a character out of the library; videos keep their copy.
- A sheet keeps the style it was drawn in, so it looks most at home in videos of the same style. Backups keep the details, not the sheet pictures.

### 👘 Outfits, places and props
- **Outfits:** in a saved character's **Edit** form, give the usual one under *Signature outfit* and others as `name: what they wear`, one per line.
- **Places and props:** on the Channels page, under **Places and props**, add each with its usual look and any variants (for example `after rain: wet stones`). Every new video of that channel gets its own copy.
- **How they are used:** the shot planner picks them by name while planning the shots, with no extra AI call. A named variant is a change made on purpose; anything else uses the usual look. The scene plan file lists both.

### 🎬 Screenplay structure (long stories)
For a story of 10 minutes or more, the script is written to three acts with timed turns, and the script step shows the plan beside what the draft does: how much the characters speak, who drops out, long stretches of narrator alone, and (from the script check) which turns and character arcs it found. It only advises; you still decide. A long video made in parts plans its acts across the parts.

### 🎥 Framing
Each planned shot notes its size (wide to extreme close-up), camera angle and place. The **Continuity** tab lists scenes where neighbouring shots are framed the same or one size dominates, and the scene plan file shows each shot's framing.

### 🔎 Continuity report
Each video has a **Continuity** tab: pictures where the inspector found a character, or something in the place, not matching (by shot, character and place), and outfits that change between scenes or earlier episodes without a saved variant. It only reads: nothing is redrawn, and it costs nothing. Pictures the inspector did not look at are counted, not assumed fine.

## Music per scene
In **Library → Music & sounds**, note for each music file where it came from, its licence and the moods it suits. On **Voice & audio**, each scene can then have its own file or none. A scene you don't set takes a file with a recorded licence whose moods match the scene's mood, otherwise the usual music. Cues fade in and out and dip under speech. Re-make the video to hear a change. The studio never downloads or generates music.

## Production report
The review step starts with a **Production report**: *Ready* or *Not ready*, then every open point - failed checks, missing pictures or voices, an out-of-date video, the script check, story structure, continuity, framing and the voice-against-captions check. It only advises; you still decide whether to approve.

## If the studio stops mid-work
Queued steps are saved with each video. After a restart, the step that was cut off resumes from where it got to and the ones still waiting run once, in order (with **Resume interrupted work by itself** on). Anything you stopped stays stopped, a YouTube upload is never repeated by itself, and nothing started this way can buy paid AI video.

## Monitor
**Runs & queue** lists every video with its parts: what is running, waiting, failed or needs your approval, scene and picture counts, and the money the studio's ledger has counted, with any charge of unknown outcome shown apart. Open a video for each scene and shot and the estimate of what is left. From here you can pause or continue a queue and remove a waiting step.

## Removing takes you don't need
On a video's **Takes** tab, a take that is not in use can be deleted (not while the file is locked; an approved one asks again). It goes to Library → Trash for 30 days. The Overview storage card shows how much the earlier takes use. Replaced or removed intro, ending and logo files are kept in a `previous` folder beside them.

## What the studio records about its AI calls
Every paid call's line in the spending ledger also notes which instructions (and which version) it used, what the context was built from, its size and a fingerprint, never the text itself. A video's prediction from the script check is kept as it was when you published it. **Guidelines** now lists every instruction the studio sends.

## How your videos are made
**Grow** has a card that counts, for each finished video: pictures redrawn and passed by the inspector, takes, time to approval, cost by the ledger and, once linked, what YouTube measured. It compares your later videos with your earlier ones, but only with five or more that have the figure; under that it says *not enough data*.

## Ideas, genres and the script check
- Each found story on **Grow** shows an **opportunity score** and what it is made of; anything not measured is said to be missing.
- **By genre and length** shows your own videos, with subscribers per 1,000 views; under 5 videos is marked low confidence.
- The script check can suggest a better line for a weak scene; **Use this line** swaps it, free. Your own scripts are never changed for you.
- Researched facts are labelled verified, interpretation, tradition, folklore or unverified.

## Audio checks
When the review copy is put together, the quality checks now also go through each scene's sound: lines missing or changed since recording, long silences, clipped voice or effect tracks, effects missing or starting after their scene, and music that is missing, unreadable or too loud. They report only; re-record or change what they name, then re-make the video.

## Voice against captions
**Voice & audio** has **Check the voice**: a speech model on your computer listens to every line and lists those that sound unlike their caption, with what it heard. It only flags; speech recognition makes mistakes, so listen before changing anything. It needs `whisper-cli` and a model file in `models/` (`ggml-large-v3-turbo-q5_0.bin`, 547 MiB), which the studio never downloads by itself.

## Voices

### 🎚 Single lines and takes
Under each scene on the voice step (and the **Voice & audio** tab), **Lines and takes** lists every spoken line.
- Change its **delivery** or **pace**, or write **Say it as** when the voice gets a word wrong. Captions keep your line. Pace costs nothing.
- **New take of this line** records only that line; the others are reused at no cost.
- Play the takes, **Use** an earlier one, and **Approve** the one you want: an approved line stays through every re-record of the scene. Editing the line's words, voice or delivery releases the approval.

The voice dropdown has **114 native Hindi voices** from Google's voice library (57 female, 53 male, 4 neutral, with regional accents: Awadhi, Bhojpuri, Haryanvi, Bundeli, Urdu) plus the 30 classic Gemini voices.
- **Grouping:** voices are grouped by **genre → gender**. Your video's genre comes first (⭐), then the other genres, then all Hindi voices by gender, then the classic voices.
- **Labels** show gender, age, accent and how the voice sounds, e.g. "♀ 54 · Awadhi — Mature, deep, velvety unhurried".
- **How voices are sorted:** Gemini rated every voice's fit for each genre once, from Google's descriptions. The library is cached in `workspace/voices.json` and refreshed weekly.
- **Hearing voices:** use **▶ Sample** / **▶ My script**, then **🎙️ Re-record whole voice-over** at any step.

## Background sounds

For every scene, the AI sound designer picks 1–3 background layers that match the genre and the scene's mood (e.g. wind + dark drone, then clock ticks, then a heartbeat at the climax). They're mixed under the narration and dip automatically while the narrator speaks.
- **Free sources:** 17 built-in ambiences generated by FFmpeg (wind, rain, ocean, night crickets, fire, city, dark drone, heartbeat, clock ticks, tension pulse, temple bells, om drone, warm/tense/magic pads, space hum, playful plucks), plus any royalty-free files you put in `assets/sounds/`. Folder and file names become the AI's tags, so name them clearly, e.g. `horror/creaky-door.mp3`.
- **Changing them:** use the **🔊** line on each scene (images, clips and review steps), **🔊 Re-pick background sounds**, or ask the Video Assistant. The **Background sounds** slider sets the overall level; 0 turns them off.

## 📈 Grow: the studio that learns what your audience loves

The studio has a team of agents. Each one does one job, uses the cheapest model that does it well, and feeds the next:

| Agent | When | What it does |
|---|---|---|
| **Strategist** | before research / script (or "🧠 Let BHIM plan it" on New video) | Studies the idea: what the viewer wants, the promise, the angle, genre (can choose it), length, narrator voice, 3 hooks, a retention structure with re-hooks, titles, thumbnail concept, next-video teaser. Every later step follows this plan. |
| **Script writer** | script | Attention-first: the first line is the hook (no greetings), open loops, a re-hook every 45-90 s, no filler, ends with a teaser. |
| **Impact predictor** | every draft | Scores hook, pacing, curiosity, clarity, emotion (0-100), predicts % watching at 30 s and average % watched, lists where viewers may leave - **Fix it** rewrites the draft. Calibrated against your real YouTube results. |
| **Storyboard editor** | shot planning | Picture = words; exactly who is visible (each person once); the real setting and its light sources (no lanterns in cars); varied shot sizes; the first picture is the hook. |
| **Picture inspector** | every picture | Fast check for duplicate people, wrong head count, props that don't belong, text, anatomy, wrong subject → redraws once automatically (🛠 Auto-fixed). Finds the faces/objects the editor punches in on. Recurring problems become studio-wide rules. |
| **Editor** | assembly | Each picture stays on screen while its own words are spoken (cuts on real pauses); long stills are cut between a wide shot and punch-ins on their focal points every 4.5-5.5 s. |
| **Launch check** | final approval | Judges the thumbnail at phone size and every title paired with it; redraws a weak thumbnail once; suggests the best title. |
| **Shorts editor** | Publish → Make Shorts | 1-3 vertical 9:16 Shorts (20-58 s) cut from the finished video, re-framed around focal points, captions burned in - no new pictures or voice. |
| **Analyst** | weekly (or Sync now) | Reads YouTube: views, % watched, retention curves mapped to scenes, click-through, search terms, comments, audience, competitors' outlier videos → channel health, what works / doesn't, lessons, what to make next, what to fix, experiments. |
| **Trend scout** | with every analysis | Google Search for what Hindi audiences watch now and upcoming events - works before YouTube is connected. |
| **Post-mortem** | 3+ days after publishing | Predicted vs real for each linked video, the scene where most viewers left, lessons. |

**The playbook** (Grow page) is what the studio has learned - per channel, plus studio-wide picture rules. Every
AI step reads it. Lessons come only from real results (YouTube, inspector) or from you; switch off or delete any.

**Connecting YouTube** (the sign-in stays on this computer and only talks to Google): signed in as the channel's
Google login, open [Personal mode](https://console.cloud.google.com/auth/overview/personal) and create a **Desktop
app** client (no domain or verification, and the sign-in doesn't expire after 7 days as it does for an app in
*Testing*). In that project enable *YouTube Data API v3*, *YouTube Analytics API* and *YouTube Reporting API*.
Download the client JSON, paste it on the Grow page and click **Connect YouTube**.

**More channels:** **＋ Add a channel** (Grow page or Settings). A channel on another Google login needs its own
Personal client, made while signed in as that login; each channel keeps its own, so adding one never signs out
another. For another channel of a connected login, choose **Same login as …**. The studio then syncs daily and
re-analyses weekly by itself. Click-through (impressions/CTR) arrives about 2 days after connecting. Optionally add
competitor channels (@handles) under Market watch. Link a studio video to its upload in the videos table if the
title changed (results then map to its scenes).

### 🛡 Content rules, story types and disclaimers

**Hard rule: nothing illegal under Indian law and nothing against YouTube's guidelines - ever.** Every agent that
plans or writes content follows one list (politics, religious/caste/communal conflict, recent or under-investigation
crimes and accusing real people, terrorism, anything sexual, children in harmful contexts, dangerous or illegal
instructions, misleading medical/financial claims, hate, defamation, graphic violence, copyrighted material,
superstition presented as fact…). The Strategist's plan, the story scout and every story brief return a safety
verdict with their normal output: a refused topic is never made (the video stops with the reason), "allowed with
care" adds the safe way to the instructions. Plans made before verdicts existed get one fast check.

Each video has a **story type** (New video → Story type; the Details card):
- **Scripture** (devotional / mythology): researched and fact-checked against the texts; sources named; differing
  versions mentioned; sacred figures never altered or mocked.
- **Inspired by true events**: ≈ 60% from the real events, ≈ 40% dramatised; names and identifying details of private
  people changed; nobody real accused; respectful.
- **Fiction**: 100% original.  **Factual**: researched explainers.
A **disclaimer clip** follows the intro (Hindi on screen + an English line, read by the narrator; the voice is made
once per wording and reused; an English video shows one English line and never reads it aloud): the story type's disclaimer, plus "for entertainment, we don't promote superstition"
for horror/fantasy and a viewer warning when the script contains violence or death (flags come with the script
review). The same disclaimer is added to the YouTube description. Defaults on Settings → Video defaults.

### ⚙ Settings - everything in one place

The Settings page holds every configuration, in accordions: Appearance · Video defaults · Cost & budget · AI models
& prices · Video engine · Growth automation · Storage & backups · Channels & YouTube (profiles and their YouTube
channel, connected channels, competitors, key status) · Usage & spend · Database · System check · Change history.
Each setting says when a change takes effect (**applies now**, **new videos**, or **after a restart**) and whether
it is the default or your saved value (with "reset to default"). Saved values live in the studio database
(`app_settings`, every change in `app_settings_history`) with a file copy (`workspace/settings.json`) and win over
`.env`, so nothing resets on restart. **A video keeps the settings it was created with** (its snapshot: script
check, picture inspector, subtitles), so changing a setting never changes a video already being made. API keys
stay in `.env` and are only shown as connected / missing. Per-video settings (voice, music, intro…) stay on each
video's page; channel profiles on the Channels page.

### 💰 Economy pictures (half price, same quality)

> **Economy is currently switched off.** Its billing protections are in place and accepted; switching it on again waits for the owner's authorization. Autopilot does not use it and the Doctor does not suggest it. The rest of this section describes how it works when it is on.

When you approve the test picture you choose **✅ Draw now** or **💰 Economy**. Economy sends every picture through
Gemini's **Batch mode**: the same model, prompts and references - identical quality - at **50% of the price**,
returned within minutes to a few hours (at most 24 h; a one-picture test came back in 2.5 minutes). The studio waits
by itself (leave it running); Stop cancels the batch; a restart continues waiting for the same batch instead of
paying twice; a picture the batch couldn't make is drawn the normal way; every picture still goes through the
inspector. The button shows the cost of both options. Changed your mind while it waits? **⚡ Draw now instead** (next to the progress bar) cancels
the batch and draws the pictures right away at the normal price; **Details → Pictures** switches a video between
economy and now for any later drawing (retries too). Pictures are ~75% of the spend, so this is the biggest saving.
Cost estimates also count Gemini's automatic discount on repeated prompt text (cached tokens at a quarter price).

### ⏱ Attention timing (learned)

How long a video, a scene and a picture should be, per genre and channel - from your retention data (length bucket
with the longest average view while ≥ 30% watched; the scene length and picture pacing that lose the fewest
viewers per minute) blended with the market (median length of the top videos of the genre in the last 30 days).
Your data takes over gradually (weight n / (n + 5) videos, n / (n + 20) scenes). New videos use it automatically:
scene length in the script, picture time and framing cuts in the edit; New video shows the recommended length with
its reasons. Grow → ⏱ Attention timing shows every number and why. It updates after every sync.

### 🗄 The studio database (Postgres in Docker)

`docker compose up -d` starts the studio's own Postgres (port 5434, this computer only; the password is generated
into `.env` as `STUDIO_DB_PASSWORD` / `DATABASE_URL`). It keeps the history the JSON files don't: YouTube videos and
their daily stats, retention curves, every scene's timing and pacing, per-scene retention, demand-map snapshots,
the AI cost ledger and each version of the attention model - so the studio can learn over weeks and months.
Migrations run at start-up; the studio keeps working if the database is stopped. To browse it in **Drizzle Studio**
(your Drizzle gateway on port 4983): add a PostgreSQL connection to
`postgresql://studio:<STUDIO_DB_PASSWORD>@host.docker.internal:5434/studio` (from inside Docker) or `127.0.0.1:5434`.

### 🧾 Everything is openable, with its evidence

Every insight, fix, idea, experiment, demand-map row and recommendation on the Grow page opens to show **why**: the
reasoning, the exact numbers it rests on (each with its source - a video, a report, the demand map, a measured
fact) and how confident the studio is. Numbers are never invented; with little data the confidence says "low".
**Fix next** is an accordion with a counter of unfixed items; open an item for its steps, expected impact and how
to verify it, then **Mark as fixed** (or Dismiss) - it disappears and doesn't come back unless new evidence appears.

## Videos in English

A channel and a video are either **Hindi** or **English**. You choose with the **Language** dropdown, on the channel's
page and on the New video page. Its styles are grouped by language: Conversational Hindi, Hinglish and Shuddh / formal
Hindi, or Clear global English and Storyteller English. Choosing a style chooses the language. A video made for a
channel starts with the channel's language, and keeps it: it can't be changed after the video is created.

In an English video everything is English:
- **Words:** research, script (spoken English, numbers as words, foreign names in plain Roman letters with a word of
  explanation), the review, titles, description, tags, thumbnail text, Shorts titles and the Video Assistant.
- **Voice:** voices that speak English (the classic Gemini voices, e.g. Charon). A native Hindi voice chosen by
  mistake is replaced, and the Advisor says so.
- **Screen:** English subtitles (`<video>.en.srt`), an English title card without a second line, and the disclaimer as
  one English line on screen, not spoken.
- **Upload:** YouTube is told the video and its audio are English.
- **Checks:** the free script check reads English (numbers as words, no Devanagari); the speech check listens in
  English. Learned script rules and the length correction are kept apart per language, so a Hindi habit never
  reaches an English script.

Your own script must be in the video's language: an English script on a Hindi video, or a Hindi script on an English
one, is refused before anything is made. Every instruction the AI gets has an English version on the
**Guidelines** page (the entries marked "(English)"); amending one changes only English videos.

Videos made before English arrived, and every Hindi video, are made exactly as before.

### 📊 What India watches (demand map)

Weekly (or **Refresh**), the studio reads YouTube India in Hindi (for an English channel: YouTube US in English, a
separate map) for every genre and emerging formats (AI dramas,
micro-dramas, dubbed dramas, AI-animated stories): the top videos of the last 30 days vs the month before, how many
videos were published (supply), demand (median views/day), momentum, winner-takes-all share and Shorts share, plus
India's most-popular chart. A market analyst explains each genre (rising / steady / saturated / declining / open),
the overdone topics and the fresh angles - feeding the Analyst and the story scout. About a quarter of the free
daily YouTube quota per scan. YouTube caps its "videos found" count at about 1,000,000, so supply is approximate for
the biggest genres.

### 🧠 How BHIM gets smarter

Measured facts (how much data the agents can learn from, what they learned, production quality, cost per finished
minute, missing permissions, and this computer's disk, memory and ffmpeg) plus an AI coach's ranked
recommendations, each with its evidence, steps, needs and expected impact - and the studio's "intelligence level"
with exactly what unlocks the next one.

### 🔎 Unique story ideas (Grow → Make next)

**Find unique stories** researches the web for little-known, specific stories that fit the channel - true incidents
from old reports and court cases, regional and village folklore, rarely told scripture episodes, archive and travel
accounts - avoiding the famous ones. Each idea is checked on YouTube: 🟢 open (almost nobody told it), 🟡 a few
videos, 🔴 crowded (many big videos); the least-covered come first. **Click an idea** for its full brief, researched
on the spot: the story in Hindi and English, timeline, people, facts with sources marked verified / reported /
legend / disputed, what will be made (titles, first line, structure, key scenes, length), expected impact (who,
why they click and stay, potential, risks, when to publish), similar videos on YouTube and how ours differs.
**Approve & start** creates the video with that research and plan on the selected channel.

### ⏱ Length rules and episodes

A video aims at **15 minutes or less** and is never longer than **20**. Anything longer is split at natural breaks
into parts of ≤ 15 minutes. By default the parts are **separate episodes**: each is its own video with the channel's
intro and ending, its own title card, a short recap at the start ("पिछले भाग में…"), a cliffhanger and teaser at the
end, and its own YouTube kit, thumbnail and launch check - publish each as soon as it's approved. Or choose **one
long video** (parts joined at the end). Switch on the long video's page while no part is approved.

### 🚀 Publish page

Everything of the selected channel that is **ready to publish** (with privacy / schedule / kids and Upload right in
the row, plus its Shorts), **almost ready** (waiting for your final approval) and **scheduled & published** (with
YouTube links). The sidebar shows how many are ready.

The whole studio also works on tablets and phones (☰ menu, stacked pages).

### 📺 The channel switcher

At the top of the sidebar: **All channels**, or one channel profile. Choosing a profile makes the whole studio show
that channel: Projects (and their counts and "Needs attention"), New video (starts on that profile), and Grow - that
profile's own YouTube channel, analysis, ideas, playbook lessons, market watch and report card. Each connected YouTube
channel's data and each profile's analysis are stored separately, so nothing mixes; the weekly autopilot runs per
profile. Link each profile to its YouTube channel on the Channels page.

### 📤 Uploading to YouTube

Publish tab → **📤 YouTube**: choose Private, Unlisted, Public or **Schedule** (a date and time; it goes public then),
and Made for kids (pre-ticked for the Kids genre). One click (with a confirmation) uploads the final video with its
title, description and chapters, tags, category, the video's language (Hindi or English) and the thumbnail; "altered or synthetic content"
is declared automatically. Each Short has its own 📤 Upload (as private). The upload is resumable: if the connection
drops, click again and it continues where it stopped; ■ Stop works between chunks. Afterwards the video is linked to
its project, so the Grow analytics map its retention back to the scenes.

- **Which channel:** connect every YouTube channel you run on the Grow page (＋ Connect another channel - pick the
  account or brand channel in Google's window). On the Channels page each channel profile chooses its **YouTube
  channel**; videos of that profile upload there. With only one channel connected it is used automatically.
- **Permissions:** read analytics + upload videos and thumbnails. The studio can't delete or edit your other videos.
  Uploads only ever happen on your click - never by BHIM or an agent.
- **YouTube's audit:** uploads made through a personal Google Cloud project that hasn't passed YouTube's free API
  compliance audit are kept **private** by YouTube. Request the audit with the
  [YouTube API Services form](https://support.google.com/youtube/contact/yt_api_form); until then switch videos to
  public in YouTube Studio when YouTube allows it.
- **Custom thumbnails** need a verified channel (youtube.com/verify). Pinned comments and caption files need a wider
  permission, so they stay on the Publish tab to copy.

## Your own script: content vs instructions

Before your script is voiced, BHIM sorts every line into what the audience should hear and what is an instruction for the studio: visual notes, sound or music cues, "whisper this", "(pause)", scene headings, or notes for the whole video. Instructions are used (for visuals, sound effects, delivery and scene breaks; whole-video notes go to the video's instructions) and are never spoken. Your words are never rewritten. The Script step shows **🧠 BHIM found N instructions**, so you can check them; if one should be spoken, add it to that scene's narration.

## Stopping work, and BHIM on every page

- **■ Stop** appears on every running or queued step: on the progress bar inside a video, on running project cards and on **Runs & queue**. It stops before the next paid AI call, keeps finished work and drops queued steps. **Resume** continues from the same point.
- **🧠 BHIM** (top bar, or ⌘J) is available on every page. Inside a video it is that video's panel. Elsewhere it is a drawer that can start, stop, resume, start the next part, merge, and change any video. Say "stop" or "रोको" to stop instantly at no cost. Approvals remain yours.

## Episodes (a story released part by part)

Each episode is its own video, with its own thumbnails and upload kit, that continues an earlier one. Create one with **New video → Next episode** (pick the video it continues), with **▶ Make the next episode** on a finished video, or with **＋ Next episode** next to the story on the Projects page.

What carries over:
- **The story so far:** a running summary of all earlier episodes, plus how the last one ended. The script opens with a short recap and continues from there.
- **Characters:** the same ids, names, descriptions and voices.
- **Look:** the same visual style. When a video is approved, its style reference and character sheets are kept in `publish/continuity/` for the next episode. Videos approved before this feature use their clean thumbnail as the style reference, and their characters are redrawn from the same descriptions.
- **Settings:** genre, channel, narrator, language and length, all still changeable.

An episode can itself be a long video (over 15 minutes); its parts inherit from the previous episode.

## Long videos (over 15 minutes)

One project makes a video of up to 15 minutes. Longer videos, up to 120 minutes in all, are made **in parts and joined into one video** (or published as separate episodes). Choose a longer length, or paste a longer script; the New video form shows how many parts it will use.

- A **🧩 main project** holds the whole video's settings: intro and ending, title card, channel and genre.
  - With your own script, it's split at paragraph breaks into balanced parts, words unchanged.
  - With a topic, the AI first plans an outline. Part 1 has the hook, the last part has the conclusion and like/subscribe line, and each part continues from where the previous one ended.
- **Parts are made one after another.** Each part is a normal project with all its approvals. On the main project, click **▶ Start part 2** once part 1's script is approved. Part 2 inherits:
  - the narrator, settings and pronunciation fixes
  - the characters' voices, looks and reference sheets
  - the approved style reference
- **When every part's final video is approved,** click **🔗 Merge all parts → complete video** on the main project: intro once, title once, ending once, and subtitles merged and re-timed. Then the YouTube kit (chapters across the whole video), thumbnails and Instagram/Status images are made for the complete video.
- **Afterwards,** the parts are kept (their scripts and research are also copied to `script/part-N/` and `research/part-N/` of the main project). To change one, open the part, **Re-open for editing**, approve it again, then merge again. One channel applies to the whole long video and all its parts.
- **Deleting:** delete the whole video from the main project; a single part can't be deleted on its own.

## Your own script

Tick **📝 I have my own script** on the New video form and paste it. BHIM also accepts a script pasted into its prompt box (long messages are saved as a file in the chat).

**What stays yours:** every word is kept as written, in order. The only change allowed is writing digits as spoken Hindi (2025 → दो हज़ार पच्चीस). The app checks how many of your words survived and shows it on the script step, e.g. "100% of your words kept".

**What the AI adds:**
- the scene breaks
- who speaks each line: text in quotes, or after "X ने कहा", goes to that character's own cast voice; words like "उसने कहा" stay with the narrator
- delivery, sound effects where the text describes them, room sound, and the visuals

If a part can't be adapted without losing words, that part is narrated exactly as written.

**Length and limits:** the length is measured from your script at the genre's speaking pace. Over 15 minutes, it's made in parts (see *Long videos* above), up to 120 minutes. Research is off by default, since your text isn't rewritten.

**Your original:** it's kept in `script/source-script.md`. **🔁 Re-adapt** applies your feedback (e.g. "more sound effects", "give the guard's lines to a separate voice") without changing your words.

## Dialogue, character voices & sound effects

Scripts are written as a sequence of **beats**:
- **Narrator lines.** The narrator tells the story.
- **Character lines.** The narrator hands over to a character, who speaks in their own voice, and takes back on the next narrator line.
- **Sound effects at exact moments.** Thunder as lightning strikes, a door creaking, footsteps, a sword clash…

Story genres get real dialogue in key moments. Factual genres stay mostly narration and never put invented words in a real person's mouth.

- **Casting.** When the voice-over is recorded, the AI picks a voice for each speaking character from the voice library. It matches gender, age (child → youngest, brightest voice; old sage → older, deeper voice), personality and genre, and keeps every character different from the narrator and each other. Change any voice in **🎙️ Voice settings → 🎭 Character voices**: **▶ Hear** plays one of that character's own lines, and **Use & re-record** re-records only the scenes where they speak. **🎲 Re-cast all with AI** starts over.
  - The library's voices are aged about 20–65, so a child or a very old character gets the closest available voice.
- **Delivery.** Each line can have a delivery: whispering, gasps, crying, menacing, scared, mysterious… These were tested live; only deliveries the speech model actually performs are offered. The narrator stays one calm storyteller, with gentle deliveries only. The model sometimes *says* the direction word instead of performing it, so every directed line is checked by listening and re-recorded without the direction if needed.
- **Space.** Each scene has an acoustic space (outdoors, small room, big hall, temple, cave). Characters' lines get that room's echo; the narrator stays dry, as in film and audio drama.
- **Sound effects** come from:
  1. your own files in `assets/sfx/`, named by what they are, e.g. `thunder-crack.wav`
  2. effects found earlier (`assets/sfx/_found/`)
  3. free online libraries, with licences safe for monetised YouTube:
     - **Freesound**, CC0 only, with a free `FREESOUND_API_KEY` in `.env`. Strongly recommended: by far the biggest and best library.
     - **Wikimedia Commons**, public domain, CC0 or CC BY. CC BY sounds are credited automatically in the YouTube description and `production/credits.md`.

  Gemini **listens** to every downloaded candidate, picks the best one and the exact seconds of the sound, which is then cut, faded and level-matched. If nothing clean is found, the effect is skipped (never a wrong sound) and marked *not found* in the editor. They're mixed on their own track above the ambience, which doesn't duck them. The **Sound effects** slider sets their level.
- **Editing.** In the script step, and in **✏️ Edit** on any scene later, each scene is a list of rows:
  - each row is **Narrator / a character / 🔊 Sound effect**, with a delivery, the Hindi text, or the effect's description, volume and *hold* (seconds it plays alone before the next line)
  - rows can be moved with ↑ ↓ and removed with ✕
  - **＋ Line** and **＋ Sound effect** add rows

  Subtitles are timed per spoken line.

## Cinematic title

With **🎬 Show the video's title after the intro** on (in **🎙️ Voice & output settings**; on by default), the Hindi title appears over the opening of the story right after the intro. The English title sits small underneath. The title animates in, holds for about 4 seconds, and fades away while the story continues.

Each genre has its own font, colours and motion:

| Genre | Font | Look and motion |
|---|---|---|
| Devotional | Yatra One | saffron gold, slow rise |
| Educational | Baloo 2 | clean white, blue glow |
| History | Rozha One | antique gold serif |
| Horror | Jaini | blood red, flickers in and out |
| Mystery | Eczar | pale silver, teal glow |
| Fantasy | Amita | gold calligraphy, violet glow |
| Sci-Fi | Sarpanch | cyan neon |
| Comedy | Kalam | bouncy handwritten pop |
| Kids | Modak | bubbly yellow pop |
| Motivational | Khand | bold white, orange glow |

You can type different title text, and **▶ Preview title** renders a 7-second sample over your first image. The Video Assistant can turn the title on or off too. Changing it marks the review copy out of date, so re-assemble.

The fonts are free Google Fonts (SIL Open Font License, fine for monetised videos) in `assets/fonts/genre/`. The Hindi is drawn with Pillow, which needs FriBiDi (`brew install fribidi`); without it the title card is skipped and logged.

## Intro & ending videos

The final video is **intro → generated video → ending**.
- **Defaults:** on the *New video* page, upload a default intro and ending once. Every new video uses them automatically. They're stored in `assets/branding/`.
- **Per video:** the **🎬 Intro & ending** card in each project lets you pick *my default*, *this video's own upload* or *none*. The ending can also be *same as the intro*. When you upload, tick **also make it my default** to save it for future videos.
- Any size or shape is fitted to 16:9 at 1920×1080, and videos without sound get silence. The `.srt` captions and YouTube chapters are shifted by the intro's length.

## Thumbnails

When you approve the final video, two copies are made in `publish/`:
- `thumbnail.jpg`, without text.
- `thumbnail-title.jpg`, with the video's Hindi title drawn by the AI. The app reads the text back to check the spelling and retries up to 3 times. You can change the text and redraw it on the final page.

Ready-to-share copies for social apps are made in `publish/social/`, each with and without the title:
- `instagram-post.jpg`: 1080×1350 (4:5), Instagram's recommended feed size.
- `story-status.jpg`: 1080×1920 (9:16), for WhatsApp Status, Instagram Story and Reel cover.

The AI recomposes the YouTube picture for each shape (extending the scene, not cropping it) and keeps faces and text out of the top and bottom, where the apps show their buttons. Redrawing the title redraws all versions. Finished videos made before this feature get a **📱 Make Instagram & WhatsApp Status versions** button.

If the AI can't spell the title correctly, the app draws it locally instead. That needs FriBiDi for correct Hindi letters: `brew install fribidi`.

## Packaging lab and autopsy

**Publish tab.** The publishing kit suggests three thumbnail ideas, each with what it bets on. **Draw (paid)** makes one picture and asks first; **Use** puts it in place and keeps the old one. Nothing changes on YouTube: upload it there yourself. *What was in use, and the figures then* lists each version with its views and click-through at that moment; it is a record, not a controlled test. **After this video** gives follow-up ideas, moments for Shorts and an ending line.

**Grow → Your videos → Autopsy** sets one video against the median of your others of the same kind (at least 3). "Not available" means YouTube gave no figure.

**Guidelines** ends with YouTube's own rules the studio relies on, each with its page and the day it was read.

## Predictions, proposals and search

**Grow → Predicted against real** shows how far the script check's "share watched" was from YouTube's figure, and over how many videos. From 10 videos the script step also says what to expect, when that correction would have helped before.

**Guidelines → Keep as a proposal** holds a change without using it. **Test** (two paid calls) tries the current and proposed text on one fixed question; **Approve** puts it in use; **Dismiss** drops it.

The ranking model on Grow stays off until 100 videos are linked, and after that unless it beats your usual figure.

## Calendar, other channels and questions

**Grow → Content calendar** is your plan: add, edit, remove, and pick the studio video for an entry to see its status. **Suggest from found stories** costs nothing.

**Grow → Market watch** shows each watched channel's public subscribers and uploads and how they changed. It updates at a sync, at most every 12 hours.

**Grow → Ask about your channel** answers from what the studio has stored and names the records used (one paid call a question). A point without a record is left out. Read the record before acting on it.

## Downloads

Every project has a **⬇️ Downloads** card. It lists every file, grouped by folder (final video, subtitles, thumbnails, YouTube kit, research, script, voice, images, clips and so on), with single-file downloads, one ZIP per folder, or **Download everything (.zip)**. All files stay available after approval; they're deleted only when the project is deleted.

## Video Assistant (chat panel)

The **💬 Video Assistant** panel on the right of every project changes the project from plain instructions, in Hindi or English. You can attach files to a message with 📎, by pasting, or by dragging them onto the panel.

- **Changes it makes directly:** voice, pronunciation fixes, music volume, subtitles, target length, audience, language style and requirements. It can also edit script scenes (in the script stage), the visual style, characters and shot prompts.
- **What it does with files:** an **image** can become the style reference for every image, a character's design, or a replacement for any shot's image. **Audio** becomes the background music. A **PDF or text file** is read, and its key points are added to the requirements.
- **What needs your click:** anything that approves a step, rejects or regenerates something, assembles the video or deletes files appears as a **✓ Do it** button. The assistant can't pass an approval gate by itself.

Uploads are kept in `uploads/` until the project is deleted.

**Takes.** Every picture, voice line and clip the studio generates also gets a file of its own under `takes/` in the project. A redraw, re-record or rejection never writes over or removes it; a file made before this existed is copied there before it is replaced. Look at earlier takes in the Library's Files list (voice takes are under `takes/audio`). They stay until the project is deleted and cannot be removed one by one yet, so projects use more disk over time.

**Comparing and protecting takes.** The **Takes** tab shows every take of a picture, clip, scene voice-over or character sheet side by side.
- **✓ Approve / ✖ Reject** marks a take without changing any file.
- **↩ Use this take** puts an earlier one back, exactly as it was; the one it replaces is kept.
- **🔒 Lock** protects what is in use: nothing redraws, re-records, replans or replaces it, including Resume, Autopilot, the Video Assistant and BHIM, until you unlock it here.
- Redoing something you approved asks you first. Autopilot and the assistant cannot say yes for you.

**Working with BHIM.** The Video Assistant is the project's quick editor. BHIM (the studio manager on the Dashboard) runs the whole agent team. When you ask the assistant for something its own tools can't do, it hands the task to BHIM. Examples:
- editing an image while keeping the rest of it the same
- a custom thumbnail or logo
- music, ambience or voice clips
- a custom intro
- research
- captions, social posts or translations
- documents, spreadsheets or calculations

BHIM works in a chat linked to the project (named "🎬 project title" on the Dashboard). Its plan, progress, results and files appear in the Video Assistant panel, with an **Open BHIM chat ›** link.

BHIM's agents can:
- read the project (`video_project_info`)
- copy its images, audio or video into the chat to edit them (`import_from_video_project`)
- apply results back to the project (`apply_to_video_project`): for example, use an edited image for a shot, use a track as the music, or set the intro

They apply results by instructing the project's Video Assistant. Approvals, redraws, re-assembly and deletions still wait for your **✓ Do it**, and the Video Assistant never hands work back to BHIM from these requests. From the Dashboard you can also ask BHIM directly, for example "make the thumbnail of my पहाड़ की रात video more dramatic".

## 🧭 Advisor

Every project page shows the **Advisor**: what you may have missed, what looks wrong, and a one-click fix where there is one. It suggests; it never approves, blocks or spends anything.

- **Free checks, every time you open a project:**
  - **Script vs length:** a script far longer or shorter than the length you asked for, with an "Ask for a longer/shorter draft" button.
  - **Unchecked facts:** a factual genre with research skipped.
  - **Pronunciation:** English words the Hindi voice may mispronounce.
  - **Very long scenes,** where one picture would stay on screen too long.
  - **Voices:** speaking characters without a voice, or with the narrator's voice.
  - **Failures:** failed images (Retry), a failed or paused step (Resume), failed quality checks.
  - **Out-of-date video:** the video is older than your edits (Re-make, free).
  - **Long videos:** the next part can be started, or all parts can be merged.
  - **Studio-wide:** the AI-video cost, the "Made for kids" reminder, low disk space, the budget, no channel chosen.
- **AI check of each script draft:** one light text call per draft. It flags claims the research doesn't support, safety and YouTube-policy risks, a weak hook in the first 15 seconds, pacing, unnatural Hindi and likely mispronunciations. Turn it off with `AUTO_SCRIPT_REVIEW=false`. After editing a draft, use "Check this draft again" to run it once more.
- **Fixed automatically:** safe, mechanical mistakes are corrected instead of failing, and shown as 🔧 so you know:
  - **Voice or genre:** an unknown one is replaced by the genre's best.
  - **Channel:** a channel that no longer exists is dropped.
  - **Length:** a missing length is set from the channel's default or 3 minutes; a length that doesn't match your own script is set from the script.
  - **Settings:** out-of-range volumes are clamped, and blank pronunciations are removed.

## 💰 Spend and saving money

Every Gemini call is recorded with its tokens and an estimated price. The **💰 Spend** page shows the month by type, step, video and day, and each project shows its own "AI spend so far". Prices come from `PRICE_*` in `.env`; your Google bill is the exact figure. Set `MONTHLY_BUDGET_USD` for a reminder when you pass it; nothing is ever stopped.

Built-in savings that never limit you:
- **Approve before you spend:** nothing expensive runs before you approve the step before it, and the free stills mode is the default.
- **Voice reuse:** when a scene is re-recorded after an edit or recast, lines whose text and voice didn't change reuse their recording. **Re-record** still gives completely fresh takes.
- **Cheaper model for light tasks:** set `GEMINI_FAST_MODEL` (sound design, prompt fixes, script review).
- **Long videos:** part 2 onward reuses part 1's character sheets, style and voices.
- **Rate limits:** at most `GEMINI_MAX_PARALLEL` calls run at once across all projects, so they don't trip Google's rate limits and pause.

## 🗑️ Trash, backups and the System check

- **Delete moves to the trash.** Restore from **🗑️ Trash** for 30 days; after that it's removed for good. A long video goes and comes back with all its parts.
- **Daily backups** (zip files in `backups/`, or `BACKUP_DIR`):
  - **Included:** scripts, research, project records, YouTube kits, channels, spend history and BHIM chats.
  - **Not included:** images, audio, video and your API keys.
  - **Where to keep them:** point `BACKUP_DIR` at another drive or a synced folder.
  - **Running one yourself:** **🩺 System check → Back up now**.
- **🩺 System check:** confirms the API key, `.env` privacy, FFmpeg, subtitle burning, Hindi text shaping, disk space and the BHIM sandbox, with the fix for anything missing.
- **Errors:** a failure shows a short error id. The details are in `logs/app.log` (never shown in the browser).

## Project folder

```
projects/how-owls-hunt-at-night/
  project.json      ← the app's record of everything (kept)
  PROGRESS.md       ← readable production log, checklist & approvals (kept until the project is deleted)
  research/         sources.md, research-notes.md            (kept)
  script/           script-draft-NN.md, script-approved.md   (approved version kept)
  audio/            scene-001.wav …, lines/ (reusable line recordings)
  images/           char-*.png, image-test-NN.png, scene-001-part-001.png …
  video/            video-test-NN.mp4, scene-001-part-001.mp4 …
  production/       scene-plan.md, quality-checks.md         (kept)
  takes/            every generated take, never changed       (kept until the project is deleted)
  work/             intermediate files                        (deleted)
  publish/          <name>.mp4, <name>.hi.srt, thumbnail, youtube-metadata.md/.json  (kept)
  log-archive.jsonl ← older log entries (project.json keeps the latest 300)
```

## Background music
Put an `.mp3` in `assets/music/` to use it for every video, or in a project's folder for that video only. It loops, ducks under the narration and fades out at the end. Use royalty-free music, such as tracks from the YouTube Audio Library.

**Music rises in intense pauses.** In a tense, frightening or climactic scene, the music rises in every pause of at
least 0.8 seconds between lines (6 dB by default), and is back under the voice before the next word. A scene counts as
intense from its mood on **Voice & audio** (dread, terror, suspense, a reveal, a battle…), from lines said urgently, in
fear or with menace, and from a loud sound effect given its own pause. Calm scenes are mixed as before. Change the
amount, or set 0 to switch it off, in **Settings → Video defaults → Music rises in the pauses of intense scenes**. Each
video keeps the value it was created with; videos made before this setting keep their old mix. Free (no AI call).

## Optional upgrades
- **Free vs paid video:** `VIDEO_MODE=stills` (default) costs nothing. After you approve the images, each one gets a smooth zoom or pan synced to the narration, and the test-video and clip steps are skipped. Set `VIDEO_MODE=ai` to animate every image with `VEO_MODEL` instead; this is paid and needs billing on your Google AI Studio project.
- **Video engine:** `VEO_MODEL` can be a Veo model (`veo-…`) or Gemini Omni Flash (`gemini-omni-1.2-flash`). Omni animates each approved image through the Interactions API and accepts clips of 3–15s, so you can add longer lengths to `VEO_DURATIONS` (e.g. `4,6,8,10`) for fewer shots per scene.
- **Burn Hindi subtitles into the video:** your ffmpeg needs libass.
  `brew tap homebrew-ffmpeg/ffmpeg && brew install homebrew-ffmpeg/ffmpeg/ffmpeg`
  The app detects it automatically. Until then you get an `.srt` file, which YouTube accepts as captions.
- **Hindi text on thumbnails:** this needs Devanagari text shaping. It turns on with the ffmpeg above, or after `brew install fribidi`.
- **Smoother shot transitions:** set `VEO_USE_LAST_FRAME=true`.
- **Cheaper drafts:** use a Veo "fast" model and `VEO_RESOLUTION=720p`. Switch to 1080p for the final version.

## How the timing works
Each scene's Hindi narration is recorded first and measured. For example, 19s of speech plus a 0.5s pause gives `ceil(19.5 / 8) = 3` shots of 8s each. The joined clips are then trimmed (or the last frame is held) to match the narration exactly, so the picture and the voice always stay in sync.

## For developers

```
make test    # all tests - every AI call is faked (free, no key needed), FFmpeg and files are real
make lint    # ruff: errors, likely bugs, security
```
The code layout, request flow and conventions are in [docs/ARCHITECTURE.md](ARCHITECTURE.md). GitHub Actions runs lint and tests on every push.

## Notes
- All prompts sent to the image and video models are in English, and they tell the models never to draw text, because AI models can't write Devanagari reliably. Hindi only appears in the voice, the subtitles and the thumbnail text.
- When you upload, set YouTube's "Altered or synthetic content" option to **Yes**.
- Fonts: Mukta (SIL Open Font License, see `fonts/OFL.txt`).
