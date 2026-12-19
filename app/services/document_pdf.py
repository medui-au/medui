"""A finished document as a PDF that looks like MedUI's own printout (ADR-225, ADR-228).

Made in process by ReportLab (BSD), with MedUI's own copies of the fonts (app/assets/fonts) put into each
PDF, so it reads the same anywhere. Nothing is fetched: the document's words reach ReportLab escaped.
"""
import io
import re
import threading
import xml.etree.ElementTree as ET
from html import escape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import HRFlowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.services.document_rtf import column_shares, table_rows

MARGIN, FOOTER, INDENT = 34, 22, 16      # points
FONTS = Path(__file__).resolve().parents[1] / 'assets' / 'fonts'
LINE, SHADE, INK = colors.HexColor('#bbbbbb'), colors.HexColor('#f2f2f2'), colors.HexColor('#111111')
_BLOCKS = {'h1', 'h2', 'h3', 'h4', 'p', 'ul', 'ol', 'table', 'pre', 'hr'}
_MARKUP = {'strong': 'b', 'b': 'b', 'em': 'i', 'i': 'i', 'u': 'u', 'sub': 'sub', 'sup': 'super'}
_lock, _ready = threading.Lock(), []


def _style(name, size, before=0.0, after=0.0, **kw):
    return ParagraphStyle(name, fontName='MedUI', fontSize=size, leading=size * 1.4, spaceBefore=before, spaceAfter=after,
                          textColor=INK, **kw)


STYLES = {
    'p': _style('p', 10.5, 1.5, 3), 'h1': _style('h1', 15, 1, 2, keepWithNext=1), 'h2': _style('h2', 15, 1, 2, keepWithNext=1),
    'h3': _style('h3', 11.5, 7, 2, keepWithNext=1), 'h4': _style('h4', 10.5, 5, 2, keepWithNext=1),
    'lead': _style('lead', 10.5, 1.5, 3, keepWithNext=1), 'pre': _style('pre', 9, 2, 4), 'cell': _style('cell', 9.5), 'small': _style('small', 8, 1, 2),
}


def _fonts():
    """Registered once, the first time a PDF is made. Families last: registering a font resets its family."""
    if not _ready:
        for name, file in (('MedUI', 'LiberationSans-Regular'), ('MedUI-Bold', 'LiberationSans-Bold'), ('MedUI-Italic', 'LiberationSans-Italic'),
                           ('MedUI-BoldItalic', 'LiberationSans-BoldItalic'), ('MedUI-Mono', 'LiberationMono-Regular'), ('MedUI-More', 'DejaVuSans')):
            pdfmetrics.registerFont(TTFont(name, str(FONTS / f'{file}.ttf')))
        pdfmetrics.registerFontFamily('MedUI', normal='MedUI', bold='MedUI-Bold', italic='MedUI-Italic', boldItalic='MedUI-BoldItalic')
        for name in ('MedUI-Mono', 'MedUI-More'):      # one style each: bold and italic text still prints
            pdfmetrics.registerFontFamily(name, normal=name, bold=name, italic=name, boldItalic=name)
        _ready.append(True)


def _has(font: str, ch: str) -> bool:
    return ord(ch) in pdfmetrics.getFont(font).face.charToGlyph


def _text(text: str, font: str = 'MedUI') -> str:
    """Escaped text, with a character the font lacks in one that has it, so none prints as an empty box."""
    from app.utils.pit_utils import _stand_in
    out, run = [], ''
    for ch in text:
        if ch in ' \n\xa0' or _has(font, ch):
            if run:
                out.append(f'<font name="MedUI-More">{escape(run)}</font>')
                run = ''
            out.append(escape(ch, quote=False))
        elif _has('MedUI-More', ch):
            run += ch
        elif ch not in '︎️​‌‍⁠﻿':      # these have nothing to print
            run += _stand_in(ch)
    return ''.join(out) + (f'<font name="MedUI-More">{escape(run)}</font>' if run else '')


def _inline(el: ET.Element, font: str = 'MedUI') -> str:
    """An element's text and inline markup in ReportLab's own, leaving out any block inside it."""
    squeeze = lambda t: _text(re.sub(r'[ \t\n]+', ' ', t or ''), font)      # noqa: E731
    out = [squeeze(el.text)]
    for c in el:
        if c.tag == 'br':
            out.append('<br/>')
        elif c.tag == 'code':
            out.append(f'<font name="MedUI-Mono">{_inline(c, "MedUI-Mono")}</font>')
        elif c.tag == 'small':
            out.append(f'<font size="{STYLES["small"].fontSize}">{_inline(c, font)}</font>')
        elif c.tag not in _BLOCKS:
            m = _MARKUP.get(c.tag)
            out.append(f'<{m}>{_inline(c, font)}</{m}>' if m else _inline(c, font))
        out.append(squeeze(c.tail))
    return ''.join(out)


def _list(el: ET.Element, level: int, base: ParagraphStyle) -> list:
    out = []
    for n, li in enumerate(el, int(el.get('start') or 1)):
        mark = f'{n}.' if el.tag == 'ol' else '•'
        left = INDENT * (level + 1)
        style = ParagraphStyle(f'li{level}', base, leftIndent=left, bulletIndent=left - 10 if el.tag == 'ul' else left - 12, spaceBefore=1, spaceAfter=1,
                               bulletFontName='MedUI', bulletFontSize=base.fontSize, keepWithNext=0)
        if n > 99:
            style.leftIndent += 8
        out.append(Paragraph(_inline(li).strip() or '&nbsp;', style, bulletText=mark))
        for c in li:
            if c.tag in ('ul', 'ol'):
                out += _list(c, level + 1, base)
            elif c.tag in _BLOCKS:
                out += _block(c, base)
    return out


def _cell(el: ET.Element, head: bool) -> list | str:
    words = _inline(el).strip()
    out = [Paragraph(f'<b>{words}</b>' if head or el.tag == 'th' else words, STYLES['cell'])] if words else []
    for c in el:
        if c.tag in _BLOCKS:
            out += _block(c, STYLES['cell'])
    return out or ''


def _table(el: ET.Element) -> list:
    rows = table_rows(el)
    if not rows:
        return []
    width = A4[0] - 2 * MARGIN
    heads = 0
    while heads < len(rows) and rows[heads][0]:
        heads += 1
    style = [('GRID', (0, 0), (-1, -1), 0.75, LINE), ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 5),
             ('RIGHTPADDING', (0, 0), (-1, -1), 5), ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]
    if heads:
        style.append(('BACKGROUND', (0, 0), (-1, heads - 1), SHADE))
    table = Table([[_cell(c, head) for c in cells] for head, cells in rows], colWidths=[s * width for s in column_shares([c for _, c in rows])],
                  repeatRows=heads if heads < len(rows) else 0, splitInRow=1, style=TableStyle(style), spaceBefore=4, spaceAfter=5)
    return [table]


def _block(el: ET.Element, base: ParagraphStyle | None = None) -> list:
    if el.tag in ('ul', 'ol'):
        return _list(el, 0, base or STYLES['p'])
    if el.tag == 'table':
        return _table(el)
    if el.tag == 'hr':
        return [HRFlowable(width='100%', thickness=0.75, color=LINE, spaceBefore=4, spaceAfter=4)]
    if el.tag == 'pre':
        lines = ''.join(el.itertext()).strip('\n').split('\n')
        kept = [_text(re.sub(r'^ +| {2,}', lambda m: '\xa0' * len(m.group()), x), 'MedUI-Mono') for x in lines]
        return [Paragraph(f'<font name="MedUI-Mono">{"<br/>".join(kept)}</font>', STYLES['pre'])]
    text = _inline(el).strip()
    if not text:
        return []
    if el.tag in STYLES and el.tag != 'p':
        return [Paragraph(f'<b>{text}</b>', STYLES[el.tag])]
    if base is not None:
        return [Paragraph(text, base)]
    if len(el) == 1 and el[0].tag == 'small' and not ((el.text or '') + (el[0].tail or '')).strip():
        return [Paragraph(text, STYLES['small'])]      # small print closes up its lines too
    plain = ' '.join(''.join(el.itertext()).split())
    return [Paragraph(text, STYLES['lead' if plain.endswith(':') and len(plain) <= 80 else 'p'])]      # "What we will do:"


def _story(html: str) -> list:
    out = []
    for el in ET.fromstring(f'<x>{html}</x>'):
        made = _block(el)
        if el.tag == 'table' and made:      # whole on one page where it fits, with the headings that introduce it
            lead = []
            while out and getattr(getattr(out[-1], 'style', None), 'keepWithNext', 0):
                lead.insert(0, out.pop())
            made = [KeepTogether(lead + made)]
        out += made
    return out


def make_pdf(body: str, *, header: str = '', footer: str = '', title: str = '') -> bytes:
    """body, header: clean HTML. footer: plain text, printed with the page number on every page."""
    with _lock:      # ReportLab's fonts are shared by the threads: two PDFs at once could mix or fail
        return _make(body, header, footer, title)


def _make(body: str, header: str, footer: str, title: str) -> bytes:
    _fonts()

    class Numbered(Canvas):
        """Holds the pages until the last, so each can say how many there are."""
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self._held = []

        def showPage(self):
            self._held.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for i, page in enumerate(self._held, 1):
                self.__dict__.update(page)
                line = Paragraph(_text(' · '.join(x for x in (footer, f'Page {i} of {len(self._held)}') if x)),
                                 ParagraphStyle('foot', fontName='MedUI', fontSize=8, leading=10, textColor=colors.HexColor('#555555')))
                line.wrapOn(self, A4[0] - 2 * MARGIN, FOOTER)
                line.drawOn(self, MARGIN, MARGIN - 4)
                super().showPage()
            super().save()

    buf, edge = io.BytesIO(), MARGIN - 6      # ReportLab's frame adds 6 points of its own
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=edge, rightMargin=edge, topMargin=edge, bottomMargin=edge + FOOTER,
                            title=title, author='', creator='MedUI', producer='MedUI', lang='en-AU')
    doc.build(_story(header) + _story(body) or [Spacer(1, 1)], canvasmaker=Numbered)
    return buf.getvalue()
