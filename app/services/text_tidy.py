"""Tidy Up (ADR-199): a plain-text clean-up with fixed rules and no AI, for the AI panel's output
and the Comms drafts. It changes spacing and line breaks only, never words.

  characters   Windows line ends, non-breaking spaces and invisible characters (zero-width
               spaces and joiners, byte-order marks) become plain text
  spaces       trailing spaces go; runs of spaces become one; no space before , . ; : ! ?
  paragraphs   a line broken in the middle of a sentence (the next line goes on in lower case) is
               joined, and so are the long lines of a wrapped paragraph, so it flows as one; a blank
               line that splits a sentence goes; one blank line between paragraphs
  kept         headings, list items (-, *, •, 1.), 'Label: value' lines, salutations and sign-offs,
               short lines such as a signature block, table rows and '---' rules stay on their own
"""
from __future__ import annotations

import re

_INVISIBLE = re.compile('[​‌‍⁠﻿­]')
_BULLET = re.compile(r'^\s*([-*•–·▪◦]|\d{1,3}[.)]|[a-zA-Z][.)])\s+')
_LABEL = re.compile(r"^[A-Z][A-Za-z0-9 /()'&-]{0,40}:(\s|$)")
_HEADING = re.compile(r'^(#{1,6}\s|\*\*[^*].*\*\*:?$|__.+__$)')
_RULE = re.compile(r'^\s*([-=_*]\s*){3,}$')
_SALUTATION = re.compile(r'^(dear|hi|hello|re:|yours|kind regards|regards|best regards|warm regards|'
                         r'thank you|thanks|sincerely|cheers)\b', re.I)
_END = re.compile(r'[.!?:;)"\'”’]$')
SHORT = 40         # a full sentence shorter than this is kept on its own line


def _clean_line(line: str) -> str:
    line = line.replace('\t', ' ').replace('\u00a0', ' ').replace('\u202f', ' ')
    line = _INVISIBLE.sub('', line)
    line = re.sub(r' {2,}', ' ', line.strip())
    return re.sub(r' +([,.;:!?])(?=\s|$)', r'\1', line)


def _structural(line: str) -> bool:
    if not line:
        return True
    return bool(_BULLET.match(line) or _LABEL.match(line) or _HEADING.match(line) or _RULE.match(line)
                or '|' in line or (_SALUTATION.match(line) and len(line) < SHORT)
                or (line.isupper() and len(line) > 3))


def _runs_on(a: str, b: str) -> bool:
    """Whether line b carries on line a's sentence or paragraph:
    - a stops mid-sentence (no closing punctuation) and b goes on in lower case; or
    - a is a long line ending a sentence (. ! ?) and b starts the next one: a paragraph that was
      wrapped. Lines without closing punctuation that start with a capital (unbulleted steps,
      a signature, an address) stay apart."""
    if _structural(a) or _structural(b):
        return False
    if not _END.search(a):
        return b[:1].islower()
    return len(a) >= SHORT and a[-1] in '.!?' and b[:1].isalnum()


def _split_sentence(prev: str, nxt: str) -> bool:
    """Whether a blank line between prev and nxt falls inside a sentence."""
    return (not _structural(prev) and not _structural(nxt) and not _END.search(prev)
            and nxt[:1].islower())


def tidy(text: str | None) -> str:
    if not text:
        return ''
    lines = [_clean_line(l) for l in text.replace('\r\n', '\n').replace('\r', '\n').split('\n')]
    # paragraphs: runs of non-blank lines
    paras: list[list[str]] = []
    cur: list[str] = []
    for line in lines:
        if line:
            cur.append(line)
        elif cur:
            paras.append(cur)
            cur = []
    if cur:
        paras.append(cur)
    # a blank line inside a sentence joins the two paragraphs
    merged: list[list[str]] = []
    for p in paras:
        if merged and _split_sentence(merged[-1][-1], p[0]):
            merged[-1].extend(p)
        else:
            merged.append(p)
    out = []
    for p in merged:
        flowed = [p[0]]
        for line in p[1:]:
            if _runs_on(flowed[-1], line):
                flowed[-1] = flowed[-1] + ' ' + line
            else:
                flowed.append(line)
        out.append('\n'.join(flowed))
    return '\n\n'.join(out)
