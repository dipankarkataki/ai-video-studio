# Changelog

## Unreleased — Tracking, failure reasons and agent memory

- **Nothing the studio starts by itself pays without your yes.** A video's Autopilot, automatic resume and paid video requests now need the same per-step approval as commissioned work; the background growth sync no longer runs the analysis or the demand map (start them on the Grow page), and the weekly voice-library refresh waits for you to rate new voices.
- **Talking shots** (Settings → Video defaults, off until you switch it on). Under a shot where a character speaks, **Make talking clip** shows the words and the price; on your yes, Gemini animates that picture saying them, its sound is thrown away, and the picture is retimed to the character's own studio voice (free, on this computer). The video holds the picture until the words, shows the clip while they are spoken, then carries on. Long lines are split at sentences. A weak lip match is flagged; **Show the picture instead** sets a clip aside; new clips never overwrite earlier ones. Allowed in still-picture mode, one confirmed clip at a time; work the studio resumes by itself never buys one.
- **Fixed: AI clips are cut to their words.** Clips were joined end to end at up to 8 s each, so pictures changed seconds away from their lines. Each clip is now on screen while its own line is spoken (trimmed, or carried on with a slow push into its last frame), as stills already were; stand-in stills and previews in AI mode too. Free. Finished videos are not rebuilt.
- **Vertical stays vertical everywhere.** In BHIM's chat tools, editing a tall picture cropped it to wide, a video made from tall pictures was built wide (a slice of each, hugely enlarged), and new pictures defaulted to wide; each now takes the right shape. In the Video Studio the shot planner is told the frame is tall (not only in the notes), stills tilt and zoom instead of panning sideways, pictures are framed with room around heads and lit to read on a phone, and a clip that came back wide is left out in favour of the still (the clip is kept).
- **Fixed: BHIM's paid AI clips were always wide.** The `animate_image_ai` tool never told the video model the frame shape, so a vertical picture came back as a 1280×720 clip (7 clips, about $3.50, on one chat). It now takes the shape of the picture.
- **Videos for your channel are made in the Video Studio, not by hand in a chat.** BHIM's planner and the Creator agent were told "a quick short video: assemble it yourself", so a 60-second vertical drama was built from loose files in the chat and never appeared in the Video Studio. Any story, drama, episode or YouTube video now goes through `start_video_project`; chat-made videos are for one-off clips and demos only.
- **Agents are told to size the work to the output:** a 60–90 s script is one page, not a 7,000-word production bible; one regeneration at most per picture; no paid animation until the picture is accepted; stop on a clip of the wrong shape.
- **Video Studio page (sidebar, and a button on New video):** every video being made, waiting for you, queued or stopped, with its step, progress and the BHIM chat it came from; Stop, Resume and Open from one place, refreshed live. A video BHIM starts is tagged with its chat, and the chat gets the link the moment the video is created (it used to arrive only when BHIM finished, as an address that reloaded the page).
- **No narrator:** New video → *Who tells the story* → only the characters speak; the story is written as dialogue, the disclaimer is not read aloud, and you are told if any narrated line remains.
- **Shot like a film (new videos):** nobody poses into the camera, people are caught doing things, conversations are covered shot by shot, pictures are asked for as film frames, and one gentle grade and grain finish the video. Settings → *How videos are shot*. Videos made before are unchanged.
- **Fixed: a long English line under the title ran off both sides** of a vertical video; it now wraps.
- **Titles your way:** a box under the title takes your own criteria and asks for new ones; Settings → Video defaults → *How titles should sound* (no time openings or question titles by default) is told to the AI whenever it writes a title and outranks learned title lessons; the title writer now sees the whole story, not the opening of four scenes.\n- **Security: links in BHIM's replies and research sources open only web pages.** A `javascript:` link written by an AI or a web page was rendered as it came; it now goes nowhere.
- **Media backup (Settings → System check, storage & backups):** copy videos, pictures, audio, books and backups to an external drive; only new and changed files, nothing deleted there, keys and sign-ins left out. The daily zip now also keeps the Knowledge library's text.
- **Cheaper research and story splitting:** agents are given only the sources their facts cite; finding where stories begin sends the start of each line, not all of it.
- **AI output is checked for what can be counted:** a wide clip on a vertical video is reported as it arrives; a cooked story of the wrong length or language is marked.
- **A refused page or story no longer stops a whole book** (the AI's safety rules): the rest is processed and what was left out is named.
- **Story books are processed into separate stories:** upload → typed out if scanned (a few pages a call) → split where each story begins → checked in code → each story summarised with its ingredients → saved as files and in the new database tables `storybooks` and `book_stories` (migration 007, additive) with full-text search. Automatic up to an estimated $1 a book, otherwise on a click; every finished piece is saved and never paid for twice.
- **Story Library (sidebar):** add your story books (PDF, Word, text); each is read once into characters, themes, conflicts, settings and twists; tick ingredients from any books (or Surprise me), choose length and genre, and one new story is cooked from them, then sent to New video as your own script. Each book carries your rights: a copyrighted or unsure book gives ideas only (no names or lines reach the writer), and the story is checked for that book's names and for runs of copied words. Reading and writing are AI calls made only on your click, with the price shown first. Books are included in studio backups.
- **Word index for the library:** searches read no texts any more. SQLite full-text search (built into Python, one file `workspace/reservoir/index.db`, no database change, no AI) indexes every passage with the same Hindi/English word handling as before; it is brought up to date before each search and rebuilt if deleted. A search takes about 0.03 s, including questions that fit no shelf (about 3 s before). The first build takes about 8 s and the file is about 260 MB.
- **The library is filed in shelves, and searches are much faster.** Every saved item gets a shelf and sub-shelf (Scriptures, Astrology, Himalayan places, Folklore, Ayurveda, Film & AI craft, YouTube growth, News), its main topics, a short summary and bullet points taken from its own text (no AI call, no cost). A search looks on the fitting shelves first, ranks their cards, reads only the best items, and fills any missing slots from the rest of the library. A search of the 727-item library took 464 s; it takes 0.1–0.4 s. Move an item to another shelf on the Knowledge page and it stays there; BHIM's `search_library` can name one shelf.
- **Fixed: library search recounted every word for every passage,** so it grew with the square of the library and took 7 minutes (BHIM's research waited on it); it now counts once.
- **Claude can run the studio:** an MCP server (`scripts/studio_mcp.py`, registered in `.mcp.json`) lets Claude Code or Claude Desktop look, make videos, approve steps, instruct BHIM and use every other feature, through the running studio on this computer only.
- **Earnings page (sidebar):** revenue as YouTube reports it (needs one reconnect, and only for channels in the Partner Program), and the road to monetization: subscribers, watch hours, Shorts views and uploads against each tier (including the doubled figures from 1 Feb 2027), with a date at your current pace, what one more video brings, and the requirements you tick yourself.
- **Vertical and horizontal videos are learned apart:** predictions against results, attention timing, length and pacing lessons and recent results only use videos of the same shape. A vertical video up to 3 minutes counts as a Short.
- **No long video needed:** complete a long video with its parts, without joining them (undo any time). "Needs you" no longer shows the same button twice.
- **Vertical videos (9:16) are now the default.** Settings → Video defaults → Video orientation; a channel profile can set its own, and New video can change it for one video. Pictures, AI clips, captions, title card, disclaimer and thumbnail all take the video's shape. Videos made before this keep 16:9. A horizontal intro or ending is left out of a vertical video, and the checks say so.
- **Shorts captions are visible.** Fixed: the captions burned into Shorts were placed above the top of the picture.
- **Long thumbnail titles fit.** Fixed: when the studio lettered a thumbnail itself (the AI having misspelt the Hindi), a long title ran off the top and bottom. It now shrinks and wraps until it fits.
- **Longer watch time:** one hard term per scene, no chapter numbers aloud, no second teaser; every video runs a short disclaimer, the story, then your intro and ending, and scripts must open on the hook, never on a recap or part number.
- **Sound:** soft studio music when you have no music file (made locally, yours used first), at least one effect per scene, a free fallback for effects not found, a narration speed setting, and faster horror narration.
- **Knowledge library:** pages and PDFs that research cites are saved (robots rules obeyed; login, paid and no-copy pages stay links), your books can be added, and research searches this before the web.
- **Create full video:** the parts of a long story are joined only when you click. Separate episodes can be joined too, with one intro and one ending; Autopilot no longer joins by itself.
- **More honest predictions:** the script check's "share watched" is corrected with your own YouTube figures (from 3 videos with 50 views), and the checker also looks for things that lose viewers.
- **Fewer rewrites:** the script writer is told to avoid the problems you kept asking it to fix.
- **Uploads no longer fail on tags:** tags are counted the way YouTube counts them (spaces and commas included) and trimmed to its 500 before upload.
- **No more rewrite loops:** a paid fix is offered once per point; a rewrite that changes nothing is not saved or re-checked; the checker is told what the studio writes itself (episode titles, the closing "next part" line); and a suggestion about a scene you have since changed has no button until you check again.
- **Episodes are named like a web series** ("Series | एपिसोड 2: Episode name"), and the episode number is no longer dropped from titles.
- **One thumbnail, with the title in it.** No separate clean copy is drawn, and on Publish you can switch to any earlier or added picture.
- **Choose the picture style** (realistic, anime, hand-painted anime, 3D, cartoon and more) on New video, in a pop-up before the first picture is drawn, or later under Details. The styles that suit the genre are marked; Auto keeps the genre's own look.
- **Content calendar, watched channels over time, and Ask about your channel** (answers from stored records only, each point cited).
- **The studio learns from its own misses:** predictions are compared with real results and corrected when that helps, instruction changes can be kept, tested and approved, and knowledge can be searched.
- **Autopsy, packaging lab and fuller YouTube figures:** compare any video with your usual, try three thumbnail ideas (drawn only when you click), and read YouTube's own rules with their dates.
- **Idea scores, genre figures, line rewrites and fact labels,** with no new AI call.
- **Production learning on Grow:** how each video was made and whether that is improving, only when there are enough videos to say.
- **Every AI call can be traced** to its instructions and versions, context, tokens and cost; predictions are kept as published; all prompts are on the Guidelines page; BHIM's agents now know the channel they work for.
- **Resume never buys what you turned off.** Fixed: resuming before the first script ran web research on a video made without it, and resuming an interrupted merge wrote a script for the long video itself.
- **A whole 18-minute production is rehearsed** with a fake Google and five forced stops (`scripts/rehearsal.py`).
- **Delete takes you don't need** (to the Trash, restorable) and see what takes use. Replaced intros, endings and logos are kept. Two writers can no longer collide on a YouTube data file.
- **Monitor on Runs & queue:** every video, part, scene and shot, its queue, and its cost by the ledger.
- **Pause and tidy the queue.** Hold what is waiting, remove one waiting step, and an identical step is never queued twice. A picture step that waited through a restart draws only what is still missing.
- **Queued steps survive a restart** and run once; stopped ones stay stopped.
- **Production report before final approval:** one verdict and every open point on the review step.
- **Music per scene** from your own files, chosen by you or matched by mood, with the source and licence noted for each file.
- **Voice against captions** (off until you add the speech model): lines that don't sound like their caption are listed.
- **Audio checks on every review copy:** missing or changed lines, long silences, clipping, effects and music. Free, run on your computer.
- **Takes for single dialogue lines.** Delivery, pace and pronunciation per line; compare, use and approve takes. Approved lines survive a re-record; unchanged lines cost nothing (they are no longer listened to again either).
- **Shot size, angle and place are planned with each shot,** and repetitive framing is listed per scene on the Continuity tab. No extra AI call.
- **Screenplay structure for long stories.** Three acts and timed turns are given to the script writer and checked by the script review, in the same two calls. The script step shows the plan and what the draft does before you approve.
- **Continuity report.** A new tab on each video lists what differs, by shot, character and place. It never changes a picture and costs nothing. The test picture's inspection is now kept (it was dropped).
- **Saved outfits, places and props.** Name them once per channel; the shot planner picks them by name in its usual call. A named variant is a deliberate change (the picture checker is told, so it doesn't pay for a redraw); anything else uses the usual look. The channel page now fits beside the BHIM panel.
- **A character library per channel.** Save a video's characters and use them again with the same sheets and voice, at no extra cost.
- **An economy picture batch can no longer make you pay twice for a picture, and economy batches are switched off for now.** A waiting batch is collected before anything else is drawn, pictures it returned are never asked for again (even if the batch failed or the studio stopped half-way), and cancelling one always asks first. Verified with a fake Google only.
- **You approve a spending amount per video.** With **Stop at the budget** on, no paid step runs for a video until you approve a total on its page (or when you create it), and nothing is sent that could pass it. Autopilot and agents can't approve. With the switch off nothing changes.
- **Uncertain charges can be settled.** Settings → Usage & spend lists them; after checking Google's billing you record what it shows. Earlier lines are kept.
- **The New video page shows the cost before anything starts,** and Resume shows the price before it makes paid AI video.
- **See what a video is likely to cost.** A video's Overview tab has a **Cost estimate** panel: minimum, likely and maximum, by step and scene, and how your limits apply. It reads only: it sends nothing and changes nothing. These are estimates from your own past calls and the prices in Settings, not Google's bill.
- **Spending can now be capped, if you switch it on.** Settings → Cost & budget → **Stop at the budget** (off by default). When on, a paid call is not sent if it could pass the monthly budget, the limit for one job ($25) or an agent's budget; the step pauses and says why. Limits are on the studio's estimate, not Google's bill.
- **A lost answer now counts as spent.** Every paid call is written down before it is sent, at the most it can cost, and corrected when the answer arrives. A timeout, server error, rate limit or cancelled economy batch leaves it counted.
- **A paid AI video request is never sent twice by accident.** A dropped connection, timeout or server error now marks the shot "may have been charged" and waits for you; the Google library's own repeats are switched off for video. An error raised before anything is sent is recorded as not charged.
- **Only you can start paid video after an interruption.** Work the studio resumes by itself (any step, or a chat) can't buy a clip; it pauses until you press Resume. Free steps still resume.
- **Your clips and finished videos stay.** Rejecting a picture, removing a scene or making a clip again keeps the earlier clip in `video/kept`. Re-making a video uses the clips you already have, even in still-picture mode, and replaces a finished video only when you confirm; the old one is kept in `publish/previous`.
- **Videos are matched to their channel again.** With a channel selected, the studio saw none of its own videos, so retention never reached scenes. Uploaded episode parts are now included.
- **A link is never guessed.** A similar title is only suggested on Grow, for you to confirm. Removing a link clears only what was worked out from it.
- **Catch-up reviews no longer run by themselves.** Grow shows how many are due and the most they can cost, with a button.
- **Pacing needs enough videos.** Scene and picture time are learned only from 5 linked videos up (provisional until 10), each video counting once; below that the defaults stay.
- **Grow shows how fresh the YouTube data is** and what is missing. YouTube files are readable by you only.
- **Parts always say which part they are.** Every episode gets **भाग N** on its title, thumbnail and YouTube titles, and a short closing line pointing to the next part if the script has none. No "this is part N" line is added at the start: it cost viewers, and the app kept putting it back after the check asked for it to go. A line that names the wrong part ("watch episode two" at the end of episode two) stops approval and Autopilot until you edit it. No AI cost. Videos already finished are not changed.
- **An English script is not narrated.** Pasting English as your own script is refused with what to do instead (Hindi and Hinglish scripts are unaffected). A script call that ran out of room while thinking now retries with more instead of failing.
- **Research stops when there is enough.** In a BHIM chat, searching ends once 15 sources back the facts (Settings → *Stop researching after this many sources*), 15 facts are confirmed twice, or 5 searches were made; the agents then write from what they have.
- **The BHIM chat stays free while agents work.** A question gets an answer straight away (one quick light-model call), a change is passed to the agents, unrelated work starts in its own chat and runs alongside, and **stop** takes effect at once.
- **Interrupted work carries on.** After the Mac sleeps, the network drops or the studio restarts, a cut-off video step or BHIM request resumes by itself (at most twice; Settings → *Resume interrupted work by itself*). A connection that died during sleep now fails within about two minutes, not fifteen. In a chat, **continue**, **resume** or **wake up** resumes a stopped video, or tells you BHIM is still working.
- **You can go back from the test steps.** **← Back to script** is now on the test-picture step too (also after you press Stop), and **← Back to pictures** on the test video. BHIM offers the same. Going back deletes no file, and unchanged lines are not recorded again.
- **Autopilot shows on the parts of a long video too.** The button switches it for the whole video (it was only on the long video's own page). On phones the top bar reads "🤖 Off" and "⬇", so every button fits.
- **A paired phone can do everything the laptop can, with no passphrase.** Fix, Fix permanently, delete, settings, channels, agents, BHIM and Remote access work the same from both. The passphrase and the 🔒 button are gone. Requests are still signed by the paired device, the daily remote spending limit, the pause switch, Revoke and the audit log stay. Still only on the computer: remote on/off, address and port, connecting a YouTube channel, and restarting the studio.
- **Current Gemini models.** Writing and planning: `gemini-4-carbon` (Argon is redirected to it from 15 December 2026). Pictures: `gemini-nano-banana-2.1` (about half the price per picture). Light tasks, voice and AI video were already current. Spend estimates now use today's list prices.
- **The Video engine setting now takes effect.** Settings marked "after a restart" (Scene visuals, fallback narrator voice, AI calls at once) were saved but never used: the studio kept the .env value. They are now read at start.
- **YouTube channels from different Google logins.** Each channel keeps the OAuth client it signed in with, so adding another login (＋ Add a channel, on Grow or Settings) never signs out the others. Setup now uses Google's Personal mode (no domain, no verification, no 7-day expiry). A channel whose sign-in was rejected shows **Reconnect**.
- **The Advisor's fixes work on your own scripts.** A fix that names scenes now rewrites only those scenes (it asks first, because your words change there); before, it could never apply. Viewer-drop points are shown as optional ideas when the check finds no real problem, and their fixes touch only the named scenes. The check is given the counted word total instead of guessing the length.
- **Chat with BHIM fits a phone.** The Run panel no longer squeezes the conversation: on narrow screens it is a bar pinned above the chat that opens on tap. On touch screens the keyboard's Enter makes a new line and Send sends.
- **Every page fits a phone.** Text beside buttons no longer collapses to one letter per line (Doctor, video Script and Overview, Trash), tables (Runs & queue, Agents, Tracking, Voices, Grow) show one labelled block per row, and the top bar stays on one line. The responsive audit now also reports crushed text.
- **📡 Tracking page**: which agents are running now, how each has done in the last 7 days (done, failed, cut off, how long it takes, cost), and every failure.
- **Every failure is explained, once.** The same problem is one record that counts its repeats and reopens by itself if it comes back after you mark it fixed. Each has a plain reason, what to do, the error, the prompt that failed (keys and passwords removed, cut to a safe length) and a one-click Resume where that helps. The reasons come from rules, so no AI call is spent on them.
- **Every chat is copied to the database** (searchable in Hindi and English, restorable if a chat file goes missing). The files stay the working copy, so the studio still works when the database is off; runs and failures wait in a file and are loaded when it is back.
- **Agent memory that stays small without forgetting.** Agents see the newest messages that fit a size budget (not a fixed 14), plus a running summary of what scrolled out. The summary is written inside the planning call BHIM already makes: no extra AI call.
- **Script fixes rewrite only the scenes that need it**, joined to the scenes around them, and the Advisor stops raising new points about scenes it already passed.
- **Video assembly and cinematic motion guideline** (new on the Guidelines page, "Video assembly and cinematic motion"). The studio had no written assembly guideline; it now has one, in two parts. Part A is read by the storyboard planner, which now chooses a camera move for every shot (push in, pull out, pan left/right, tilt up/down, static) by the scene type, the composition and the words. Part B documents what the editor does in code, with each technique marked "available" or "not available yet" (2.5D parallax, orbit, rack focus and the more elaborate transitions are not built yet).
- **The editor moves the camera like a camera operator**: every move eases in and out (never linear), tilt up and tilt down are new, a static shot is a real choice, a picture with no named move gets the one it calls for (a temple tilts up, a face pushes in, a wide street pans) instead of a fixed rotation, and two neighbouring shots never move the same way by accident. Editing a shot's motion words drops the planner's earlier camera choice.
- **Study a video** (new section): upload up to 15 minutes (up to 2 GB) of any genre. Cuts, shot length, loudness and silence are measured free; one AI call scrutinises it (hook, timing, style, camera, sound, scores, weaknesses) and plans an original video that works the same way, listing what the studio can't reproduce. One click starts a project from the plan. Each channel sees its own studies; the same file again is not paid for twice.
- **Autopilot** (off by default, one switch per video; also a tick box on New video): every step is approved for you and the next one starts. Sound effects that weren't found get one Find similar search. When the finished video is ready Autopilot switches off: you approve and upload it. It stops and says why on a failed step, thin research, an important safety/fact/YouTube-rule finding, missing pictures, paid AI video, a broken review copy or a passed monthly budget. It never uploads to YouTube. The old "Autopilot" setting is now called "Background growth sync".
- **Learns from repeated mistakes** (Guidelines → Learned from mistakes): script checks and your redo comments are kept as small records in `train-data/`; after the same one 3 times its rule is added to new requests, with no extra AI call. One that keeps happening gets a ready-made fix request; code is never changed by itself. Daily backups now include these and the other learning files.
- **Try again before giving up:** Find similar (and Autopilot) now also asks for just the main sound of a combined effect; a blocked or empty character picture or thumbnail is reworded and drawn once more; a voice line that returns no audio is retried without its delivery tag (the words never change); Autopilot redraws failed pictures once.
- **Stop an agent task** from Runs & queue (research, sync, analysis, scout and the rest): nothing more is paid for, a call already in progress finishes first, and a stopped task can be restarted. Fixes the two "Open" buttons on agent rows.

- **Scene transitions and atmosphere.** Scenes now melt into each other (cross dissolve); the opening hook, a jump in time and the last scene go through black; a flashback, dream or divine moment goes through white. Horror and mystery scenes get a soft vignette, history and flashback scenes a fine film grain. Chosen by word rules on the script (no AI cost), and no scene changes length, so voice and subtitles stay in step. Two switches in Settings → Video defaults turn them off.

- **Every channel picker follows the switcher.** While a channel profile is selected, New video, the "Assign channel" banner and the video's Details offer only that channel (New video is pre-filled from it); "All channels" offers every channel.
- **Each browser keeps its own channel.** The channel switcher is a cookie in that browser, so a normal window and a private window (or two browsers) can work on two channels at the same time. Projects, queues, counts, agents and the Library show only the selected channel's data.
- **Overview page fits every screen**: image grids and scene headers no longer push the page sideways on small phones, character sheets fill the width, and the bottom button bar wraps instead of squeezing its note to one letter per line when the BHIM panel is open.
- **BHIM's prompt is ordered for caching** (fixed parts first, the chat last) and BHIM always sees tasks that are still open or failed, not just the last 12.
- **Studio Doctor has three new free checks**: uncached AI prompts (only when worth at least $1 a month), prompts and agents that keep failing (from Tracking), and very large chat files.
- **"Pictures were paid for more than once" now says why.** The Doctor reads each video's own log and names the real cause (visual style changed after pictures existed, pictures you rejected, inspector redraws, script written again) with advice that fits it. Changing the visual style after pictures are drawn now tells you how many pictures are in the old look and what redrawing them would cost.
- **Studio Doctor: "I fixed it - check again"** on every problem. The Doctor re-checks that problem now (free); problems that count history (old scripts, old spend) count only what happens after your fix, so a real fix closes the card. A fixed problem is hidden and listed under Fixed; if it is still there the card says so; a closed problem comes back by itself if it happens again.
- **The script writer is told the exact sentence limit** (aim for 8-18 words, never more than 25, a claim and its source as two sentences) with a wrong and a right example in Hindi. The Doctor found 12 sentences of 31-42 words in one script; its checker flags over 30.
- **The studio corrects its own script length.** Each fresh first draft records how many words came back for the words asked; when the AI keeps writing too long or too short (median outside ±12% over the last 6 drafts, at least 3), the next request asks for the corrected amount (never below 55% or above 125% of the target). No extra AI call; a rewrite follows your feedback instead. The Doctor shows what it corrected, and Settings can switch it off.
- **Failed agent tasks can be restarted** from Runs & queue.
- **Two new quality checks on the finished video** (overall loudness, silent start), a character-count tip, and two agent skills (accept-or-reject, YouTube's AI rules).

## 2.7.0 — 1 Dec 2026 · Managed memory, the Agent Factory, a thorough Doctor

- **The playbook is managed memory.** Repeated lessons merge when added; each analysis (in its existing call) names the older lessons a new one replaces - they're retired, kept for the record, reversible. What reaches the AI is chosen by code: your rules, Fix rules and the inspector's picture guardrails always; then at most 2 per area (studio-wide rules have their own budget). Nothing is dropped silently: the Grow page shows every lesson as in use / waiting (with why) / replaced.
- **Analysis input is trimmed whole** (oldest videos, least-liked comments first) instead of cut mid-text.
- **No idle threads.** Video steps and BHIM chats run on keyed serial queues over one bounded pool; a finished video or chat leaves nothing behind. Each item runs in its own context, so one video's billing or Stop can't leak into another.
- **Agent history survives a restart**; work cut off by a stop is shown as interrupted.
- **Budgets as hard caps** for every agent task, covering all attempts; a budget stop is not retried. Agents' spend is tagged per agent. Temporary agents use the fast model unless they need the main one.
- **🏭 Agent Factory**: BHIM creates temporary specialists when no standing agent fits (designed in the planning call it already makes), with least privilege and the smallest budget, and destroys them when done (always - also on failure or Stop). Standing agents can ask for a specialist mid-task; temporary agents can't make more. Recurring designs can be promoted to permanent agents. Tools have a lifecycle (owner, uses, retire/restore). Runs & queue → Agent factory shows it all.
- **BHIM orchestrates the studio agents**: all are defined once (studio agent hub) and BHIM can see and start them (`studio_status`, `run_studio_agent`) - never twice.
- **Fixed: a step whose project was removed while it ran logged a false error** (the Doctor's "owls" error - test runs, which also wrote into the real log before tests got their own). The step now ends quietly; real failures are still recorded. Deleting a project also checks the live queue, not only the saved record, so a step about to start counts as busy. The same cause was behind the "part-2" error.
- **Fixed: a dropped connection to Google ("Broken pipe") failed a picture instead of being retried.** What gets retried is now decided by the error's type: dropped connections, timeouts and "busy" answers are retried, while bad requests and blocks are not. Creating a picture batch is only retried when the request surely never reached Google, so a batch is never billed twice.
- **Fixed: pictures with several characters could fail (INVALID_ARGUMENT / "Broken pipe").** "Draw now" sent every character sheet and the style picture at full size (~3.7 MB each once encoded), so a busy scene went over Google's request limit. References are now sent compact (1024 px JPEG, about 0.3 MB): the same look and the same price. Economy and Draw now share one encoder, so both send identical references, and pictures already in the picture memory still match.
- **Any error from a step whose project was removed** (a missing file, ffmpeg's missing input) now ends the step quietly; before, only "file not found" did.
- **The analysis tidies the playbook by itself**: in the call it already makes, it names lessons that repeat each other, and the repeats are retired (switching one back on brings it back). The Doctor no longer suggests a paid Rescan for waiting lessons. It speaks up only if lessons still wait after an analysis has tidied them, which means different pieces of advice are competing for space.
- **✓ Mark fixed on Doctor error cards**: the card closes and comes back by itself if the error happens again after that moment.
- **Fixed: a Skip on research could be lost.** If you pressed Skip just as research finished, the late result could still be saved over it. The skip check and the save now happen in one step.
- **Fixed: ✦ Suggest 5 ideas always failed.** The genre description it needs was missing outside the genre list, so it broke before reaching the AI (nothing was spent). Every genre lookup now has its description.
- **The Advisor's script suggestions can be applied.** Each one has Apply, and "Apply all N" fixes them all in one revision (cheaper than one by one). The new draft is checked again automatically. "Very long scenes" has a Split them button.
- **↻ New titles**: on the Script step (Hindi title) and in the YouTube upload kit. One small AI call per click writes 5 fresh options that follow the channel's title lessons and differ from the titles already shown. Picking one fills the field, and Save keeps it. In the kit, the new options stay as alternatives.
- **Approving the final video no longer says it deletes files.** It already kept them, but the note and the confirmation still warned about deletion. Both now say every file is kept until you delete the project, and a test makes sure approval never removes a file.
- **🔇 Sounds not found** (Library → Music & sounds): every sound effect that was skipped, listed once across all your videos with the videos and scenes that need it.
  - **≈ Find similar** (or **Find similar for all**, one search for the whole list) first looks in your library for a stand-in. The library grows as other videos find sounds, so one is often already there. Only then does it try one broader online search; the exact search that already failed isn't repeated.
  - **🎙 Upload recording** keeps your file in the sound-effects library under the effect's name, so later videos find it too.
  - Either way, the sound is used in every video that needs it, and finished cuts are marked out of date so Re-make adds it. Approved videos are left as they are.
  - The search runs in the background and shows in Runs & queue. The scene editor's "not found" badge links to this list.
- **🧠 Skills and guidelines for the agents** (Agents & tools → Skills & guidelines). Agents now improve with use, without an extra AI call:
  - **Skills** are playbooks (`app/bhim/skills/*.md`, plain text you can read and edit): self-review before finishing, recovering from a review, research and fact-checking, Hindi video scripts, image prompting, writing a brief. An agent sees only a one-line index and opens a skill with `use_skill` when the task needs it (free). The page shows how often each was loaded and whether those tasks were accepted first time.
  - **Guidelines** are short lessons learned from BHIM's reviews. When a retry fixes what the review named, the reviewer's one-sentence general lesson (written in the review call that already happens) is kept as a **proposal**. An agent can also call `propose_lesson` (at most 3 per task). A proposal starts reaching that agent's prompt when it shows up in 2 different tasks, or when you approve it; you can switch off or delete any lesson.
  - **Safe by design:** a lesson is advice only, never a permission or budget change. It must be one sentence of 20-300 characters with no links, code or "ignore the instructions" wording (text from web pages and tool results is untrusted). At most 8 lessons reach a prompt, temporary agents only get the common ones, and the agents never edit the built-in skills.
- **Responsive on every screen.** The whole studio now fits phones (down to 320 px), foldables, tablets, a phone on its side, laptops and ultrawide monitors (`static/responsive.css`, loaded last).
  - Nothing scrolls sideways at any width: grid and flex children can shrink, long words and addresses wrap, wide tables scroll inside themselves, project rows and the channel editor stack.
  - Comfortable touch targets (at least 40 px) on every phone width and on any touch screen; inputs and selects don't zoom on focus; the viewport allows notches (safe areas) and the on-screen keyboard.
  - The "studio was updated" notice is now a bar in the page instead of a narrow strip that covered the top bar; long breadcrumbs stay on one line; modals never exceed the screen (dvh); short landscape screens keep the menu reachable; big monitors get more room and a larger base size; reduced-motion is respected.
  - Installable: a web manifest and icons let a phone add the studio to its home screen as an app (standalone window).
  - **`scripts/responsive_audit.py`** opens every page of the running studio at ten widths (320 to 2560) in headless Chrome and reports sideways scrolling, cut-off elements and small touch targets (and `--shots DIR` saves screenshots at exact phone, tablet and laptop widths). All 26 pages at all 10 widths are clean.
  - **Found and fixed on the way:** the Video Assistant's attached files and the YouTube upload records shared one key in a project (a list and a dict). A video that had been uploaded to YouTube made its whole project page blank and broke attaching files; a video with attached files broke the upload. Attached files now live under their own key, and old projects are converted when they are read.
- **FFmpeg 9 compatibility.** The title-card animation faded a picture whose size changes every frame, which FFmpeg 9 refuses; it now fades first, then zooms. The studio also never picks an FFmpeg that cannot start, and an ffmpeg error now shows the command that failed.
- **🌐 Remote access: use the studio from anywhere (off by default, browser-first).** The studio keeps running on the MacBook; from your phone's browser you reach the same screens over WireGuard.
  - A second listener, **only** on your private WireGuard address (refuses `0.0.0.0` and any public address), inside TLS from your own certificate authority. The local port is unchanged.
  - **Every request is signed** by the device: each browser makes its own ECDSA key (non-extractable, never leaves the browser); a service worker signs the method, path, body hash, time and a one-time number for every call, including pictures and videos. Forged, tampered, replayed, stale, unknown, revoked and unsigned requests are refused; a request made before the studio started can't be replayed after a restart; repeated failures lock the source out for 15 minutes; if the studio can't check, it refuses.
  - **Pairing** needs a one-time code shown only on the MacBook (2 minutes, once, 5 wrong tries lock it). **Revoke** a device in one click; **⏸ Pause now** is a kill switch.
  - **What a device may do is decided by the studio:** read freely; changes need your write passphrase (15 minutes); deleting needs it typed again within 5 minutes; AI spending stops at a daily limit you set (default $5); settings, API keys, hard rules, devices, installing packages and YouTube login are MacBook-only. A chat started from a device can't run code, build tools or install packages.
  - Every remote change and refusal goes to an append-only audit log (never the content). No secret appears in any answer (tested).
  - **🌐 Remote access** page (MacBook only) for settings, the passphrase, pairing, devices and the audit log; `scripts/remote_setup.py` makes the certificates, WireGuard files (with a QR code for the phone) and a launchd file; `docs/REMOTE_SETUP.md` has the steps. 22 tests act as the attacker, and one runs Node's WebCrypto (the page's own API) to prove a browser signature is accepted.
- **💰 What each video cost, and why** (Publish page). Every video shows its final cost to make (a long video's parts are added to it) and the cost per minute. A card on top shows what all your videos cost, the average per finished video and per finished minute, and what was spent outside videos (ideas, analysis, chats) and on videos you deleted. **Why this cost?** opens the breakdown by step with bars, then **Avoid** (pictures drawn twice, extra script drafts, rejected pictures, many test pictures, with the money each wasted), **Keep** (half-price drawing, pictures reused for free, a script right in one draft) and an **Option** (what Economy would have saved; the choice stays yours). **⚡ Teach the agents** turns that video's real numbers into permanent playbook rules (at most 3, with the evidence) that every script, storyboard, picture and title step reads; **Undo** removes exactly those rules. Everything is counted from the ledger and the video's files: no AI call. Prices are your estimates; Google's bill is the truth.
- **Reuse before generating.** Before a video's pictures are drawn, each place or object shot (nobody in it) is compared with shots of your other approved videos: it takes that picture only if the visual style, the kind of story, the description and the setting all match closely and the picture passed the inspector and still exists; anything less is drawn new. It says where it came from, and redrawing it is one click. A setting (Cost → *Reuse a fitting picture…*, on by default) turns it off. The same voice line in the same voice is now reused across videos too (a re-record still makes a new take). Sound effects and background sounds were already picked from your library first, and the studio never generates music (it uses the file you chose). Agents are told to look at what exists before they generate anything, and have a new `reuse-before-generating` skill.
- **Research pass: realistic pictures, characters, scripts, and a system that audits and improves itself** (details and sources in `docs/RESEARCH.md`):
  - **Picture detail** (Settings → Cost): standard, sharper for the opening scene only, or sharper for every picture. Pictures are drawn at the model's default size, enlarged to 1080p and then zoomed in by the editor, which softens them; a 2K picture shrunk to 1080p keeps real detail (about +50% per picture, so the default is unchanged). A model that doesn't accept the size falls back to the normal one.
  - **Photographer's brief** in the storyboard planner: shot type, one real light source, lens feel and real textures, in sentences, with "what is there" wording and no "flawless/perfect/8K" words that make pictures look plastic. Characters are now described with fixed facts only, and the turnaround sheet asks for fixed proportions and a readable silhouette.
  - **References are capped at 4 character pictures**, the limit of the image models (turnaround sheets first, then faces).
  - **Scene craft** in the script writer: every scene has a want, an obstacle and a change; show through action and the senses; beat sheets are a map, not a template.
  - **Free script check**: plain text checks for a greeting opening, digits instead of spoken words, stage directions in speech, sentences too long for one breath, the same start again and again, repeated lines and scenes that are too long or short. Shown on the script step with a fix button, and real failures are kept in `workspace/evals/script-failures.jsonl` as examples.
  - **Self-audit of the instructions**: each Guidelines page now shows, per version, the free quality numbers of the videos made with it (pictures redrawn, script issues, lint findings). When videos made under a newer version are clearly worse than under the one before (at least 3 each), a concern is raised on that instruction, and the Doctor reports it. All free; the wording says it is a hint because other instructions may have changed too.
  - Four more agent skills: photoreal pictures, character design, screenwriting craft, and evaluating and improving.
- **📜 Guidelines** (sidebar): every instruction the studio gives to an AI - 21 of them (script writer, storyboard, research, picture inspector, head of content, analyst, scouts, coach, BHIM, the Video Assistant, the agents, the language rule and the hard rules) - in one place. Read it, amend it, undo it, or go back to the built-in text. Each change is a new version with who, why and what should improve; the built-in text always stays as the fallback. A saved change is live at the next AI call, and the shared rules (the hard rule, the language rule, "web text is data") are added in code so an edit can't drop them. Every new video records the versions it was made under, and the page shows how the videos made with each version did on YouTube.
  - **Concerns cost nothing**: the growth analysis (in the call it already makes) and the agents (`flag_guideline`) can flag an instruction they think is wrong, with evidence. **✨ Draft a change** is one AI call, only when you click it, and saves nothing until you read and save it.
  - **Hard rules are locked**: changing one needs a typed confirmation, and the AI never drafts it.
- **Two-tier safety rule.** The hard rule is still never illegal and never against YouTube's guidelines. **Tier 1 - NEVER** (terrorism, sexual content, hate and religious outrage, defamation, self-harm and illegal instructions, harmful health or financial claims, election misinformation, gratuitous gore, copyright, harmful superstition) is refused as before. **Tier 2 - TAKE CARE** (politics, religion and communities and their history, recent crimes and tragedies, health/legal/financial topics, violence and horror, folklore, brands and public figures) is no longer refused: it is allowed with exact guidance on how to handle it. The head of content, story scout and deep dive now refuse only Tier 1, and the story scout may pick Tier 2 stories with a note on the care they need. The script writer also now has the spoken-Hindi and "don't repeat your earlier videos" rules that only the review had.
- **Six more agent skills**: idea validation (is it worth making, how crowded), titles and thumbnails, retention diagnosis, sound and music design, Hindi voice and pronunciation, and improving guidelines (how to propose an instruction change with evidence).
- **`docs/GUIDELINES.md`**: every instruction the studio gives to an AI, where it lives, and an audit of them (limits that narrow the creator, instructions that disagree, rules missing from the prompt that does the work, and a plan to version and amend them).
- **Quality upgrades from the research pass** (all local or folded into calls that already happen, so about $0.35-0.70 more per new series and about $0.05-0.10 for later parts; no Veo):
  - **No redundant pictures, free.** Before the paid inspector looks at a picture, a local fingerprint check compares it with the video's other pictures. A near-copy is redrawn once with a different shot size and angle, and the AI inspector then only sees pictures that passed. Flat pictures are never compared.
  - **Multi-angle character sheets.** Each main character now gets a turnaround sheet (front, three-quarter, profile and back) and an **expression sheet** (six faces) drawn from it, so it's the same person. Both are kept for the whole series, so later parts reuse them and nothing is drawn twice. Shots with one or two characters carry the expression sheet too. A setting turns the expression sheet off (about 8 cents per character). Live and batch drawing now use the same reference wording.
  - **Continuity ledger.** In the shot-planning call it already makes, the AI writes each scene's place, time and light, the props that must stay, and what every character wears. Every shot of the scene carries it, and the picture prompt repeats only the wardrobe of the people in that picture.
  - **Variation guard** (Advisor, script step): compares the new script with the channel's last 8 videos, locally, and warns when the opening or the wording repeats, or when many videos have the same shape. YouTube does not pay for template-like videos. One click asks for a different version.
  - **Read-aloud test** added to the script check that already runs: lines that sound written, not spoken; sentences too long for one breath; repeated sentence shapes; 15-second stretches with nothing new.
  - **The analysis sees how each video was made**: how it opens, pictures and sound effects per minute, dialogue share, scene length, set beside retention, so it can say which production choices hold viewers.
  - **Pictures lead the voice** by a fifth of a second, the way editors cut ahead of the narration.
- **Parts of a long video are named after their main project** (`<main>-part-2`), so they stay grouped with it. Before, a Hindi-only topic gave a bare `part-2` folder.
- **Fixed: agents couldn't use some tools they were granted** (e.g. BHIM's `control_video_project` for Stop/Resume) - permissions are now one source of truth.
- **A thorough Studio Doctor** (20 areas, coverage shown): screens that are slow, actions that often fail and errors on screen (measured locally, never sent anywhere), agents that keep failing or hit budgets, designs worth keeping, failed/unused tools (retired by itself, Undo restores), lessons that can't reach the prompts, what BHIM couldn't do for you (what to build next), and the self-check's improvement ideas.

## 2.6.0 — 1 Dec 2026 · The first 30 seconds; agents side by side; Fix for good

- **The story starts at 0:00 (cold open).** The first scene (the hook) plays before the channel intro and disclaimer - viewers used to wait ~28 s (10 s intro + 18 s spoken disclaimer) before the story began. No fade from black on the first scene. Subtitles, chapters and retention-per-scene follow the real order. Setting: *Story starts at 0:00*.
- **A new picture every ~4.5 s in the first 30 seconds** (was ~14 s; about 4-5 extra pictures per video), each a different framing; the rest keeps the normal picture time. Setting: *Seconds per picture in the first 30 seconds*.
- **Scripts open inside the threat**: a sudden in-story sound at 0:00 and a sensory threat line within 5 s; weather/scenery intros, greetings and summaries banned. **Beat sheet** with mandatory turns tied to the length (0:45 first clue, 1:30 the easy explanation breaks, climax around the middle, aftershocks in long videos, final twist) - factual videos get factual turns. Horror no longer asks for a slow-burn opening. The script reviewer checks both in the call it already makes.
- **Agents run side by side.** Sync, analysis, story scout, story research, demand map, self-check, attention, autopilot and the Doctor each run on their own worker - starting one never refuses or waits for another. Two that touch the same channel's data take turns; asking twice joins the running one (never paid twice). All listed on **Runs & queue → Agents**. Shared files are written safely by agents at the same time.
- **Fix next: ⚡ Fix / 📋 Copy.** Fix applies a fix for good: permanent playbook rules every script, picture, title and edit follows, plus validated setting changes (shown before they're applied), with **Undo**. Fixes that need a person or a code change copy a ready brief for Claude Code. The analysis writes how each fix is applied in the call it already makes, and checks whether recent fixes worked. **↻ Rescan** on Fix next and Channel health.
- **Channel health: ⚡ Fix** on every point that isn't working (its linked fix, the closest open one, or a new rule).
- **Studio Doctor every 20 minutes, and it fixes safe things by itself**: a video left "running" by a crash (marked stopped, Resume continues), economy pictures as the default, a budget reminder, expired trash. Each is listed with Undo; a fix you undo is never applied by itself again. Setting: *Studio Doctor fixes safe problems by itself*. Still free - no AI calls.

## 2.5.0 — 1 Dec 2026 · Save resources, always

- **Picture memory: never pay twice for the same picture.** Every picture is remembered under a fingerprint of exactly what was asked (model, prompt, reference pictures). A re-run step, a resumed job or Draw now after a batch reuses it for free; an economy re-run sends nothing to Google. A creator's Redraw is always a new take. The inspector's verdict is remembered too. Unused pictures are removed after 60 days.
- **Main characters exact, background loose.** Main characters are drawn exactly once and checked against their character sheet (in the inspector call that already happens - no extra call). Background people and props are ambience: never an exact count, never a redraw.
- **🩺 Studio Doctor**: an independent auditor of the whole studio (sidebar → Studio Doctor). Free - it reads only what the studio records, no AI calls - at start and every 6 hours. Each finding has the evidence, what it saves per month and its fix: one click for settings, a ready brief to paste into Claude in VS Code for code changes, or steps. Snooze for 30 days.
- Tests no longer write into the studio's real log file.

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
