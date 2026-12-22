"""Picture styles you can choose for a video, and which genres each suits.

The chosen style becomes the script's "visual style" text, which every character sheet, scene picture and thumbnail
is drawn with. It adds no AI call. "" (Auto) keeps the genre's own look, as before. The recommendations are editorial
judgement, not measurements.
"""
from typing import Dict, Optional

from app.core.config import ROOT

SAMPLES = ROOT / "static" / "img" / "styles"        # one example picture per style, when it has been made
STYLES: Dict[str, tuple] = {                         # id: (label, one line for you, the look given to the picture model)
    "realistic": ("Realistic", "Looks like a film photograph",
                  "Photoreal cinematic live-action look: real skin and fabric textures, natural film lighting, "
                  "shallow depth of field, rich but believable colour grading."),
    "noir": ("Realistic noir", "Dark, high contrast, rainy nights",
             "Photoreal neo-noir: hard low-key lighting, deep shadows, wet reflective streets, lamp and neon light, "
             "desaturated colour with one strong accent."),
    "anime": ("Anime", "Sharp lines, flat shading, big expressions",
              "Modern Japanese anime illustration: clean sharp line art, cel shading, expressive large eyes, dramatic "
              "lighting and detailed painted backgrounds."),
    "painted_anime": ("Hand-painted anime (Ghibli-like)", "Soft, warm, watercolour skies",
                      "Soft hand-painted animated feature look: gentle line work, simple rounded faces, lush watercolour "
                      "and gouache backgrounds, warm natural light, a calm sense of wonder."),
    "animated_3d": ("3D animated", "Like a modern animated film",
                    "High-quality 3D animated feature look: smooth rounded characters, expressive faces, soft global "
                    "illumination, bright saturated colour."),
    "cartoon_2d": ("2D cartoon", "Bold outlines, flat bright colour",
                   "Flat 2D cartoon: bold clean outlines, flat bright colours, simple shapes, exaggerated expressions "
                   "and poses, uncluttered backgrounds."),
    "graphic_novel": ("Graphic novel", "Inked comic panels",
                      "Graphic novel illustration: confident ink lines, heavy shadows, textured limited palette, "
                      "dramatic comic-panel composition, no speech bubbles or lettering."),
    "watercolour": ("Watercolour storybook", "Gentle picture-book paintings",
                    "Watercolour picture-book illustration: soft washes, visible paper texture, delicate outlines, "
                    "pastel colours, cosy and friendly."),
    "devotional_art": ("Indian devotional art", "Golden, ornate, divine light",
                       "Indian devotional painting: luminous golden light, rich jewel colours, ornate jewellery and "
                       "temple detail, serene majestic figures, soft divine glow."),
    "cinematic_semi_realistic": (
        "Cinematic Semi-Realistic", "Believable human proportions, refined realistic textures and cinematic film aesthetics.",
        "Cinematic semi-realistic visual storytelling with believable human anatomy and natural facial proportions, "
        "refined yet realistic skin texture, detailed hair and fabric materials, expressive but restrained facial "
        "features, physically plausible lighting, cinematic depth of field, carefully composed film frames, detailed "
        "environments, realistic shadows, sophisticated colour grading, natural atmospheric perspective, premium "
        "cinematic production quality. Characters must retain believable human proportions and realistic physical "
        "characteristics while having a subtly refined artistic appearance. The result should resemble a high-budget "
        "cinematic film with a restrained semi-realistic artistic treatment. Avoid anime characteristics, exaggerated "
        "cartoon features, toy-like 3D rendering, plastic skin, artificial facial proportions, flat illustration "
        "aesthetics and excessive visual stylisation."),
}
BEST: Dict[str, tuple] = {                           # genre: (best suited, then what also works)
    "devotional": ("devotional_art", "realistic", "cinematic_semi_realistic"),
    "educational": ("animated_3d", "cartoon_2d"),
    "history": ("realistic", "graphic_novel", "cinematic_semi_realistic"),
    "horror": ("realistic", "graphic_novel", "anime"),
    "mystery": ("noir", "graphic_novel", "cinematic_semi_realistic"),
    "fantasy": ("painted_anime", "anime", "animated_3d", "cinematic_semi_realistic"),
    "scifi": ("anime", "realistic", "animated_3d"),
    "comedy": ("cartoon_2d", "animated_3d"),
    "kids": ("animated_3d", "watercolour", "painted_anime"),
    "motivational": ("realistic", "graphic_novel", "cinematic_semi_realistic"),
    "drama": ("realistic", "anime", "painted_anime", "cinematic_semi_realistic"),
}
# Cinematic Semi-Realistic is added last to each list above, so every genre's earlier recommendations stay as they were.
# It covers mythological, spiritual and folklore stories (devotional), historical drama and mysteries, fantasy,
# motivational and emotional drama. There is no folklore or action genre, and any style can be chosen for any genre.


def known(style: str) -> str:
    """The style id, or "" (Auto) for anything unknown."""
    return style if style in STYLES else ""


def bible(style: str) -> Optional[str]:
    return STYLES[style][2] if style in STYLES else None


def instruction(style: str) -> str:
    """For the script writer, in the call it already makes. "" for Auto."""
    look = bible(style)
    return (f"PICTURE STYLE chosen by the creator (use it as the style_bible, and describe characters and visuals to suit "
            f"it instead of the genre's usual look): {look}") if look else ""


def apply(d: dict, style: str) -> None:
    """Record the choice on one project and give its script that look. Auto puts the script's own look back.
    Choosing the same style again changes nothing, so a look you edited by hand stays."""
    settings, script = d["settings"], d.get("script")
    changed = settings.get("art_style", "") != style
    settings["art_style"], settings["art_asked"] = style, True
    if not script or not script.get("style_bible") or not changed:
        return
    if style:
        script.setdefault("style_auto", script["style_bible"])
        script["style_bible"] = STYLES[style][2]
    elif script.get("style_auto"):
        script["style_bible"] = script.pop("style_auto")


def drawn(d: dict) -> int:
    """Pictures of this project already drawn: they keep their look until they are redrawn."""
    script = d.get("script") or {}
    shots = sum(1 for sc in script.get("scenes", []) for sh in sc.get("shots") or [] if sh.get("image"))
    return shots + sum(1 for c in script.get("characters", []) if c.get("ref_image"))


def public() -> list:
    out = []
    for key, (label, about, _) in STYLES.items():
        sample = SAMPLES / f"{key}.jpg"
        out.append({"id": key, "label": label, "about": about,
                    "sample": f"/static/img/styles/{key}.jpg" if sample.is_file() else None,
                    "best": [g for g, ids in BEST.items() if ids[0] == key],
                    "also": [g for g, ids in BEST.items() if key in ids[1:]]})
    return out
