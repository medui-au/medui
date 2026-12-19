"""A finished document as RTF or as plain text, for Best Practice (ADR-226). Our own code: no RTF package.

Both start from document_html's clean HTML, the same as the PDF. The PIT files keep their own, simpler
converter (pit_utils.text2rtf), which has no tables.
"""
import re
import xml.etree.ElementTree as ET

from app.utils.pit_utils import _rtf_escape_non_ascii, to_cp1252

WIDTH = 9600            # twips (1/1440 inch) across the page for a table
INDENT = 360
TEXT_WIDTH = 80         # a plain-text table wider than this becomes one line a row

_STYLE = {'strong': 'b', 'b': 'b', 'em': 'i', 'i': 'i', 'u': 'ul', 'code': 'f1', 'sub': 'sub', 'sup': 'super', 'small': 'fs16'}
_SIZE = {'h1': 30, 'h2': 30, 'h3': 24, 'h4': 21}          # half-points
_BLOCKS = {'h1', 'h2', 'h3', 'h4', 'p', 'ul', 'ol', 'table', 'pre', 'hr'}


def _tree(html: str) -> ET.Element:
    return ET.fromstring(f'<x>{html}</x>')


def _esc(text: str) -> str:
    text = text.replace('\\', '\\\\').replace('{', '\\{').replace('}', '\\}')
    return _rtf_escape_non_ascii(text).replace('\t', '\\tab ').replace("\\'a0", '\\~')


# ── RTF ───────────────────────────────────────────────────────────────────────

def _inline(el: ET.Element, keep: bool = False) -> str:
    return _run(el, keep).strip(' ')


def _run(el: ET.Element, keep: bool) -> str:
    """The text and inline markup inside an element, leaving out any block inside it."""
    def text(t):
        if not t:
            return ''
        return _esc(t).replace('\n', '\\line ') if keep else _esc(re.sub(r'[ \t\n]+', ' ', t))
    out = [text(el.text)]
    for c in el:
        if c.tag == 'br':
            out.append('\\line ')
        elif c.tag not in _BLOCKS:
            inner = _run(c, keep)
            out.append(f'{{\\{_STYLE[c.tag]} {inner}}}' if c.tag in _STYLE else inner)
        out.append(text(c.tail))
    return ''.join(out)


def _list(el: ET.Element, level: int = 0) -> list[str]:
    out, n = [], int(el.get('start') or 1)
    left = INDENT * (level + 1)
    for li in el:
        mark = f'{n}.' if el.tag == 'ol' else '\\bullet'
        n += 1
        out.append(f'\\pard\\sa40\\fi-{INDENT}\\li{left}\\tx{left} {mark}\\tab {_inline(li)}\\par\n')
        for c in li:
            if c.tag in ('ul', 'ol'):
                out += _list(c, level + 1)
            elif c.tag in _BLOCKS:
                out += _block(c)
    return out


def _cell(el: ET.Element) -> str:
    """A cell is one run of text: a list or paragraph inside it goes on lines of its own."""
    lines = [_inline(el)]
    for b in el:
        if b.tag in ('ul', 'ol'):
            lines += [('\\bullet ' if b.tag == 'ul' else f'{i}. ') + _cell(li) for i, li in enumerate(b, int(b.get('start') or 1))]
        elif b.tag in _BLOCKS:
            lines.append(_cell(b))
    return '\\line '.join(x for x in lines if x)


def table_rows(table: ET.Element) -> list[tuple[bool, list[ET.Element]]]:
    """(is a heading, cells) for each row, every row as wide as the widest."""
    rows = [(head, [c for c in tr if c.tag in ('th', 'td')]) for head, tr in
            [(part.tag == 'thead', tr) for part in table for tr in (part if part.tag in ('thead', 'tbody') else [part]) if tr.tag == 'tr']]
    rows = [(head or all(c.tag == 'th' for c in cells), cells) for head, cells in rows if cells]
    wide = max((len(c) for _, c in rows), default=0)
    return [(head, cells + [ET.Element('td') for _ in range(wide - len(cells))]) for head, cells in rows]


def column_shares(rows: list[list[ET.Element]]) -> list[float]:
    """How much of the width each column gets: as its longest text needs, within limits, and never
    narrower than its longest word. They add up to 1."""
    text = [[' '.join(''.join(c.itertext()).split()) for c in cells] for cells in rows]
    cols = list(zip(*text))
    want = [min(max(len(t) for t in col), 45) + 3 for col in cols]
    floor = [min(max((len(w) for t in col for w in t.split()), default=1), 18) + 3 for col in cols]
    share = [max(w / sum(want), f / 96) for w, f in zip(want, floor)]
    return [s / sum(share) for s in share]


def _table(el: ET.Element) -> list[str]:
    rows = table_rows(el)
    if not rows:
        return []
    edges, x = [], 0.0
    for share in column_shares([cells for _, cells in rows]):
        x += share * WIDTH
        edges.append(round(x))
    border = ''.join(f'\\clbrdr{side}\\brdrs\\brdrw10\\brdrcf1' for side in 'tlbr')
    out = []
    for head, cells in rows:
        shade = '\\clcbpat2' if head else ''
        out.append('\\trowd\\trgaph80\\trleft0\\trkeep' + ('\\trhdr' if head else '') + ''.join(f'{border}{shade}\\cellx{e}' for e in edges)
                   + '\\pard\\intbl ' + ''.join((f'{{\\b {_cell(c)}}}' if head or c.tag == 'th' else _cell(c)) + '\\cell ' for c in cells) + '\\row\n')
    return out + ['\\pard\\sa60\\par\n']


def _block(el: ET.Element) -> list[str]:
    if el.tag in _SIZE:
        return [f'\\pard\\keepn\\sb140\\sa40{{\\b\\fs{_SIZE[el.tag]} {_inline(el)}}}\\par\n']
    if el.tag in ('ul', 'ol'):
        return _list(el)
    if el.tag == 'table':
        return _table(el)
    if el.tag == 'hr':
        return ['\\pard\\brdrb\\brdrs\\brdrw10\\brdrcf1\\sa80\\fs8\\par\\fs21\n']
    if el.tag == 'pre':
        return [f'\\pard\\sa80{{\\f1\\fs18 {_inline(el, keep=True)}}}\\par\n']
    text = _inline(el)
    return [f'\\pard\\sa80 {text}\\par\n'] if text else []


def make_rtf(html: str) -> str:
    """Clean HTML as RTF: plain ASCII, whatever characters the document has."""
    body = ''.join(x for el in _tree(html) for x in _block(el))
    return ('{\\rtf1\\ansi\\ansicpg1252\\deff0{\\fonttbl{\\f0\\fswiss\\fcharset0 Arial;}{\\f1\\fmodern\\fcharset0 Courier New;}}'
            '{\\colortbl;\\red187\\green187\\blue187;\\red242\\green242\\blue242;}\\viewkind4\\uc1\\f0\\fs21\n' + body + '}')


# ── Plain text ────────────────────────────────────────────────────────────────

def _line(el: ET.Element) -> str:
    out = [el.text or '']
    for c in el:
        out += ['\n' if c.tag == 'br' else '' if c.tag in _BLOCKS else _line(c), c.tail or '']
    return '\n'.join(' '.join(x.split()) for x in ''.join(out).split('\n')).strip()


def _flat(el: ET.Element) -> str:
    return to_cp1252(' '.join(' '.join(el.itertext()).split()))


def _text_table(el: ET.Element) -> str:
    rows = [(head, [_flat(c) for c in cells]) for head, cells in table_rows(el)]
    if not rows:
        return ''
    widths = [max(len(t) for t in col) for col in zip(*(cells for _, cells in rows))]
    if sum(widths) + 3 * (len(widths) - 1) <= TEXT_WIDTH:
        out = []
        for i, (head, cells) in enumerate(rows):
            out.append('   '.join(c.ljust(w) for c, w in zip(cells, widths)).rstrip())
            if head and not (i + 1 < len(rows) and rows[i + 1][0]):
                out.append('   '.join('-' * w for w in widths))
        return '\n'.join(out)
    heads = rows[0][1] if rows[0][0] else [''] * len(widths)      # too wide to line up: each value with its heading
    out = []
    for _, cells in rows[1 if rows[0][0] else 0:]:
        rest = '; '.join(f'{h}: {c}' if h and len(cells) > 2 else c for h, c in zip(heads[1:], cells[1:]) if c)
        out.append('- ' + (' - ' if len(cells) > 2 else ': ').join(x for x in (cells[0], rest) if x))
    return '\n'.join(out)


def _text_list(el: ET.Element, level: int = 0) -> str:
    out = []
    for i, li in enumerate(el, int(el.get('start') or 1)):
        mark = f'{i}. ' if el.tag == 'ol' else '- '
        pad = '  ' * level
        out.append(pad + mark + _line(li).replace('\n', '\n' + pad + ' ' * len(mark)))
        out += [_text_list(c, level + 1) if c.tag in ('ul', 'ol') else _text_block(c) for c in li if c.tag in _BLOCKS]
    return '\n'.join(x for x in out if x.strip())


def _text_block(el: ET.Element) -> str:
    if el.tag in ('ul', 'ol'):
        return _text_list(el)
    if el.tag == 'table':
        return _text_table(el)
    if el.tag == 'hr':
        return '-' * 40
    if el.tag == 'pre':
        return ''.join(el.itertext()).strip('\n')
    return _line(el)


def make_text(html: str) -> str:
    """Clean HTML as plain text that reads well in a fixed-width viewer."""
    out = ''
    for el in _tree(html):
        t = _text_block(el)
        if t.strip():
            out += t + ('\n' if el.tag in ('h1', 'h2', 'h3', 'h4') else '\n\n')
    return out.strip() + '\n'
