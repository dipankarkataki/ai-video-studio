#!/usr/bin/env python3
"""Responsive audit: opens every page of the RUNNING studio at many screen widths in headless Chrome and reports what breaks.

  .venv/bin/python scripts/responsive_audit.py [--studio http://127.0.0.1:8000] [--widths 320,360,412,...] [--shots DIR]

For each page and width it reports: horizontal overflow (the page scrolls sideways), the outermost elements that stick out past
the screen, and touch targets that are too small (on phones). Nothing is written into the studio; a tiny local proxy serves the
harness page on the same origin so the pages can be measured. Needs Google Chrome (or set CHROME=/path/to/chrome).
"""
import argparse
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

CHROME = os.environ.get("CHROME") or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WIDTHS = [320, 360, 412, 600, 768, 1024, 1280, 1536, 1920, 2560]
PAGES = ["chat", "new", "grow", "publish", "projects", "runs", "channels", "library", "library/sounds", "library/trash", "agents",
         "guidelines", "doctor", "tracking", "remote", "settings", "settings/usage", "settings/system"]
PROJECT_TABS = ["overview", "script", "scenes", "voice", "publish", "files", "history"]

HARNESS = r"""<!doctype html><meta charset="utf-8"><title>audit</title><body style="margin:0">
<script>
const CFG = __CFG__;
const sel = (el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
  (typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
function audit(win) {
  const d = win.document, de = d.documentElement, vw = de.clientWidth;
  const out = { vw, docW: de.scrollWidth, over: Math.max(0, de.scrollWidth - vw), offenders: [], tiny: 0, tinyEx: [], blank: !d.body.innerText.trim() };
  const fixedAncestor = (el) => { for (let p = el; p && p !== d.body; p = p.parentElement) { const s = win.getComputedStyle(p).position; if (s === 'fixed') return true; } return false; };
  const scroller = (el) => { for (let p = el.parentElement; p && p !== d.body; p = p.parentElement) { const cs = win.getComputedStyle(p);
      if (/(auto|scroll|hidden|clip)/.test(cs.overflowX) && p.clientWidth <= vw + 1) return true; } return false; };
  const bad = new Set();
  for (const el of d.querySelectorAll('body *')) {
    if (el.closest('[hidden]') || ['SCRIPT', 'STYLE', 'OPTION'].includes(el.tagName)) continue;
    const cs = win.getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || fixedAncestor(el) || scroller(el)) continue;
    if (r.right > vw + 1 || r.left < -1) bad.add(el);
  }
  for (const el of bad) if (!bad.has(el.parentElement)) out.offenders.push([sel(el) + ' < ' + sel(el.parentElement) + ' < ' + sel(el.parentElement.parentElement || el.parentElement), Math.round(el.getBoundingClientRect().left), Math.round(el.getBoundingClientRect().right), (el.innerText || '').trim().slice(0, 30)]);
  out.offenders = out.offenders.slice(0, 8);
  // text crushed into a sliver (one word or letter per line): it fits the screen but cannot be read
  out.crushed = [];
  if (vw <= 700) for (const el of d.querySelectorAll('body *')) {
    const text = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent.trim()).join(' ');
    if (text.length < 12 || el.closest('[hidden]') || ['SCRIPT', 'STYLE', 'OPTION', 'TEXTAREA'].includes(el.tagName)) continue;
    const r = el.getBoundingClientRect(), cs = win.getComputedStyle(el);
    if (cs.visibility === 'hidden' || !r.width) continue;
    const line = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
    if (r.width < 90 && r.height > line * 3.5 && out.crushed.length < 4) out.crushed.push([sel(el), Math.round(r.width), Math.round(r.height), text.slice(0, 30)]);
  }
  if (vw <= 700) for (const el of d.querySelectorAll('button, a[href], input:not([type=hidden]), select, summary, textarea')) {
    if (el.closest('[hidden]')) continue;
    const cs = win.getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue;
    if (el.tagName === 'A' && cs.display === 'inline') continue;       // a link inside a sentence is not a separate target
    if ((el.type === 'checkbox' || el.type === 'radio') && el.closest('label, .switch, .fcheck, td, th')) continue;
    if (r.height < 32 || (r.width < 32 && !(el.type === 'checkbox' || el.type === 'radio'))) { out.tiny++; if (out.tinyEx.length < 4) out.tinyEx.push([sel(el), Math.round(r.width), Math.round(r.height), (el.innerText || el.title || '').trim().slice(0, 20)]); }
  }
  return out;
}
function measure(route, w) {
  return new Promise((resolve) => {
    const f = document.createElement('iframe');
    f.style.cssText = `width:${w}px;height:900px;border:0;position:absolute;left:0;top:0;visibility:hidden`;
    let done = false;
    const finish = (r) => { if (done) return; done = true; try { f.remove(); } catch (e) {} resolve({ route, w, ...r }); };
    f.onload = () => setTimeout(() => { try { finish(audit(f.contentWindow)); } catch (e) { finish({ error: String(e) }); } }, CFG.wait);
    setTimeout(() => finish({ error: 'timeout' }), CFG.wait + 15000);
    f.src = '/#' + route;
    document.body.appendChild(f);
  });
}
(async () => {
  const results = [];
  for (const route of CFG.routes) {
    results.push(...await Promise.all(CFG.widths.map((w) => measure(route, w))));
    await fetch('/__progress', { method: 'POST', body: JSON.stringify({ route }) });
  }
  await fetch('/__result', { method: 'POST', body: JSON.stringify(results) });
})();
</script>"""


SHOT = """<!doctype html><meta charset="utf-8"><body style="margin:0;background:#888">
<iframe src="/#__ROUTE__" style="width:__W__px;height:__H__px;border:0;display:block;background:#fff"></iframe>"""


def screenshot(studio_url: str, route: str, w: int, h: int, out: str, prof: str) -> None:
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={prof}", "--hide-scrollbars",
                    "--virtual-time-budget=9000", f"--window-size={max(w, 520)},{h}", f"--screenshot={out}",
                    f"{studio_url}/__shot?route={route}&w={w}&h={h}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)


def serve(studio: str, cfg: dict, box: dict):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/__shot"):
                from urllib.parse import parse_qs, urlparse
                q = parse_qs(urlparse(self.path).query)
                body = (SHOT.replace("__ROUTE__", q["route"][0].replace('"', "")).replace("__W__", str(int(q["w"][0])))
                        .replace("__H__", str(int(q["h"][0])))).encode()
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body)
                return
            if self.path.startswith("/__audit"):
                body = HARNESS.replace("__CFG__", json.dumps(cfg)).encode()
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body)
                return
            try:
                req = urllib.request.Request(studio + self.path, headers={"Accept": self.headers.get("Accept", "*/*")})  # noqa: S310 - local studio only
                with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
                    data = r.read()
                    self.send_response(r.status)
                    for k in ("Content-Type", "Cache-Control"):
                        if r.headers.get(k):
                            self.send_header(k, r.headers[k])
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers(); self.wfile.write(data)
            except Exception:  # noqa: BLE001
                self.send_response(502); self.end_headers()

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n)
            if self.path == "/__result":
                box["results"] = json.loads(body)
            elif self.path == "/__progress":
                box["progress"] = json.loads(body)["route"]
            self.send_response(200); self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--studio", default="http://127.0.0.1:8000")
    ap.add_argument("--widths", default=",".join(map(str, WIDTHS)))
    ap.add_argument("--wait", type=int, default=3500, help="milliseconds to let each page load its data")
    ap.add_argument("--only", default="", help="comma list of routes to check")
    ap.add_argument("--shots", default="", help="also save screenshots of a few pages at phone/tablet/desktop widths into this folder")
    a = ap.parse_args()
    if not os.path.exists(CHROME):
        print("Google Chrome was not found. Set CHROME=/path/to/chrome"); return 2
    if not a.studio.startswith(("http://127.0.0.1", "http://localhost")):
        print("The audit only looks at a studio on this computer (http://127.0.0.1:8000)."); return 2
    projects = json.loads(urllib.request.urlopen(a.studio + "/api/projects", timeout=20).read())  # noqa: S310
    done = [p for p in projects if p.get("stage") in ("done", "review") and not p.get("part_of")] or projects
    routes = a.only.split(",") if a.only else PAGES + [f"p/{p['slug']}/{t}" for p in done[:1] for t in PROJECT_TABS]
    if not a.only and len(projects) > 1:
        other = next((p for p in projects if p not in done[:1] and not p.get("part_of")), None)
        if other:
            routes += [f"p/{other['slug']}/overview", f"p/{other['slug']}/script"]
    widths = [int(x) for x in a.widths.split(",")]
    box: dict = {}
    if a.shots:                       # screenshots of what the audit measures: phone, tablet, laptop
        os.makedirs(a.shots, exist_ok=True)
        srv = serve(a.studio, {}, box)
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        prof = tempfile.mkdtemp(prefix="resp-shot-")
        try:
            for route in (a.only.split(",") if a.only else ["projects", "publish", "new"]):
                for w, h in ((390, 1400), (820, 1300), (1440, 900)):
                    screenshot(base, route, w, h, os.path.join(a.shots, f"{route.replace('/', '_')}-{w}.png"), prof)
        finally:
            shutil.rmtree(prof, ignore_errors=True)
        print("Screenshots in", a.shots)
        return 0
    srv = serve(a.studio, {"routes": routes, "widths": widths, "wait": a.wait}, box)
    url = f"http://127.0.0.1:{srv.server_address[1]}/__audit"
    prof = tempfile.mkdtemp(prefix="resp-audit-")
    chrome = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", f"--user-data-dir={prof}",
                               "--window-size=1400,1000", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    try:
        while "results" not in box and time.time() - t0 < 60 + len(routes) * (a.wait / 1000 + 18):
            time.sleep(1)
    finally:
        chrome.terminate()
        shutil.rmtree(prof, ignore_errors=True)
    res = box.get("results")
    if not res:
        print("No result (Chrome did not finish). Last page reached:", box.get("progress")); return 2
    bad = [r for r in res if r.get("error") or r.get("over") or r.get("offenders") or r.get("crushed") or r.get("blank")]
    print(f"Checked {len(routes)} pages x {len(widths)} widths = {len(res)} views.")
    for r in sorted(bad, key=lambda r: (r["route"], r["w"])):
        if r.get("error"):
            print(f"  ✗ {r['route']} @{r['w']}: {r['error']}"); continue
        print(f"  ✗ {r['route']} @{r['w']}: " + ("BLANK " if r.get("blank") else "") + (f"scrolls sideways by {r['over']}px " if r.get("over") else "")
              + "; ".join(f"{o[0]} [{o[1]}..{o[2]}] '{o[3]}'" for o in r.get("offenders", [])[:4])
              + "".join(f" CRUSHED {c[0]} {c[1]}x{c[2]} '{c[3]}'" for c in r.get("crushed", [])))
    tiny = {}
    for r in res:
        if r.get("tiny"):
            tiny.setdefault(r["route"], []).append(r)
    small = [r for r in res if r["w"] <= 700 and r.get("tiny")]
    print(f"\nSmall touch targets (under 32px) on phone widths: {sum(r['tiny'] for r in small)} in {len({r['route'] for r in small})} pages")
    for route, rows in list(tiny.items())[:30]:
        ex = rows[0]["tinyEx"][:3]
        print(f"  {route}: " + "; ".join(f"{e[0]} {e[1]}x{e[2]} '{e[3]}'" for e in ex))
    print("\nOK" if not bad else f"\n{len(bad)} views need fixing.")
    json.dump(res, open(os.path.join(tempfile.gettempdir(), "responsive-audit.json"), "w"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
