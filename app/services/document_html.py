"""A finished document as clean HTML, from the screen or from Markdown (ADR-225, ADR-226).

Everything sent to Best Practice starts here: the HTML comes from the screen, with the doctor's edits, so it
is reduced to plain document markup first: no scripts, links, images or attributes (but a list's first number).
"""
import re
from collections import Counter
from html import escape
from html.parser import HTMLParser

CSS = """
body { margin: 0; font-family: sans-serif; font-size: 10.5pt; line-height: 1.4; color: #111; }
h1 { font-size: 15pt; margin: 0 0 1pt; } h2 { font-size: 15pt; margin: 0 0 1pt; }
h3 { font-size: 11.5pt; margin: 7pt 0 2pt; } h4 { font-size: 10.5pt; margin: 5pt 0 2pt; }
p { margin: 3pt 0; } small { font-size: 8pt; } ul, ol { margin: 2pt 0; padding-left: 16pt; } li { margin: 1pt 0; } ul ul, ol ul { list-style-type: disc; }
pre { font-family: monospace; font-size: 9pt; white-space: pre-wrap; }
table { width: 100%; border-collapse: collapse; font-size: 9.5pt; margin: 4pt 0; }
th, td { border: 1px solid #bbb; padding: 3pt 5pt; text-align: left; vertical-align: top; }
th { background-color: #f2f2f2; }
hr { border: none; border-top: 1px solid #ccc; margin: 4pt 0; }
"""

_BLOCK = {'h1', 'h2', 'h3', 'h4', 'p', 'ul', 'ol', 'table', 'pre', 'hr'}
_INSIDE = {'li', 'thead', 'tbody', 'tr', 'th', 'td'}
_INLINE = {'strong', 'b', 'em', 'i', 'u', 'code', 'sub', 'sup', 'small'}
_DROP = {'script', 'style', 'template', 'iframe', 'object', 'svg', 'math', 'head', 'title', 'noscript', 'textarea', 'select', 'button'}
_RENAME = {'h5': 'h4', 'h6': 'h4', 'div': 'p', 'blockquote': 'p', 'section': 'p', 'article': 'p'}
_PARENT = {'li': {'ul', 'ol'}, 'tr': {'table', 'thead', 'tbody'}, 'td': {'tr'}, 'th': {'tr'}, 'thead': {'table'}, 'tbody': {'table'}}


class _Clean(HTMLParser):
    """Well-formed markup from the allowed tags only. The words are all kept, whatever was round them."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.open, self.skip = [], [], 0

    def _close_to(self, tag):
        while self.open:
            t = self.open.pop()
            self.out.append(f'</{t}>')
            if t == tag:
                break

    def handle_starttag(self, tag, attrs):
        tag = _RENAME.get(tag, tag)
        if tag in _DROP:
            self.skip += 1
        if self.skip or tag in _DROP:
            return
        if tag == 'br':
            self.out.append('<br/>')
        elif tag == 'hr':
            self._close_text()
            self.out.append('<hr/>')
        elif tag in _PARENT:
            while self.open and self.open[-1] not in _PARENT[tag] and any(t in _PARENT[tag] for t in self.open):
                self.out.append(f'</{self.open.pop()}>')
            if self.open and self.open[-1] in _PARENT[tag]:
                self._push(tag)
            elif self.out:
                self.out.append(' ')      # a stray cell or list item: its words only
        elif tag in _BLOCK:
            self._close_text()
            if tag != 'p' or not self._in_cell():
                start = dict(attrs).get('start') or '' if tag == 'ol' else ''
                self._push(tag, f' start="{int(start)}"' if re.fullmatch(r'[0-9]{1,4}', start) and int(start) != 1 else '')
            elif self.out and not self.out[-1].startswith('<'):
                self.out.append('<br/>')
        elif tag in _INLINE:
            self._push(tag)

    def _in_cell(self):
        return any(t in ('li', 'td', 'th') for t in self.open)

    def _close_text(self):
        """A block can't start inside a paragraph, a heading or inline markup."""
        while self.open and self.open[-1] in _INLINE | {'p', 'h1', 'h2', 'h3', 'h4', 'pre'}:
            self.out.append(f'</{self.open.pop()}>')

    def _push(self, tag, attr=''):
        self.open.append(tag)
        self.out.append(f'<{tag}{attr}>')

    def handle_startendtag(self, tag, attrs):
        if tag in ('br', 'hr'):
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = _RENAME.get(tag, tag)
        if tag in _DROP:
            self.skip = max(0, self.skip - 1)
        elif not self.skip and tag in self.open:
            self._close_to(tag)

    def handle_data(self, data):
        if self.skip or not data:
            return
        if not data.strip() and (not self.open or self.open[-1] in _BLOCK - {'p', 'h1', 'h2', 'h3', 'h4', 'pre'} | {'tr', 'thead', 'tbody'}):
            return
        if not self.open:
            self._push('p')
        elif self.open[-1] in ('ul', 'ol'):
            self._push('li')
        elif self.open[-1] in ('table', 'thead', 'tbody', 'tr'):
            self._close_to('table')
            self._push('p')
        # Control characters, and halves of characters, have no place in a document and would break the message it travels in.
        self.out.append(escape(re.sub(r'[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff\ufffe\uffff]', ' ', data), quote=False))


def clean_html(html: str) -> str:
    """Plain, well-formed document markup with the same words."""
    p = _Clean()
    p.feed(html or '')
    p.close()
    p.skip = 0
    while p.open:
        p.out.append(f'</{p.open.pop()}>')
    out = re.sub(r'<br/>\s+', '<br/>', ''.join(p.out))
    for _ in range(3):
        out = re.sub(r'<(p|strong|b|em|i|u|code|small|li|ul|ol|h[1-4])>\s*</\1>', '', out)
    return out.strip()


def text_to_html(text: str) -> str:
    """Plain text as paragraphs, line breaks kept."""
    paras = re.split(r'\n\s*\n', (text or '').replace('\r\n', '\n').replace('\r', '\n').strip('\n'))
    return ''.join('<p>' + escape(p, quote=False).replace('\n', '<br/>') + '</p>' for p in paras if p.strip())


_ITEM = re.compile(r'( *)(?:[-*+]|(\d+[.)])) +\S')
# HTML a model may mix in; any other "<word" is text.
_TAG = (r'</?(?:br|hr|b|i|u|p|strong|em|small|sub|sup|div|span|table|thead|tbody|tr|th|td|ul|ol|li|blockquote|h[1-6])(?:\s[^<>]*)?/?>')


def _join_table_rows(lines: list[str]) -> list[str]:
    """Models often put a blank line between the rows of a table, which ends it for a strict reader: a blank
    line between two table rows is dropped (ADR-261; the screen's old renderer did the same)."""
    out, fenced = [], False
    row = lambda t: t.strip().startswith('|')      # noqa: E731
    for i, line in enumerate(lines):
        if line.lstrip().startswith('```'):
            fenced = not fenced
        if not fenced and not line.strip() and out and row(out[-1]):
            nxt = next((x for x in lines[i + 1:] if x.strip()), '')
            if row(nxt):
                continue
        out.append(line)
    return out


def _tidy_markdown(text: str) -> str:
    """Markdown as models write it, made fit for a strict reader that would otherwise drop or join parts."""
    out, fenced, columns = [], False, 0
    for line in _join_table_rows(text.expandtabs(4).split('\n')):
        prev = out[-1] if out else ''
        if line.lstrip().startswith('```'):
            fenced = not fenced
            out.append(line)
            continue
        if fenced:
            out.append(line)
            continue
        # Outside `code`: blanks to fill in aren't emphasis, and "<home>" isn't a tag.
        line = ''.join(x if x.startswith('`') else re.sub(rf'(?!{_TAG})<(?=[A-Za-z/!?])', '&lt;', re.sub(r'__{2,}', lambda m: '\\_' * len(m.group()), x), flags=re.I)
                       for x in re.split(r'(`[^`]*`)', line))
        item, before = _ITEM.match(line), _ITEM.match(prev)
        if item:
            if len(item.group(1)) in (2, 3):      # nested by 2 or 3 spaces: Markdown wants 4
                line = '    ' + line.lstrip()
            if prev.strip() and ((not before and not prev.startswith(' '))
                                 or (before and not item.group(1) and not before.group(1) and bool(item.group(2)) != bool(before.group(2)))):
                out.append('')
        if line.strip().startswith('|'):
            cells = re.split(r'(?<!\\)\|', line.strip().strip('|'))
            if not prev.strip().startswith('|'):
                columns = len(cells)
                if prev.strip():
                    out.append('')
            elif len(cells) > columns:            # a stray | in the last cell: its words stay in that cell
                line = '|' + '|'.join(cells[:columns - 1] + ['\\|'.join(cells[columns - 1:])]) + '|'
        out.append(line)
    return '\n'.join(out)


def markdown_to_html(text: str) -> str:
    """An AI answer as it is written, in Markdown, as clean HTML. If reading it as Markdown would lose a
    word, it goes as plain paragraphs instead."""
    from app.services.email_body_renderer import _extract_full_html_doc, _md_to_html, _normalize_math
    page = _extract_full_html_doc(text or '')
    if page:      # the reply is, or holds, a whole web page: the page, with any words round it
        before, _, after = text.partition(page)
        around = [markdown_to_html(re.sub(r'```(?:html)?\s*$|^\s*```', '', t, flags=re.I)) for t in (before, after)]
        return around[0] + clean_html(page) + around[1]
    text = _normalize_math((text or '').replace('\r\n', '\n').replace('\r', '\n'))
    out = clean_html(_md_to_html(_tidy_markdown(text)))
    plain = re.sub(_TAG, ' ', re.sub(r'(?m)^\s*```.*$', ' ', text), flags=re.I)
    found = lambda t: Counter(re.findall(r'[^\W\d_]{2,}|\d+(?:[.,/]\d+)*', re.sub(r'(?m)^ *\d+[.)] ', ' ', t)))      # noqa: E731
    import html as h
    return text_to_html(text) if found(h.unescape(plain)) - found(words(out)) else out


def words(html: str) -> str:
    """The document's text, to see that nothing was lost."""
    import html as h
    return ' '.join(h.unescape(re.sub(r'<[^>]+>', ' ', html or '')).split())
