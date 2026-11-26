# -*- coding: utf-8 -*-
"""Build the short Simplified-Chinese spec guide as a Word file, screenshots embedded.

    python docs/build_guide_docx.py            # docs/规格建立说明-v01.md -> .docx
    python docs/build_guide_docx.py v02

Images are referenced in the Markdown as ![caption](images/spec-guide/xx.png),
relative to docs/. A missing image becomes a grey "截图待补" line, so the
document can be built and reviewed before every screenshot exists.

Handles only what the guide uses: # ## ###, paragraphs with **bold** and
`code`, "- " bullets, "1. " steps, pipe tables, images, and "---".
"""
import os
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

# The console may be cp950; the file names here are Simplified Chinese.
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

VERSION = sys.argv[1] if len(sys.argv) > 1 else 'v01'
HERE = os.path.dirname(os.path.abspath(__file__))
MD = os.path.join(HERE, '规格建立说明-%s.md' % VERSION)
OUT = os.path.join(HERE, '规格建立说明-%s.docx' % VERSION)

FONT = 'Microsoft YaHei'
GRAY = RGBColor(0x88, 0x88, 0x88)
DARK = RGBColor(0x33, 0x33, 0x33)
ACCENT = RGBColor(0xC0, 0x5A, 0x3C)
# A4, the paper the readers use, with 0.9" side margins.
PAGE_W, PAGE_H, SIDE = 8.27, 11.69, 0.9
TEXT_WIDTH_IN = PAGE_W - 2 * SIDE
IMAGE_WIDTH = Inches(TEXT_WIDTH_IN)


def cjk(run, size=None, color=None, bold=None, mono=False):
    name = 'Consolas' if mono else FONT
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.rFonts if rpr.rFonts is not None else rpr.get_or_add_rFonts()
    fonts.set(qn('w:eastAsia'), FONT)
    if size:
        run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color
    if bold is not None:
        run.bold = bold
    return run


def add_inline(p, text, size=10.5, color=DARK):
    """**bold** and `code` inside a line."""
    for seg in re.split(r'(\*\*.+?\*\*|`[^`]+`)', text):
        if not seg:
            continue
        if seg.startswith('**') and seg.endswith('**'):
            cjk(p.add_run(seg[2:-2]), size, color, bold=True)
        elif seg.startswith('`') and seg.endswith('`'):
            cjk(p.add_run(seg[1:-1]), size, ACCENT, mono=True)
        else:
            cjk(p.add_run(seg), size, color)


def spacing(p, before=0, after=4, line=1.25):
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line


def shade(cell, hex_fill):
    tc_pr = cell._element.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), hex_fill)
    tc_pr.append(shd)


def rule_line(doc):
    p = doc.add_paragraph()
    spacing(p, 2, 2)
    p_pr = p._element.get_or_add_pPr()
    bdr = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom')
    for k, v in (('w:val', 'single'), ('w:sz', '4'), ('w:space', '1'), ('w:color', 'D1CCC4')):
        bottom.set(qn(k), v)
    bdr.append(bottom)
    p_pr.append(bdr)


def _display_len(text):
    """Width a cell's text needs: a CJK character is about two Latin ones."""
    plain = re.sub(r'\*\*|`', '', text)
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in plain)


def _column_widths(rows, total):
    """Share the width by how much each column holds, so a column of step
    numbers does not take a third of the page while the text beside it wraps."""
    need = [max(_display_len(r[c]) for r in rows if c < len(r)) for c in range(len(rows[0]))]
    need = [max(n, 6) for n in need]          # room for a short header
    capped = [min(n, 60) for n in need]       # one long cell should not take it all
    whole = float(sum(capped))
    return [Inches(total * n / whole) for n in capped]


def add_table(doc, rows):
    header, body = rows[0], rows[1:]
    t = doc.add_table(rows=1 + len(body), cols=len(header))
    t.style = 'Table Grid'
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    widths = _column_widths(rows, TEXT_WIDTH_IN)
    # Both places Word keeps a column width: the table grid, which LibreOffice
    # and some Word builds lay out by, and each cell, which the rest read.
    for ci, col in enumerate(t.columns):
        col.width = widths[ci]
    for row in t.rows:
        for ci, cell in enumerate(row.cells):
            cell.width = widths[ci]
    for ci, text in enumerate(header):
        cell = t.rows[0].cells[ci]
        shade(cell, 'E8E4DC')
        cell.paragraphs[0].text = ''
        add_inline(cell.paragraphs[0], text, 10, DARK)
        for r in cell.paragraphs[0].runs:
            r.bold = True
    for ri, row in enumerate(body, start=1):
        for ci, text in enumerate(row):
            cell = t.rows[ri].cells[ci]
            cell.paragraphs[0].text = ''
            add_inline(cell.paragraphs[0], text, 10, DARK)
    doc.add_paragraph()


# A tall image held to the page width would fill a page on its own (the
# sidebar crop is twice as tall as it is wide), so height is capped too.
MAX_IMAGE_HEIGHT_IN = 4.6


def _fit_width(path):
    from PIL import Image
    with Image.open(path) as im:
        w, h = im.size
    return Inches(min(TEXT_WIDTH_IN, MAX_IMAGE_HEIGHT_IN * w / h))


def add_image(doc, caption, rel):
    path = os.path.join(HERE, rel)
    if os.path.exists(path):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        spacing(p, 4, 2)
        p.add_run().add_picture(path, width=_fit_width(path))
    else:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        spacing(p, 4, 2)
        cjk(p.add_run('【截图待补】'), 10, GRAY)
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    spacing(cap, 0, 10)
    cjk(cap.add_run(caption), 9, GRAY)
    return os.path.exists(path)


def split_row(line):
    return [c.strip() for c in line.strip().strip('|').split('|')]


def build():
    doc = Document()
    for s in doc.sections:
        s.page_width, s.page_height = Inches(PAGE_W), Inches(PAGE_H)
        s.left_margin = s.right_margin = Inches(SIDE)
        s.top_margin = s.bottom_margin = Inches(0.8)
    normal = doc.styles['Normal']
    normal.font.name = FONT
    normal.element.rPr.rFonts.set(qn('w:eastAsia'), FONT)
    normal.font.size = Pt(10.5)

    lines = open(MD, encoding='utf-8').read().splitlines()
    missing, i = [], 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()

        if not s:
            i += 1
            continue
        if s == '---':
            rule_line(doc)
            i += 1
            continue
        if s.startswith('|'):
            rows = []
            while i < len(lines) and lines[i].strip().startswith('|'):
                cells = split_row(lines[i])
                if not all(re.fullmatch(r':?-{2,}:?', c) for c in cells):
                    rows.append(cells)
                i += 1
            add_table(doc, rows)
            continue

        m = re.fullmatch(r'!\[(.+?)\]\((.+?)\)', s)
        if m:
            if not add_image(doc, m.group(1), m.group(2)):
                missing.append(m.group(2))
            i += 1
            continue

        if s.startswith('# '):
            p = doc.add_paragraph()
            spacing(p, 0, 6)
            cjk(p.add_run(s[2:]), 20, DARK, bold=True)
        elif s.startswith('## '):
            p = doc.add_paragraph()
            spacing(p, 14, 6)
            cjk(p.add_run(s[3:]), 14, ACCENT, bold=True)
        elif s.startswith('### '):
            p = doc.add_paragraph()
            spacing(p, 8, 4)
            cjk(p.add_run(s[4:]), 11.5, DARK, bold=True)
        elif s.startswith('- '):
            p = doc.add_paragraph(style='List Bullet')
            spacing(p, 0, 2)
            add_inline(p, s[2:])
        elif re.match(r'^\d+\. ', s):
            num, text = s.split('. ', 1)
            p = doc.add_paragraph()
            spacing(p, 0, 2)
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.first_line_indent = Inches(-0.2)
            cjk(p.add_run('%s. ' % num), 10.5, ACCENT, bold=True)
            add_inline(p, text)
        else:
            p = doc.add_paragraph()
            spacing(p, 0, 4)
            add_inline(p, s)
        i += 1

    doc.save(OUT)
    print('wrote', OUT)
    if missing:
        print('截图待补 %d 张：' % len(missing))
        for m_ in missing:
            print('  ', m_)


if __name__ == '__main__':
    build()
