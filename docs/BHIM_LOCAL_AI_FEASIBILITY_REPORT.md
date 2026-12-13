# BHIM local AI feasibility

13 December 2026. Machine: MacBook Pro M4 Pro, 24 GB unified memory, 84 GB disk free. **Nothing was installed, downloaded or run.** Model facts come from web search summaries, many of them of third-party pages. Check every licence on its model card before use.

## 1. Verdict

| Task | On this Mac | Recommendation |
|---|---|---|
| Captions and speech checks | Practical | **Try first** (`whisper.cpp` is installed) |
| Assembly | Already local | Keep |
| Still pictures | Plausible | **Trial**, do not adopt yet |
| Upscaling | Plausible, unmeasured | Not needed: pictures are already sized for 1080p (NV) |
| Hindi speech | Unproven on Apple Silicon | Keep Gemini |
| Music and effects | Unproven | Keep the licensed library |
| Local language model | Small models only | Not worth it for Hindi scripts |
| Video clips | Too slow | No |
| Lip-sync | Experimental | No |
| LoRA training | Not verified | No |

The case for local AI here is weak on money: voice is $2.89 of $231.58. Pictures ($82.93) are the only large saving within reach, and batch mode, picture memory and reuse already cut it.

## 2. Apple Silicon

- ComfyUI supports macOS 13 or later on Apple Silicon and runs on PyTorch's Metal (MPS) backend, not MLX. Python 3.12 to 3.14 is recommended for manual installs.
- CUDA workflows and many custom nodes do not carry over unchanged.
- Memory is shared with macOS, BHIM, Docker and your other apps. Several Docker containers from another project were running during this check. Assume well under 24 GB for a model.
- Run one local model job at a time.

## 3. Candidates

| Use | Candidate | Licence (to verify) | Note |
|---|---|---|---|
| Pictures | Z-Image-Turbo | not found | Reported as a good general choice |
| Pictures | FLUX.2 klein 4B | not found | Named for 24 GB machines |
| Picture editing with references | Qwen-Image-Edit | Apache 2.0 reported | Fit and speed at 24 GB unknown |
| Hindi speech | Maya 2 Native | Apache 2.0 reported | About 7.7 GB GPU memory reported; Mac support unknown |
| Hindi speech | IndicF5 | MIT reported; clone only with permission | Mac support unknown |
| Speech recognition | Whisper through `whisper.cpp` | MIT (from general knowledge) | Hindi accuracy to be measured |
| Video | Wan 2.2 TI2V 5B | not checked | See section 5 |

Unsuitable for publishing: XTTS-v2 and Meta MMS Hindi are reported as non-commercial.

**Smallest useful first set:** one Whisper model, then one picture model. Nothing else.

**Character consistency is the test that matters.** BHIM sends up to 4 character pictures and a style picture with each request. A fast local model that cannot take several references would make pictures less consistent. A trial must use real multi-character shots.

## 4. Needs

| Set | Disk (rough, not verified) | Memory |
|---|---|---|
| Whisper | under 5 GB | small |
| Plus one picture model | about 10 to 30 GB more | likely 12 to 20 GB while drawing |
| A video stack like the YouTube example | about 150 GB | does not fit |

With 30 GB of project data and 84 GB free, keep all models under about 30 GB.

## 5. Expected performance

| Measurement found | Machine | Time |
|---|---|---|
| FLUX.1 dev, 1024×1024, Draw Things | M4 Pro 24 GB | about 50 s |
| Wan 2.2 5B, 832×480, 81 frames | M4 Pro **48 GB** | about 16 min |
| MiniMax H3, 768×448, 124 frames | M4 Pro 24 GB | about 23 min |

At 16 to 23 minutes per short clip, 40 shots take roughly 11 to 15 hours for one take each, below your 1920×1080 output size. That is extrapolation from single reports.

## 6. ComfyUI in BHIM

- **Feasible** as a separate local process that BHIM calls over its HTTP interface (from general knowledge; not checked in this research).
- Keep it outside BHIM's Python environment; never let BHIM's agents install nodes by themselves.
- Start and stop it around jobs so it does not hold memory.
- For only one picture model, a direct MLX tool may be simpler than ComfyUI. Compare in the trial.
- ComfyUI is, to my knowledge, GPL-3.0: running it as a separate program differs from copying its code. Do not copy its code into BHIM.

## 7. Cloud alternatives

| Need | Option |
|---|---|
| Pictures, voice | Current Gemini, with batch mode at half price |
| Video | Current Omni or Veo, per second |
| GPU on demand | RunPod, listed at about $0.50 an hour for an RTX 3090 in the video reviewed |
| Other video services | Priced per second; see [the video report](REPORT_LOCAL_AI_DRAMA_VIDEO.md). Not re-verified |

## 8. Local is not free

Count electricity, disk, waiting time, setup and upkeep. Record local jobs in the same ledger with seconds taken and an electricity estimate, and show it apart from cloud fees.

## 9. Licensing and operations

- Check licence, revenue limits, territory limits and credit-line duties per model, and store them with the model's settings.
- Declare synthetic content when uploading.
- Clone or imitate a real face or voice only with permission.
- Pin model versions; a changed model changes your channel's look.

## Sources

- [ComfyUI system requirements](https://docs.comfy.org/installation/system_requirements)
- [Local image models for Mac, 2026](https://medium.com/@michael.hannecke/the-best-local-ai-image-models-for-mac-in-2026-flux-vs-qwen-vs-sdxl-c68956c0cde0)
- [Draw Things and ComfyUI on Mac mini M4](https://www.heyuan110.com/posts/ai/2026-02-15-mac-mini-local-image-generation/)
- [Open-source Hindi TTS: licence and hardware](https://www.sonexlabs.com/blog/best-open-source-hindi-tts)
- [Maya 2 Native](https://studio.aifilms.ai/blog/maya-2-native-open-source-indic-voice-cloning-tts)
- [Wan 2.2 on a Mac](https://modelfit.io/blog/wan-2-2-on-mac/)
- [Wan 2.2 video on the Mac](https://www.rotecodefraktion.de/en/blog/lokale-ki-video-wan-mac/)
- [MiniMax H3 on Mac](https://modelfit.io/blog/minimax-h3-on-mac/)
