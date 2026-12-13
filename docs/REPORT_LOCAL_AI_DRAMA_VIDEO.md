# What it takes to copy the "Local AI Drama Studio"

Video: [I Paid $0 to Make These Dramas on My PC](https://www.youtube.com/watch?v=DXOE3ul3v7k), Andy Lo, 30 November 2026, 10:30.
Report date: 13 December 2026.

**How this was checked:** English captions, plus one frame every 5 seconds. Motion, voice quality and music were not judged. Model facts come from web search summaries, often of third-party pages, so read each licence yourself before relying on it. Nothing was installed or run.

## 1. Verdict

- The workflow is real and well shown, including some failures.
- **It does not run well on your computer** (MacBook Pro, M4 Pro, 24 GB, 84 GB free). The video uses a Windows PC with an NVIDIA RTX 5070 Ti, 16 GB.
- **"$0" means no per-use AI fees.** It excludes the PC, electricity and a Claude Pro plan ($20 a month).
- Your studio already has much of the planning and approval flow. The new parts are local video generation and lip-sync.

## 2. What the system is

Claude Code (desktop app) installs and drives open models through ComfyUI. A Claude artifact, installed as an app, is the control panel. FFmpeg does the edit.

| Step | Tool shown | Job |
|---|---|---|
| Story and shot list | Claude | Writes the episode with the creator |
| Character sheets | ChatGPT image model or MiniMax H3-Image | Several angles and expressions, made once |
| Face consistency | A LoRA trained with Fizgig | 600 steps, 17 minutes, up to 11.2 GB of video memory |
| Stills | MiniMax H3-Image | Several versions per shot |
| Moving shots | MiniMax H3 | Two takes, keep one |
| Voices | Fish Audio Drama 3 | One voice per character, directed readings |
| Lip-sync | LongCat Avatar | Still + voice line gives a talking close-up |
| Music and sound | Stable Audio 3 | |
| Captions | Qwen3-ASR | |
| Sharpening | SeedVR2 7B | Upscale |
| Edit and export | FFmpeg | Claude does the whole edit |
| Paid fallback | Seedance 2.5, Kling, MAGI-2, H3 Max in the cloud | Asks before spending |

**The control panel** has four pages: Monitor (CPU, GPU, memory, temperature, live preview, queue), Dramas (episodes, cast, voices, shot table, takes, redo notes), Memory (scenes, props, rules) and Settings (where each step runs, cloud budget). It reads and writes plain project files, which Claude reads before each job.

**The four steps in the video**

1. Ask Claude to install ComfyUI and the models (about 150 GB). You accept licences yourself. Run one test shot end to end.
2. Ask Claude to build the dashboard.
3. Plan: cast, character sheets, voices, saved scenes and rules, shot list, approvals.
4. Make: stills, takes, voice readings, lip-sync, redo notes, overnight queue, finish and export.

## 3. What you need to copy it

| Item | Requirement | Notes |
|---|---|---|
| GPU | NVIDIA. 16 GB shown; creator says less works | See the voice model problem in section 5 |
| System RAM | Monitor shows about 30 GB, 78 to 88% used | The sharpening model is bigger than 16 GB of video memory and spills into RAM |
| Disk | About 150 GB for models, plus renders | You have 84 GB free |
| Software | Claude desktop app, ComfyUI, FFmpeg, Python | |
| Plan | Claude Pro, $20 a month | The screen shows Opus 5.5 at Extra effort. Long sessions like this may hit Pro usage limits (my inference) |
| No GPU | Rent on RunPod | RTX 3090 24 GB listed at $0.50 an hour in the video |

**Skills:** you can follow it without coding, but you need patience for setup errors, and judgement on story, takes and the final cut.

**Not in the video:** the dashboard prompt and the "drama skill" with the 16 GB settings. Both are offered through the creator's community (the description says "Classroom"; the narration says "free community"; a paid tier at $9 a month is shown on screen). You can build your own instead, but tuning settings that work would be your job.

## 4. Time and cost, as shown

| Claim | What the screen supports |
|---|---|
| 44 jobs, first picture to export in 2 h 36 min | Shown as a result card. Setup, downloads and face training are probably outside it |
| About 9 episodes a day | Labelled an estimate on screen. It assumes no retries, review time or writing |
| $0 against $2 in the cloud | $2 is for 5 takes of 5 seconds, so about 25 seconds of generated movement |
| Overnight queue | The run shown was 2 takes of one shot, about 20 minutes |
| About 10 minutes per 5-second take | From the Settings page. 18 planned takes would be about 3 hours |

**The main thing to notice:** the episode was planned as 75 seconds in 15 shots, but the bill covers only 5 moving takes. Much of the episode appears to be stills and lip-synced close-ups. I could not confirm this, because only the trailer is shown, not the full episode.

## 5. Problems and gaps

**Visible in the video**

- The first test failed: lip-sync cut the voice short.
- One lip-sync take painted fake subtitles on screen.
- The dashboard saved an old copy over the creator's chosen takes; Claude had to restore them.
- Characters sometimes looked into the camera against the rules.
- ComfyUI stopped once when the Claude app restarted.

**Not covered**

- **Voice model hardware.** One launch summary says Fish Drama 3 (35B) needs an NVIDIA GPU with 48 GB or more, with no Apple support. The video runs it on 16 GB. The screen mentions audio.cpp, which may be how, but I found no official quantised build.
- **Licences**, which matter if you publish for money:

| Model | Terms found |
|---|---|
| MiniMax H3 | Custom licence. Outside the US, EU, UK and Korea, free commercial use under $20M yearly revenue with a "Powered by MiniMax H3" credit. Elsewhere a paid licence is needed |
| Fish Drama 3 | Free commercial use under $500k yearly revenue, with "Built with Fish Audio". Check the time limit on this grant |
| LongCat Avatar | MIT |
| Stable Audio 3 | Stability Community Licence, limit $1M yearly revenue |
| Qwen3-ASR | Apache 2.0, supports Hindi |
| SeedVR2 | Not checked |

- **Hindi.** The demo is in English. Drama 3 lists Hindi. Lip-sync quality in Hindi is untested here.
- **Publishing.** Nothing on YouTube upload, titles, thumbnails, analytics or disclosure of synthetic content.
- **Real faces.** Character sheets were made from photos. Use only faces you have permission to use.

## 6. On your Mac

| Part | Status on M4 Pro 24 GB |
|---|---|
| H3 video | Community MLX builds exist. One guide reports 23 minutes for a 768×448, 5-second clip. The video's vertical 736×1280 has about 2.7 times the pixels, so expect much longer |
| LongCat lip-sync | An MLX test branch exists. Unproven |
| Fish Drama 3 | No official Apple support |
| SeedVR2 7B | Not checked. Larger than comfortable in 24 GB |
| Disk | 150 GB of models does not fit |

**Ways to copy it**

| Route | What it costs | Fit |
|---|---|---|
| Buy an NVIDIA PC | Hardware price (not checked) | Only if you will make many episodes |
| Rent on RunPod | About $0.50 an hour, plus storage and setup time | Cheapest way to try. Drama 3 may need a larger GPU |
| Pay per clip in the cloud | MAGI-2 quoted at $0.08 a second at 1080p | No setup; cost grows with use |
| Borrow the ideas only | No new hardware or models | Matches your current "no AI video clips" direction |

## 7. Compared with your studio

| Feature in the video | Your studio |
|---|---|
| Story, script, shot list with approval | Have it, plus research and fact checks |
| Character sheets and one style reference | Have it |
| Redo a picture from a note | Have it |
| Directed voice delivery | Have delivery tags, with a check for tags read aloud |
| Queue, resume after interruption, autopilot | Have it |
| Publishing and analytics | Yours is further ahead |
| Two voice readings, pick one | Not found in a quick code search |
| Live GPU monitor | Not needed while AI runs on Gemini |
| Local models, lip-sync, face LoRA | Do not have |

**Worth borrowing, in order**

1. **A per-project list of props and rules that every picture prompt includes** (ring, key, "nobody looks at the camera"). No extra AI calls. Check what your style reference and guidelines already cover first.
2. **One "redo everything that has a note" button.** It costs only the redraws you asked for.
3. **Compare and keep takes for a line or picture**, made only when you ask, since each take is a paid call.

**Not worth it now:** local video and lip-sync on this Mac.

## Sources

- [The video](https://www.youtube.com/watch?v=DXOE3ul3v7k)
- [ComfyUI: MiniMax H3 guide](https://docs.comfy.org/tutorials/video/minimax/minimax-h3)
- [MiniMax H3 on Mac: files and timings](https://modelfit.io/blog/minimax-h3-on-mac/)
- [Argus MLX nodes for H3](https://github.com/Argus-AiTeam/ComfyUI-MiniMax-H3-MLX)
- [Fish Audio: Drama 3](https://fish.audio/blog/fish-audio-drama-3/)
- [Fish Drama 3 model card](https://huggingface.co/fishaudio/drama-3/blob/main/README.md)
- [LongCat Video Avatar 1.5 model card](https://huggingface.co/meituan-longcat/LongCat-Video-Avatar-1.5)
- [Stability AI: Stable Audio 3](https://stability.ai/news-updates/meet-stable-audio-3-the-model-family-built-for-artistic-experimentation-with-open-weight-models)
- [Qwen3-ASR](https://github.com/QwenLM/Qwen3-ASR)
