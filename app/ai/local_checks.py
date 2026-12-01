"""Free picture checks that run on this computer - no AI call, no cost.

A picture that is almost the same as another shot of the same video (the "no redundancy" rule) is caught here by a
perceptual hash, before the paid AI inspector looks at anything. A duplicate is redrawn once with a different
framing; the AI inspector then only sees pictures that already passed.
"""
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

NEAR_SAME = 6          # of 64 bits: pictures this close look like the same picture to a viewer
FLAT = 3.0             # a picture with less brightness variation than this has no pattern to compare
_cache: Dict[Tuple[str, float], Optional[int]] = {}


def dhash(path: Path) -> Optional[int]:
    """A 64-bit fingerprint of the picture's brightness pattern (survives small colour and detail changes).
    None for a flat picture (nothing to compare)."""
    st = Path(path).stat()
    k = (str(path), st.st_mtime)
    if k in _cache:
        return _cache[k]
    with Image.open(path) as im:
        g = im.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(g.getdata())
    mean = sum(px) / len(px)
    if (sum((v - mean) ** 2 for v in px) / len(px)) ** 0.5 < FLAT:
        bits = None
    else:
        bits = 0
        for row in range(8):
            for col in range(8):
                bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    if len(_cache) > 2000:
        _cache.clear()
    _cache[k] = bits
    return bits


def distance(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def near_duplicates(picture: Path, others: List[Tuple[str, Path]], limit: int = NEAR_SAME) -> List[str]:
    """Ids of the other pictures that look almost identical to this one."""
    try:
        mine = dhash(picture)
    except (OSError, ValueError):
        return []
    if mine is None:
        return []
    same = []
    for sid, p in others:
        try:
            if p.exists() and p != picture:
                theirs = dhash(p)
                if theirs is not None and distance(mine, theirs) <= limit:
                    same.append(sid)
        except (OSError, ValueError):
            continue
    return same
