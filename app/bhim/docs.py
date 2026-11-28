"""Built-in document builders (trusted code, runs in-process): PDF, DOCX, EPUB, HTML, MD, TXT, XLSX, CSV, SVG, GIF.

Content comes in as simple Markdown: # headings, paragraphs, - bullets, 1. numbered, **bold**, *italic*,
![caption](image-file) and --- page breaks. Hindi (Devanagari) is shaped correctly in PDFs (fpdf2 + HarfBuzz,
Mukta font).
"""
import csv
import html
import re
import uuid
import zipfile
from pathlib import Path
from typing import Callable, List, Optional

from defusedxml import ElementTree as DefusedET

from app.core.config import FONTS_DIR

FONT_REG = FONTS_DIR / "Mukta-SemiBold.ttf"
FONT_BOLD = FONTS_DIR / "Mukta-Bold.ttf"


# ---------------------------------------------------------------- markdown → blocks

def parse_md(md: str) -> List[tuple]:
    """→ [(kind, text_or_path, level)] kinds: h, p, ul, ol, img, hr, pb"""
    blocks, para = [], []

    def flush():
        if para:
            blocks.append(("p", " ".join(para).strip(), 0))
            para.clear()
    for raw in (md or "").splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            flush()
            continue
        if m := re.match(r"^(#{1,4})\s+(.*)", s):
            flush(); blocks.append(("h", m.group(2).strip(), len(m.group(1))))
        elif m := re.match(r"^!\[(.*?)\]\((.+?)\)", s):
            flush(); blocks.append(("img", m.group(2).strip(), 0)); blocks.append(("cap", m.group(1), 0)) if m.group(1) else None
        elif re.match(r"^[-*•]\s+", s):
            flush(); blocks.append(("ul", re.sub(r"^[-*•]\s+", "", s), 0))
        elif re.match(r"^\d+[.)]\s+", s):
            flush(); blocks.append(("ol", re.sub(r"^\d+[.)]\s+", "", s), int(re.match(r"^(\d+)", s).group(1))))
        elif s in ("---", "***", "___"):
            flush(); blocks.append(("pb", "", 0))
        else:
            para.append(s)
    flush()
    return blocks


def _inline_html(t: str) -> str:
    t = html.escape(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*(?!\*)(.+?)\*", r"<em>\1</em>", t)
    return t


def md_to_html_body(md: str, img_src: Callable[[str], str] = lambda p: p) -> str:
    out, lst = [], None
    for kind, text, lvl in parse_md(md):
        if kind not in ("ul", "ol") and lst:
            out.append(f"</{lst}>"); lst = None
        if kind == "h":
            out.append(f"<h{lvl}>{_inline_html(text)}</h{lvl}>")
        elif kind == "p":
            out.append(f"<p>{_inline_html(text)}</p>")
        elif kind in ("ul", "ol"):
            if lst != kind:
                if lst:
                    out.append(f"</{lst}>")
                out.append(f"<{kind}>"); lst = kind
            out.append(f"<li>{_inline_html(text)}</li>")
        elif kind == "img":
            out.append(f'<figure><img src="{html.escape(img_src(text))}" alt=""/></figure>')
        elif kind == "cap":
            out.append(f"<p class=\"cap\"><em>{_inline_html(text)}</em></p>")
        elif kind in ("hr", "pb"):
            out.append("<hr/>")
    if lst:
        out.append(f"</{lst}>")
    return "\n".join(out)


CSS = ("body{font-family:'Mukta','Noto Sans Devanagari',sans-serif;line-height:1.7;max-width:760px;margin:auto;"
       "padding:24px;color:#1d1d1f}h1,h2,h3{line-height:1.3}figure{margin:16px 0;text-align:center}"
       "img{max-width:100%;border-radius:6px}.cap{text-align:center;color:#666;font-size:.9em}")


# ---------------------------------------------------------------- writers

def write_text(md: str, out: Path) -> Path:
    out.write_text(md, encoding="utf-8")
    return out


def write_html(title: str, md: str, out: Path, base: Path) -> Path:
    body = md_to_html_body(md, lambda p: (base / p).name if (base / p).exists() else p)
    out.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
                   f"<style>{CSS}</style></head><body><h1>{html.escape(title)}</h1>{body}</body></html>",
                   encoding="utf-8")
    return out


def write_pdf(title: str, md: str, out: Path, base: Path, cover: Optional[Path] = None, author: str = "") -> Path:
    from fpdf import FPDF
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_font("Mukta", "", str(FONT_REG))
    pdf.add_font("Mukta", "B", str(FONT_BOLD))
    pdf.add_font("Mukta", "I", str(FONT_REG))
    pdf.add_font("Mukta", "BI", str(FONT_BOLD))
    pdf.set_text_shaping(True)  # correct Devanagari conjuncts and matras
    pdf.set_title(title)
    if author:
        pdf.set_author(author)
    W = pdf.w - pdf.l_margin - pdf.r_margin

    if cover and cover.exists():
        pdf.add_page()
        pdf.image(str(cover), x=0, y=0, w=pdf.w, h=pdf.h, keep_aspect_ratio=True)
    pdf.add_page()
    pdf.set_font("Mukta", "B", 24)
    pdf.multi_cell(W, 12, title, align="C")
    if author:
        pdf.set_font("Mukta", "", 13)
        pdf.multi_cell(W, 8, author, align="C")
    pdf.ln(6)
    for kind, text, lvl in parse_md(md):
        pdf.set_x(pdf.l_margin)
        if kind in ("p", "ul", "ol"):  # fpdf2's markdown uses __x__ for italics
            text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"__\1__", text)
        if kind == "h":
            size = {1: 20, 2: 16, 3: 14, 4: 12}[lvl]
            if lvl == 1 and pdf.get_y() > 60:
                pdf.add_page()
            pdf.ln(3)
            pdf.set_font("Mukta", "B", size)
            pdf.multi_cell(W, size * 0.6, text)
            pdf.ln(1)
        elif kind == "p":
            pdf.set_font("Mukta", "", 12)
            pdf.multi_cell(W, 7, text, markdown=True)
            pdf.ln(2)
        elif kind in ("ul", "ol"):
            pdf.set_font("Mukta", "", 12)
            pdf.multi_cell(W, 7, ("•  " if kind == "ul" else f"{lvl}.  ") + text, markdown=True)
        elif kind == "img":
            p = base / text
            if p.exists():
                from PIL import Image
                iw, ih = Image.open(p).size
                w = min(W, 160)
                h = w * ih / iw
                if pdf.get_y() + h > pdf.h - 20:
                    pdf.add_page()
                pdf.image(str(p), x=pdf.l_margin + (W - w) / 2, w=w)
                pdf.ln(2)
        elif kind == "cap":
            pdf.set_font("Mukta", "I", 10)
            pdf.multi_cell(W, 6, text, align="C")
            pdf.ln(2)
        elif kind == "pb":
            pdf.add_page()
    pdf.output(str(out))
    return out


def write_docx(title: str, md: str, out: Path, base: Path, cover: Optional[Path] = None, author: str = "") -> Path:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches
    doc = Document()
    doc.core_properties.title = title
    if author:
        doc.core_properties.author = author
    if cover and cover.exists():
        doc.add_picture(str(cover), width=Inches(6))
        doc.add_page_break()
    doc.add_heading(title, 0)
    for kind, text, lvl in parse_md(md):
        if kind == "h":
            doc.add_heading(text, min(lvl, 4))
        elif kind in ("p", "ul", "ol", "cap"):
            style = {"ul": "List Bullet", "ol": "List Number"}.get(kind)
            para = doc.add_paragraph(style=style) if style else doc.add_paragraph()
            for part in re.split(r"(\*\*.+?\*\*|(?<!\*)\*(?!\*).+?\*)", text):
                if part.startswith("**") and part.endswith("**"):
                    para.add_run(part[2:-2]).bold = True
                elif part.startswith("*") and part.endswith("*") and len(part) > 1:
                    para.add_run(part[1:-1]).italic = True
                elif part:
                    para.add_run(part)
            if kind == "cap":
                para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "img" and (base / text).exists():
            doc.add_picture(str(base / text), width=Inches(5.5))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "pb":
            doc.add_page_break()
    doc.save(str(out))
    return out


def write_epub(title: str, chapters: List[dict], out: Path, base: Path, cover: Optional[Path] = None,
               author: str = "", lang: str = "hi") -> Path:
    """chapters: [{title, markdown}] → EPUB 3 (images referenced in markdown are embedded)."""
    uid = f"urn:uuid:{uuid.uuid4()}"
    images, manifest, spine, nav = {}, [], [], []

    def img_src(p):
        f = base / p
        if not f.exists():
            return p
        key = f"img{len(images) + 1}{f.suffix.lower()}"
        images.setdefault(f, key)
        return f"images/{images[f]}"

    pages = []
    for i, ch in enumerate(chapters, 1):
        body = md_to_html_body(ch.get("markdown", ""), img_src)
        pages.append((f"ch{i}.xhtml", ch.get("title", f"Chapter {i}"),
                      f"<?xml version='1.0' encoding='utf-8'?><html xmlns='http://www.w3.org/1999/xhtml' "
                      f"xml:lang='{lang}'><head><title>{html.escape(ch.get('title', ''))}</title>"
                      f"<link rel='stylesheet' href='style.css'/></head><body><h1>{html.escape(ch.get('title', ''))}</h1>"
                      f"{body}</body></html>"))
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", "<?xml version='1.0'?><container version='1.0' "
                   "xmlns='urn:oasis:names:tc:opendocument:xmlns:container'><rootfiles><rootfile "
                   "full-path='OEBPS/content.opf' media-type='application/oebps-package+xml'/></rootfiles></container>")
        z.writestr("OEBPS/style.css", CSS)
        manifest.append("<item id='css' href='style.css' media-type='text/css'/>")
        if cover and cover.exists():
            z.write(cover, f"OEBPS/images/cover{cover.suffix.lower()}")
            mt = "image/png" if cover.suffix.lower() == ".png" else "image/jpeg"
            manifest.append(f"<item id='cover-image' href='images/cover{cover.suffix.lower()}' media-type='{mt}' properties='cover-image'/>")
        for name, ttl, xhtml in pages:
            z.writestr(f"OEBPS/{name}", xhtml)
            iid = name.split(".")[0]
            manifest.append(f"<item id='{iid}' href='{name}' media-type='application/xhtml+xml'/>")
            spine.append(f"<itemref idref='{iid}'/>")
            nav.append(f"<li><a href='{name}'>{html.escape(ttl)}</a></li>")
        for f, key in images.items():
            z.write(f, f"OEBPS/images/{key}")
            mt = {".png": "image/png", ".gif": "image/gif", ".svg": "image/svg+xml"}.get(f.suffix.lower(), "image/jpeg")
            manifest.append(f"<item id='{key.split('.')[0]}' href='images/{key}' media-type='{mt}'/>")
        z.writestr("OEBPS/nav.xhtml", "<?xml version='1.0' encoding='utf-8'?><html xmlns='http://www.w3.org/1999/xhtml' "
                   "xmlns:epub='http://www.idpf.org/2007/ops'><head><title>Contents</title></head><body>"
                   f"<nav epub:type='toc'><h1>Contents</h1><ol>{''.join(nav)}</ol></nav></body></html>")
        manifest.append("<item id='nav' href='nav.xhtml' media-type='application/xhtml+xml' properties='nav'/>")
        z.writestr("OEBPS/content.opf", "<?xml version='1.0' encoding='utf-8'?><package xmlns='http://www.idpf.org/2007/opf' "
                   "version='3.0' unique-identifier='bid'><metadata xmlns:dc='http://purl.org/dc/elements/1.1/'>"
                   f"<dc:identifier id='bid'>{uid}</dc:identifier><dc:title>{html.escape(title)}</dc:title>"
                   f"<dc:language>{lang}</dc:language><dc:creator>{html.escape(author or 'BHIM Studio')}</dc:creator>"
                   "<meta property='dcterms:modified'>2026-01-01T00:00:00Z</meta></metadata>"
                   f"<manifest>{''.join(manifest)}</manifest><spine>{''.join(spine)}</spine></package>")
    return out


def write_xlsx(sheets: List[dict], out: Path) -> Path:
    """sheets: [{name, columns: [..], rows: [[..]]}] - values starting with '=' are kept as formulas."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    for sh in sheets or [{"name": "Sheet1", "columns": [], "rows": []}]:
        ws = wb.create_sheet(str(sh.get("name") or "Sheet")[:31])
        cols = sh.get("columns") or []
        if cols:
            ws.append(cols)
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="D9480F")
                c.alignment = Alignment(vertical="center")
            ws.freeze_panes = "A2"
        for row in sh.get("rows") or []:
            ws.append([_num(v) for v in row])
        for i in range(1, ws.max_column + 1):
            width = max((len(str(c.value)) for c in ws[get_column_letter(i)] if c.value is not None), default=8)
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, width + 2))
    wb.save(str(out))
    return out


def _num(v):
    if isinstance(v, str):
        s = v.strip()
        if s.startswith("="):
            return s
        try:
            return int(s) if re.fullmatch(r"-?\d+", s) else float(s) if re.fullmatch(r"-?\d+\.\d+", s) else v
        except ValueError:
            return v
    return v


def write_csv(sheet: dict, out: Path) -> Path:
    with out.open("w", newline="", encoding="utf-8-sig") as f:  # BOM so Excel shows Hindi correctly
        w = csv.writer(f)
        if sheet.get("columns"):
            w.writerow(sheet["columns"])
        w.writerows(sheet.get("rows") or [])
    return out


def write_svg(svg: str, out: Path) -> Path:
    root = DefusedET.fromstring(svg.strip())  # raises on invalid XML; refuses XML bombs and external entities
    if not root.tag.endswith("svg"):
        raise ValueError("Root element must be <svg>")
    for el in root.iter():
        if el.tag.endswith("script") or any(k.lower().startswith("on") for k in el.attrib):
            raise ValueError("Scripts/event handlers are not allowed in SVG")
    out.write_text(svg.strip(), encoding="utf-8")
    return out


def write_gif(images: List[Path], out: Path, seconds_per_frame: float = 0.6, width: int = 640) -> Path:
    from PIL import Image
    frames = []
    for p in images:
        im = Image.open(p).convert("RGB")
        h = int(im.height * width / im.width)
        frames.append(im.resize((width, h)))
    size = frames[0].size
    frames = [f if f.size == size else f.resize(size) for f in frames]
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=int(seconds_per_frame * 1000), loop=0,
                   optimize=True)
    return out
