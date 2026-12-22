"""Text from the web, YouTube or a model must never become markup in the page. Most templates escape each value with
esc() (or use the html`` helper, which escapes by default), but a value put into HTML unescaped is one forgotten call
away from a script running in the studio. This is a ratchet: the count of values not visibly escaped in HTML templates
may only go down, file by file. Many of those counted are safe (numbers, HTML built by another escaping template) -
new code uses html`` or esc() so that it doesn't have to be argued."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).with_name("html_unescaped_baseline.json")
SAFE = re.compile(r"^\s*(esc|safeUrl|html`|raw\(html`|Number\(|money\(|file\()")


def _skip_string(src: str, i: int, quote: str) -> int:
    i += 1
    while i < len(src) and src[i] != quote:
        i += 2 if src[i] == "\\" else 1
    return i + 1


def _template(src: str, i: int, found: list) -> int:
    """Scan the template literal starting at src[i] == '`'; append (static text, [expressions], escapes itself);
    return the end."""
    tagged = re.search(r"\bhtml\s*$", src[max(0, i - 8):i]) is not None        # html`...` escapes every value
    i += 1
    text, exprs = [], []
    while i < len(src) and src[i] != "`":
        if src[i] == "\\":
            i += 2
        elif src.startswith("${", i):
            start, depth, i = i + 2, 1, i + 2
            while i < len(src) and depth:
                c = src[i]
                if c in "'\"":
                    i = _skip_string(src, i, c)
                    continue
                if c == "`":
                    i = _template(src, i, found)
                    continue
                depth += c == "{"
                depth -= c == "}"
                i += 1
            exprs.append(src[start:i - 1])
        else:
            text.append(src[i])
            i += 1
    found.append(("".join(text), exprs, tagged))
    return i + 1


def unescaped(src: str) -> int:
    """Values put into HTML-looking templates (their text has a tag) without visible escaping."""
    found, i = [], 0
    while i < len(src):
        c = src[i]
        if src.startswith("//", i):
            i = src.find("\n", i) if src.find("\n", i) >= 0 else len(src)
        elif src.startswith("/*", i):
            i = src.find("*/", i) + 2 if src.find("*/", i) >= 0 else len(src)
        elif c in "'\"":
            i = _skip_string(src, i, c)
        elif c == "`":
            i = _template(src, i, found)
        else:
            i += 1
    return sum(1 for text, exprs, tagged in found if not tagged and re.search(r"<[a-zA-Z/]", text)
               for e in exprs if not SAFE.match(e))


def counts() -> dict:
    files = sorted(ROOT.glob("static/js/*.js")) + sorted(ROOT.glob("static/*.js"))
    return {str(f.relative_to(ROOT)): n for f in files if (n := unescaped(f.read_text(encoding="utf-8")))}


def test_values_put_into_html_unescaped_never_increase():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    now = counts()
    worse = {f: (baseline.get(f, 0), n) for f, n in now.items() if n > baseline.get(f, 0)}
    assert not worse, ("new values put into HTML without esc() or html`` (file: before, now) - escape them: " + str(worse))


def test_the_counter_sees_what_it_should():
    assert unescaped("el.innerHTML = `<b>${name}</b>`") == 1
    assert unescaped("el.innerHTML = `<b>${esc(name)}</b><a href='${safeUrl(u)}'>`") == 0
    assert unescaped("const u = `/api/${slug}/x`") == 0                       # not HTML
    assert unescaped("x = html`<li>${v}</li>`") == 0                           # the helper escapes every value
    assert unescaped("x = `<ul>${items.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>`") == 1   # the outer one


if __name__ == "__main__":       # python tests/test_html_escaping.py → write the current counts as the baseline
    BASELINE.write_text(json.dumps(counts(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
