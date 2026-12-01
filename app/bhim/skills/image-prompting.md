---
name: image-prompting
description: Write image prompts that give consistent, error-free pictures - one clear subject, real light, no text, same look across a set.
agents: media, creator
---
- **Structure the prompt**: subject and action, setting (place, time, the light sources that really exist there),
  composition (shot size, angle, focal point), style. One clear focal point.
- **Logic of the place.** Props, light and clothing must make sense for the era and location (no lantern inside a
  car, no fog indoors, no modern objects in an old setting). The mood comes from lighting, colour and framing, not
  from adding props.
- **People.** Name each main character once with the same exact description every time, and say where they are in the
  frame. One or two people read best. Background people are described loosely, never by an exact number.
- **Consistency across a set.** Pass the same `reference_files` (a character sheet, the approved style picture) to every
  image. Do not change a character's wardrobe or colours between images unless the story does.
- **No written text** in the picture: no letters, signs, captions or logos. Add text afterwards with a tool.
- **Vary the set.** Consecutive pictures must differ in shot size, angle or subject; never two near-identical pictures.
- **Always look at the result** with `inspect_file` before you list it. Redraw once if people are duplicated, hands or
  faces are broken, or the picture does not show what was asked. Never claim an image exists unless a tool made it.
