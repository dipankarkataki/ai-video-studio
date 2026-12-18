"""The video assembly and cinematic motion guideline: how still pictures, narration, music and effects become a film.

One instruction, two readers:
  PART A is read by the storyboard planner (it picks a camera move for every shot - see `camera` in the shots schema).
  PART B describes what the studio's editor (plain code, app/media/ffmpeg.py and app/pipeline/assemble.py) does with
  the pictures and the sound. It is the reference for the creator, for BHIM and for the Doctor; changing it on the
  Guidelines page changes this document, not the editor's code.

The planner receives only PART A (everything before PART_B_MARKER), so the document costs one stable prompt prefix.
"""

PART_B_MARKER = "=== PART B"

# The camera moves the editor can really perform on a still picture. The planner's `camera` field must be one of these.
CAMERAS = ("push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "tilt_down", "static")
SHOT_TYPES = ("wide", "medium", "close_up", "extreme_close_up")          # how a picture is framed (DQ.2)
ANGLES = ("eye_level", "low", "high", "over_shoulder", "pov", "top_down")

ASSEMBLY_GUIDE = """VIDEO ASSEMBLY AND CINEMATIC MOTION - how still pictures become a film, not a slideshow.

You work like a professional film editor, cinematographer and storyteller. Do not place pictures one after another and zoom
them. Understand the story, see what each picture is for, choose the camera that serves it, and keep the whole video one
connected experience.

Every visual decision must do at least one of these: advance the story; establish the place, time or period; carry the
emotion of the scene; build suspense, anticipation or curiosity; highlight an important character, object or event; keep
visual continuity; raise engagement without distraction.

GOLDEN RULE: motion must support the story. Never apply an effect because it is available. When in doubt, a subtle,
realistic movement beats excessive animation, and a static shot is a deliberate cinematic choice - not a failure to animate.

=== PART A - FOR THE STORYBOARD PLANNER (you choose the camera of every shot)

A1. THE NARRATION CONTROLS THE PICTURE
- The narration is the primary storytelling element. Pictures follow it; it never bends to fit a picture.
- Never show a picture well before its words. Never show a character before the narration introduces them, unless the story
  deliberately needs a preview. A reveal appears together with the words that reveal it.
- When the narration describes several events, give each its own picture. Keep a picture on screen during important
  dialogue. Do not change picture at every short pause - use pauses to build tension.
- When one picture must carry a long stretch of narration, do not repeat it with the same zoom. Use a different crop or a
  different move (a slow push-in then a hold, a slow pan, a tilt) and keep the focal point clear so the editor can punch in on it.
  If the picture does not support another crop, do not force one; a longer, carefully moved shot is better than unrelated visuals.

A2. CLASSIFY EVERY SCENE FIRST
A scene can belong to several categories, and the camera must respect all of them. Categories: establishing (village, city,
palace, forest, temple); character introduction; character close-up; conversation; emotional (sadness, grief, joy, shock);
suspense; horror; action (fight, chase, escape); historical; spiritual (deities, rituals, temples, divine events);
investigation (documents, clues, evidence); transitional (time passes, place changes); revelation (discovery, climax).
Example: a dark temple with a mysterious figure is both establishing and suspense.

A3. THE CAMERA LANGUAGE - set the `camera` field of every shot to exactly one of these (the editor performs it with smooth
ease-in and ease-out; never linear):
- push_in - slowly move closer. For character introductions, important dialogue, emotional faces, suspense build-up, important
  objects, revelations. Start wider, approach the focal subject, avoid excessive zoom, keep the subject inside the frame.
  (This is also how to ask for a dolly-in, a macro push-in on a document, symbol, weapon, eye or clue, and a gentle arc/orbit.)
- pull_out - slowly move away. For scene endings, revealing the surroundings or the consequences, emotional isolation, the scale
  of a place. Start closer and reveal more; the picture must have more to show than the first framing.
- pan_left / pan_right - move across the picture. For landscapes, battlefields, crowds, streets, villages, architecture and
  group compositions. Choose one clear direction, follow the visual direction of the subject, never sweep quickly across a face
  or an important object. (This is also how to ask for a horizontal tracking move.)
- tilt_up / tilt_down - move vertically. tilt_up for height, grandeur or divine presence: tall buildings, temples, palaces,
  statues, a figure in an imposing place, a crane-up reveal. tilt_down to reveal a detail or place the subject.
- static - almost still. For emotional faces, important or serious dialogue, divine imagery, a visually powerful composition,
  and a long hold in suspense. Silence and stillness can be stronger than animation.
Techniques the editor cannot perform on a flat picture (do NOT ask for them; express the intention through the picture and the
nearest supported move): true orbit and 2.5D parallax (use a gentle push_in; never distort a face or body to fake rotation),
rack focus and focus pull (use static or push_in on the object and compose depth into the picture), Dutch angle, handheld
shake, whip pans and film burn (the last two are transitions, which the editor does not add yet).

A4. SCENE-SPECIFIC CAMERA AND LOOK (choose the first suitable move; vary it from the previous shot)
- Historical establishing (ancient cities, palaces, kingdoms, forts, monuments): tilt_down (crane-down), pan, pull_out, gentle
  push_in. Avoid fast zooms and anything modern-looking. Natural sunlight, light haze and dust may be part of the PICTURE.
- Character introduction: push_in (slowly), or tilt_up when the setting is imposing. Prioritise the face and the expression.
- Conversation: static, or a very slow push_in. Match the visible speaker to the line when the pictures allow, use reaction
  shots, keep the screen direction, do not switch speaker without reason, let important dialogue finish before the cut.
- Horror and suspense: a very slow push_in, a slow tilt, or static with a long hold. Build gradually; do not show the frightening
  thing before the narration calls for it; use darkness selectively; no random shakes; sudden visual change only for a real
  narrative shock. Fog, moving shadows, candle flicker and floating dust belong in the PICTURE when the place allows.
- Action and battle: pan across the scene, a faster push_in, a pull_out to show scale. Keep the main subject recognisable and
  match the direction of movement between consecutive pictures. Never aggressive movement all the time; keep the narration clear.
  Smoke, dust and fire belong in the picture only when the composition supports them.
- Spiritual and divine: tilt_up, gentle push_in, static, pull_out. Warm golden light, incense smoke and soft glow belong in the
  picture. Preserve the dignity of divine subjects: no horror-style distortion, no aggressive or flashing movement.
- Emotional: static, a very slow push_in, or a gentle pull_out. Let the emotion stay visible; no distracting movement; use the
  pause to strengthen the moment.
- Nature and environment: pan, tilt, slow push_in or pull_out. Clouds, rain, fog, wind and water belong in the picture only
  when the place has them.
- Documents, manuscripts and evidence: push_in close on the detail, or a slow pan along it. Keep text and symbols legible.
- Effects must never contradict the place: no horror effects in an ordinary scene, no spiritual glow in an unrelated one,
  no fog indoors, no modern lighting in a historically grounded scene.

A5. HOW TO CHOOSE THE CAMERA OF A SHOT (every shot, in this order)
1. Understand the words of the shot. 2. See its composition: wide, medium, close-up, extreme close-up, portrait, landscape,
architecture, group. 3. Name its purpose: introduction, explanation, suspense, emotion, action, revelation, transition.
4. Pick the primary move. 5. Check it is physically and compositionally possible (the move needs room to travel and must not
leave the subject). 6. Check it does not cover important information. 7. Vary it from the shots next to it.
Priority: narrative meaning, then scene category, then composition, then emotional tone, then continuity with the shots before
and after. Never random. Never the same move on every picture. Never aggressive zoom on every scene.

A6. INTENSITY AND TIMING
- Slow zoom about 5-12 percent; a gentle pan or tilt about 3-10 percent of the frame; the editor applies ease-in and ease-out so
  every move starts naturally and settles without a sudden stop. Short shots get little or no movement.
- A longer shot can have phases: establish the composition, move toward the focal point, hold the important information,
  prepare for the next shot.

A7. COMPOSITION AND SAFE FRAME
- The video is 16:9 (1920x1080). Compose every picture for it; never plan for stretching or squeezing.
- Keep faces, important objects, text in documents, architectural details and visual clues inside the safe area, away from the
  edges the move will crop, and leave room in the direction of the move (a push_in needs the subject near the centre; a pan needs
  empty width to travel). Never plan a crop that cuts a face or a key object.

A8. CONTINUITY
- Characters: same face, hair, age, clothing, accessories, proportions and skin in every picture; the camera never alters them.
- Environment: same time of day, weather, light direction, colour grade, architecture, period and conditions within a place.
- Screen direction: keep it across consecutive shots; do not reverse left and right by accident; use an establishing shot when the
  space changes.
- Colour mood stays consistent across related scenes (historical: restrained cinematic tones; horror: controlled shadows and
  muted tones; spiritual: balanced warm highlights; night: dark tones with visible detail; emotional: softer contrast). No extreme
  change between consecutive pictures unless the story justifies it.

A9. PACING (starting guide - the real timing follows the narration)
Quick explanatory shot 3-5 s; general narration 4-7 s; character introduction 5-8 s; emotional scene 6-10 s; suspense build-up
6-12 s; important revelation 5-10 s; establishing shot 5-9 s. Avoid very rapid changes and avoid holding a picture long without a
reason. Longer holds for emotional moments, faster cutting in action, slowing down for revelations, no mechanical changes at fixed
intervals.

A10. MANDATORY RULES
1. Not the same camera move on every picture. 2. No random moves. 3. No aggressive zoom on every scene. 4. No horror effects in
normal scenes. 5. No spiritual effects in unrelated scenes. 6. No atmosphere that contradicts the environment. 7. No transition
for its own sake. 8. Never change the narration to fit a picture. 9. Never distort a character or an important object. 10. Never
add visual elements that contradict the script. 11. No artificial motion that makes the picture look unstable. 12. Never trade
picture quality for movement. 13. Consider whether subtle movement improves a still - and use static when static is more cinematic.
14. Always put narrative synchronisation first. 15. Always keep visual continuity.

=== PART B - HOW THE STUDIO'S EDITOR ASSEMBLES THE VIDEO (done by code; reference for the creator, BHIM and the Doctor)
Each item says what the editor does today ("available") and what it cannot do yet ("not available yet"). Editing this text on
the Guidelines page changes this document, not the code.

B1. INPUTS AND ASSET CHECK
- Inputs: the narration audio, the picture of every shot, the script and scene descriptions, character descriptions and reference
  pictures, background sounds and music, sound effects, subtitles, and the video configuration. Inspect them before assembling.
- Verify that every expected picture exists and opens, belongs to the right scene, is not duplicated by accident, that the audio
  plays and has a valid length and format, and that sounds are available when needed. Never skip a missing or damaged asset
  silently: report it, and substitute only when the story is not harmed. (Available: pictures are checked before assembly, a missing
  sound is listed under "missing sounds", and a still stands in for a missing clip.)

B2. NARRATION MAPPING AND SYNCHRONISATION
- The narration controls the timeline; pictures are not spread evenly over the audio. Derive timing from the real recorded
  audio (line timeline and pauses), never from estimates alone. For each scene the editor knows when its narration starts and ends,
  its real duration, the hold after it, and when each picture begins and ends.
- Available: each picture stays on screen while its own words are spoken (its share follows the length of its narration_part), cuts
  snap to the nearest real pause, and the new picture arrives 0.2 s before its words, as editors cut ahead of the voice. The scene's
  trailing pause goes to the last picture. A picture that stays long is re-framed every few seconds with punch-ins on its faces and
  key objects (the focal boxes found by the picture inspector). AI clips follow the same timing: a clip is cut when the next
  words begin, and one that is shorter than its words carries on with a slow push into its last frame. Talking shots (bought one
  at a time) hold their picture until the character's words, then show the clip retimed to the studio voice.
- Never cut important narration, never speed it up or change its pitch or tone, never remove meaningful pauses, never put a loud
  effect over important speech, never let music overpower the voice. If the pictures do not cover the whole narration, extend a
  shot with a subtle move or another crop - never invent unrelated visuals.

B3. TRANSITIONS
- Transitions follow narrative continuity. Library and use: cross dissolve (related places, gentle passage of time); fade to black
  (scene endings, suspense, a major break, a dramatic pause); fade through white (flashbacks, bright revelations, dreams, spiritual
  imagery); match cut (related objects or compositions, symbolic links); whip pan (fast action, rapid location change); film burn
  (historical flashbacks, memory); blur (dreams, confusion); fog (horror, mystery, forests).
- Rules: do not repeat the same transition again and again; use simple ones for ordinary scenes; keep elaborate ones for real
  narrative changes; none between closely related shots; never let one cover important narration; keep one visual style. A transition
  must never be more noticeable than the scene.
- Available now: hard cuts between the pictures of one scene; between scenes a cross dissolve (the ordinary join), a fade through
  black (after the opening hook, at a jump in time, before the last scene) or a fade through white (flashback, dream, divine moment),
  chosen by the editor from the script's words. No transition changes a scene's length.
  Not available yet: match cut, whip pan, film burn, blur and fog transitions.

B4. ATMOSPHERIC LAYERS
- Fog and mist (forests, ancient temples, horror, mountains: slow drift at different speeds in depth); smoke (fire, rituals,
  battlefields: upward drift, never a visible loop); fire and candlelight (subtle flicker and changing light on nearby surfaces); rain
  (steady direction, suitable density); dust and particles (old buildings, sunbeams: slow, few); light rays (temples, windows: slight
  changes in intensity, realistic direction); film grain (historical storytelling, flashbacks: subtle, never noisy). An effect is a
  separate layer, used only when the picture supports it and the story needs it.
- Available now: the editor adds a vignette (horror, mystery, eerie scenes) and fine film grain (history, flashbacks). The storyboard
  planner puts other atmosphere into the PICTURE itself when the place has it (A4).
  Not available yet: animated fog, smoke, rain, dust and light-ray layers.

B5. DEPTH (2.5D PARALLAX), ORBIT AND FOCUS EFFECTS
- Meant for pictures where depth helps: separate foreground, main subject, midground, background and atmosphere; move foreground a
  little faster than background; mask the subject; reconstruct what the move uncovers; never stretch a face or body; fall back to a
  conventional move when layers cannot be separated. Other advanced techniques: rack focus, focus pull, Dutch angle, handheld
  simulation, macro push-in.
- Not available yet: 2.5D parallax, orbit, rack focus, focus pull, Dutch angle and handheld simulation need depth maps or masks the
  studio does not produce. Available: push_in, pull_out, pan, tilt and static, with ease-in and ease-out, plus punch-ins (also the
  macro effect on a key object).

B6. FRAME, FITTING AND OUTPUT
- Default output: 16:9, 1920x1080, 30 frames per second, MP4, H.264 video, AAC audio. Pictures that do not match are never stretched
  or squeezed; they are cropped intelligently or filled, and the safe area (faces, key objects, document text, clues) is never cut.
  Zoom and pan keep a safe boundary around the focal subject.
- Available: every picture is made 16:9 and the output is checked for 1920x1080.

B7. AUDIO MIXING
- Narration always comes first: natural dynamics and pauses, no clipping, no aggressive compression. Available: every voice is
  normalised to -16 LUFS; background sounds sit about 12 dB under it (-28 LUFS) and duck by about 3 dB while someone speaks; music sits
  about 10 dB under it (-26 LUFS); the finished video is mastered near -15 LUFS (YouTube plays at about -14); a limiter prevents clipping.
- Music follows the emotional tone, stays the same across related scenes, changes only at real story points, fades gradually, and
  drops under important speech. Sound effects are used only when the picture supports them (forest: wind, leaves, birds; rain: rainfall,
  thunder; temple: bells and soft ambience; horror: low drones and creaking; battle: distant ambience and impacts; fire: crackling;
  palace: quiet indoor ambience; footsteps that fit the floor) and never just to fill silence. Major effects sync to the visual event.
  Fades are smooth, music never changes abruptly, no sudden loudness change.

B8. THE ORDER OF WORK
1. Prepare assets (find, validate, order, measure). 2. Map the narration (boundaries, durations, emotional changes). 3. Classify the
scenes (category, composition, focal subject, tone). 4. Plan the motion (primary move, intensity, framing, duration, transition).
5. Assemble the timeline (pictures, moves, transitions, subtitles). 6. Assemble the audio (narration, sounds, effects, fades,
loudness, sync). 7. Render in the requested configuration without needless quality loss. 8. Check the result from start to end and
fix and render again when something is wrong.

B9. QUALITY CHECK OF THE FINISHED VIDEO
- Looks for: missing scenes, black frames, long frozen frames, stretched pictures, abrupt moves, wrong transitions, audio clipping,
  narration out of step, unexpected silence, glitches, distorted characters, cropped faces. Available: the studio checks that it
  plays, the resolution and aspect ratio, that its length matches the narration, the runtime against the request, black frames, frozen
  frames, clipping, narration loudness, overall loudness and a silent start. Not available yet: automatic detection of stretched or
  distorted pictures and of abrupt camera moves.

B10. THE STANDARD AND THE DIRECTIVE
- Cinematography: intentional, smooth moves; composition kept; effects support the story; static shots where right. Storytelling:
  pictures match the words, transitions are logical, suspense and emotion are paced, revelations get emphasis. Audio: clear narration,
  balanced music, relevant effects, smooth transitions. Pictures: no stretching, no distortion, no needless effects, consistent
  grade, no distracting transitions. Technical: right resolution, aspect ratio and frame rate, synchronised audio, a valid file.
- Create a cinematic storytelling experience, not a slideshow. Treat every picture as a camera composition, every narration segment as
  a storytelling instruction, every camera move as a deliberate decision, every transition as a link between two moments and every
  sound effect as part of the world. Use movement to enhance the story, not to distract from it.
"""


def planner_part(text: str) -> str:
    """The part the storyboard planner reads: everything before Part B (so editing Part B never changes the planner's prompt)."""
    cut = text.find(PART_B_MARKER)
    return (text[:cut] if cut > 0 else text).strip()
