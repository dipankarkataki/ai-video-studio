#!/usr/bin/env python3
"""The evaluation set.

    python scripts/eval.py                 check the recorded answers in tests/eval/ (free)
    python scripts/eval.py --live --yes    ask Google the same questions and check those answers (COSTS MONEY)

A live run uses your key and your spending limits, and prints what the ledger counted for it.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.intelligence import evaluate  # noqa: E402

LIVE = {
    "research": lambda llm: llm.research("why owls are awake at night", 1.0, "general", "", "", ""),
    "review": lambda llm: llm.review_script({"title_hi": "कुआँ", "scenes": [
        {"id": 1, "narration_hi": "आज मौसम अच्छा है।", "visual_en": "a well", "beats": []},
        {"id": 2, "narration_hi": "कुएँ से आवाज़ आई।", "visual_en": "dark water", "beats": []}]}, "horror",
        {"duration_min": 1, "language_style": "simple"}, None),
    "titles": lambda llm: {"titles": llm.title_ideas({"title_hi": "कुआँ", "scenes": [{"id": 1, "narration_hi": "कुएँ से आवाज़ आई।"}]})},
}


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--live", action="store_true")
    a.add_argument("--yes", action="store_true", help="confirm that a live run may spend money")
    args = a.parse_args()
    if args.live and not args.yes:
        print("A live run costs money. Add --yes to confirm.")
        return 2
    bad = 0
    for f in sorted((ROOT / "tests" / "eval").glob("*.json")):
        c = json.loads(f.read_text(encoding="utf-8"))
        answer = c["answer"]
        if args.live:
            if c["kind"] not in LIVE:
                print(f"{c['kind']}: no live question (it needs your channel's data) - skipped")
                continue
            from app.ai import llm
            from app.core import costs
            costs.project.set("other")
            costs.step.set("eval")
            with costs.meter("eval") as m:
                answer = LIVE[c["kind"]](llm)
            print(f"{c['kind']}: ${m.usd:.4f} counted")
        found = evaluate.problems(c["kind"], answer, c["case"])
        bad += len(found)
        print(f"{c['kind']}: " + ("ok" if not found else "; ".join(found)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
