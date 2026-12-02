"""The page works on every screen: the right meta tags, the responsive stylesheet loaded last, an installable manifest with
icons, and the rules that keep small screens usable. (scripts/responsive_audit.py measures the real pages in Chrome.)"""
import json
import re
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"


def test_the_page_declares_a_responsive_viewport_and_loads_the_responsive_stylesheet_last():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    vp = re.search(r'<meta name="viewport" content="([^"]+)"', html).group(1)
    assert "width=device-width" in vp and "initial-scale=1" in vp and "viewport-fit=cover" in vp and "interactive-widget=resizes-content" in vp
    sheets = re.findall(r'<link rel="stylesheet" href="/static/([a-z.]+)"', html)
    assert sheets[-1] == "responsive.css" and sheets.index("ui.css") < sheets.index("responsive.css")
    assert '<meta name="theme-color"' in html and 'rel="manifest"' in html


def test_the_manifest_makes_the_page_installable_with_real_icons():
    m = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert m["display"] == "standalone" and m["start_url"] == "/" and m["name"]
    sizes = set()
    for icon in m["icons"]:
        path = STATIC / Path(icon["src"]).name
        assert path.exists(), icon["src"]
        assert Image.open(path).size == tuple(int(x) for x in icon["sizes"].split("x"))
        sizes.add(icon["sizes"])
    assert {"192x192", "512x512"} <= sizes


def test_the_stylesheet_keeps_small_screens_usable():
    css = (STATIC / "responsive.css").read_text(encoding="utf-8")
    for needle in ("@media (max-width: 380px)", "@media (max-width: 700px), (pointer: coarse)", "min-height: 40px", "env(safe-area-inset",
                   "table.tbl, table.grid { display: block", "@media (min-width: 1800px)", "@media (min-width: 2400px)",
                   "(max-height: 520px) and (orientation: landscape)", "prefers-reduced-motion", "#updateBanner { position: static"):
        assert needle in css, needle
    assert "overflow-x: hidden" not in css.split("body {", 1)[-1][:200]          # sideways scrolling is fixed at its cause, never hidden


def test_the_page_files_are_served_to_remote_devices_without_signing():
    from app.core import remote
    for path in ("/static/responsive.css", "/static/manifest.webmanifest", "/static/icon-192.png", "/static/icon-512.png"):
        assert remote.classify("GET", path) == "public", path
