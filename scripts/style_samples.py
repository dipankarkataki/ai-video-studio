#!/usr/bin/env python3
"""Draw one example picture for each picture style, once, for the New video page. THIS COSTS MONEY.

    python scripts/style_samples.py          say what would be drawn and about what it costs; draws nothing
    python scripts/style_samples.py --yes    draw the missing ones with your Gemini key

The same scene is drawn in every style, so you compare the look and nothing else. Existing examples are kept.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

from app.studio import art_styles  # noqa: E402

SCENE = ("A young Indian woman holding a small oil lamp stands at the gate of an old stone house at dusk, an elderly man "
         "beside her, trees and a hill behind. No text or lettering.")
ABOUT_USD = 0.06            # per picture, from this studio's own ledger


def main() -> int:
    missing = [k for k in art_styles.STYLES if not (art_styles.SAMPLES / f"{k}.jpg").is_file()]
    print(f"{len(missing)} example picture(s) to draw, about ${len(missing) * ABOUT_USD:.2f}: {', '.join(missing) or 'none'}")
    if "--yes" not in sys.argv[1:] or not missing:
        return 0
    from app.ai import gemini
    art_styles.SAMPLES.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for key in missing:
            raw = Path(tmp) / f"{key}.png"
            gemini.image(f"{art_styles.bible(key)}\n\n{SCENE}", raw, aspect="16:9")
            Image.open(raw).convert("RGB").resize((480, 270), Image.LANCZOS).save(art_styles.SAMPLES / f"{key}.jpg", quality=82)
            print("drawn", key, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
