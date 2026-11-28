"""Check that the model IDs in .env exist for your key AND can do their job.
Run: .venv/bin/python -m app.check_models          (free: name + capability check)
     .venv/bin/python -m app.check_models --live   (also makes a tiny voice + image call, ~1-4 cents)
"""
import sys
import tempfile
from pathlib import Path

from app.core import config
from app.ai import gemini


def _can(label: str, name: str, actions: list) -> str:
    """Return '' if the model looks right for the job, else the reason it doesn't."""
    if label == "Video":
        if name.startswith("gemini-omni"):
            return ""  # Omni makes video through the Interactions API
        return "" if {"predictLongRunning", "generateVideos"} & set(actions) else "cannot generate video"
    if "generateContent" not in actions:
        return "cannot generate content"
    if label == "TTS" and "tts" not in name:
        return "not a text-to-speech model (no audio output)"
    if label == "Image" and "image" not in name and "banana" not in name:
        return "not an image model (no image output)"
    if label == "Text" and any(k in name for k in ("tts", "image", "embedding", "banana")):
        return "not a general text model"
    return ""


def main() -> None:
    live = "--live" in sys.argv
    print("Gemini models for your key:")
    try:
        models = {m.name.replace("models/", ""): (m.supported_actions or []) for m in gemini.client().models.list()}
    except Exception as e:  # noqa: BLE001
        print("  ❌ could not list models:", e)
        return
    hint = {"Text": ("pro", "argon", "flash"), "TTS": ("tts",), "Image": ("image", "banana"), "Video": ("veo", "omni")}
    for label, mid in [("Text", config.GEMINI_TEXT_MODEL), ("TTS", config.GEMINI_TTS_MODEL),
                       ("Image", config.GEMINI_IMAGE_MODEL), ("Video", config.VEO_MODEL)]:
        if mid not in models:
            problem = "not available to this key"
        else:
            problem = _can(label, mid, models[mid])
        print(f"  {'✅' if not problem else '❌'} {label}: {mid}" + (f"  - {problem}" if problem else ""))
        if problem:
            cands = [n for n, a in models.items() if any(k in n for k in hint[label]) and not _can(label, n, a)]
            print("     candidates:", ", ".join(sorted(cands)) or "none - " + (
                "Veo/Omni need a paid (billing-enabled) Google AI Studio project" if label == "Video" else "none found"))

    if live:
        tmp = Path(tempfile.mkdtemp())
        for label, fn in [("TTS", lambda: gemini.tts("नमस्ते", config.DEFAULT_VOICE, tmp / "t.wav")),
                          ("Image", lambda: gemini.image("A small brown owl on a branch, simple illustration", tmp / "i.png"))]:
            try:
                fn()
                print(f"  ✅ live {label} call worked")
            except Exception as e:  # noqa: BLE001
                print(f"  ❌ live {label} call failed: {str(e)[:200]}")

    print("\nffmpeg subtitle burn-in (libass):", "✅" if config.CAN_BURN_SUBTITLES else "❌ (.srt only)")
    print("Hindi text on thumbnails:", "✅" if config.pillow_can_shape_devanagari() or config.CAN_BURN_SUBTITLES else "❌ (add text in Canva)")


if __name__ == "__main__":
    main()
