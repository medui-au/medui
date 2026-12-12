"""Full Patient File Search (ADR-212): how a query matches a piece of text. Pure functions.

The query is a list of search terms (clinical lead, 2026-12-09):

  - Spaces and commas both just separate terms: "metformin renal" and "metformin, renal" are the
    same search.
  - "Quotes" make one term of an exact phrase: "hearing impaired" finds those words together, in
    that order, as whole words, and never brings in synonyms.
  - All / Any (the switch beside the box) says whether an item needs every term or at least one.
    Any is the default. Any starts with synonyms on, All with them off; the user can change either.
  - With synonyms on, unquoted words that together name a synonym-listed condition stay one term
    ("heart failure" stays one term and also finds "CCF"), and a single listed word brings in its
    synonyms ("af" also finds "atrial fibrillation"). A comma ends such a run of words.

Close spellings (phase 2, clinical lead, 2026-12-09): an unquoted single word of 5+ letters also finds words
in this patient's file that are one edit away (two for words of 9+ letters; swapping two letters
counts as one edit) and start with the same letter: "metfromin" finds "metformin", "diabetes"
finds a mistyped "diabeties". Only words that actually occur in the file are tried, so the page
can list them. Needs `rapidfuzz` (MIT); without it the search runs without close spellings.
The user can switch them off (ADR-220). They are for misspellings, so two correctly spelt words are
not close spellings of each other ("heart" doesn't find "heat"), except British and American
spellings and a plural or past form ("stents" finds "stent"); opposites such as hypertension and
hypotension never are.

How an item matched, best first:

  exact      every term by its own words, and the terms side by side as typed (or one term)
  all_words  every term by its own words, anywhere in the item
  synonym    every term, at least one only through a synonym
  close      every term, at least one only through a close spelling
  some       Any only: some of the terms (more terms rank higher)

Word rule (clinical lead, 2026-12-09): an unquoted word of 4+ letters also matches the start of a longer
word ("diabet" finds "diabetes", "diabetic"); a word of 1-3 letters matches whole words only, so
"af" doesn't hit "after". Quoted phrases are whole words. Inside a phrase the words may be
separated by any spaces or punctuation.
"""
from __future__ import annotations

import re
from functools import lru_cache
from dataclasses import dataclass, field

from app.services.clinical_synonyms import all_terms, expand_query

PREFIX_MIN = 4                     # unquoted words this long or longer match word starts
SNIPPET_SIDE = 90                  # characters either side of the first hit
MAX_TERMS = 20                     # terms past this are ignored; the page, the AI form and the
                                   # searched node say which (raised from 12, ADR-218)
MAX_CHARS = 400                    # longest search typed (room for 20 terms; was 200, ADR-218)
CONCEPT_MAX_WORDS = 5              # longest synonym-listed phrase looked for in unquoted words
MODES = ('any', 'all')
CLOSE_MIN = 5                      # words this long or longer get close spellings
CLOSE_PER_TERM = 8                 # at most this many close spellings per term
KIND_WEIGHT = {'exact': 1.0, 'all_words': 0.8, 'synonym': 0.75, 'close': 0.6, 'some': 0.3}

_WORD = re.compile(r'[A-Za-z0-9]+(?:[\'’][A-Za-z]+)?|[^\sA-Za-z0-9]')
_SPACE = re.compile(r'\s+')
# A quoted phrase, a comma, or a run of anything else.
_TOKEN = re.compile(r'"([^"]*)"?|“([^”]*)”?|(,)|([^\s,"“”]+)')


@dataclass(frozen=True)
class Term:
    text: str
    pattern: re.Pattern


@dataclass(frozen=True)
class Group:
    """One thing the user asked for: its own words, and its synonyms (if synonyms are on)."""
    text: str
    quoted: bool
    own: Term
    synonyms: tuple[Term, ...] = ()
    close: tuple[Term, ...] = ()    # close spellings found in this patient's file

    @property
    def label(self) -> str:
        return f'"{self.text}"' if self.quoted else self.text


@dataclass(frozen=True)
class Query:
    raw: str
    mode: str                       # 'any' | 'all'
    use_synonyms: bool
    groups: tuple[Group, ...]
    together: re.Pattern | None     # the terms side by side as typed (2+ terms)
    dropped: int = 0                # terms past MAX_TERMS
    ignored: tuple[str, ...] = ()   # those terms, as typed

    @property
    def empty(self) -> bool:
        return not self.groups

    @property
    def synonyms(self) -> list[str]:
        return [s.text for g in self.groups for s in g.synonyms]

    @property
    def terms(self) -> list[tuple[str, bool]]:
        """Everything searched for, in order: (text, is_synonym)."""
        out: list[tuple[str, bool]] = []
        for g in self.groups:
            out.append((g.label, False))
            out += [(s.text, True) for s in g.synonyms]
        return out

    @property
    def close_spellings(self) -> list[tuple[str, list[str]]]:
        """(term, the close spellings found for it), for terms that have any."""
        return [(g.label, [c.text for c in g.close]) for g in self.groups if g.close]

    @property
    def first_text(self) -> str:
        return self.groups[0].text if self.groups else ''


@dataclass
class Match:
    kind: str                                   # best way it matched (KIND_WEIGHT keys)
    term: str                                   # synonym: the synonym(s) found; some: the terms found
    spans: list[tuple[int, int]] = field(default_factory=list)   # every hit, in text order
    found: int = 1                              # terms found
    total: int = 1                              # terms asked for

    @property
    def count(self) -> int:
        return len(self.spans)


def _word_pattern(word: str, last: bool, whole: bool) -> str:
    body = re.escape(word)
    if last and not whole and len(word) >= PREFIX_MIN and word.isalnum():
        return body                                  # a word start is enough
    return body + r'(?![A-Za-z0-9])'


def compile_phrase(text: str, whole: bool = False) -> re.Pattern | None:
    """A case-insensitive pattern for a phrase, following the word rule; None if no words.
    whole=True (quoted phrases): the last word must be whole too."""
    words = [w for w in _WORD.findall(text) if w.strip()]
    if not words:
        return None
    parts = [_word_pattern(w, i == len(words) - 1, whole) for i, w in enumerate(words)]
    return re.compile(r'(?<![A-Za-z0-9])' + r'[\W_]*'.join(parts), re.IGNORECASE)


def _listed(text: str) -> list[str]:
    """The synonym group of `text` (lower case), or [] if it isn't listed."""
    group = expand_query(text)
    return group if len(group) > 1 or (group and group[0] != text.lower().strip()) else []


def _tokens(q: str) -> list[tuple[str, str]]:
    """('quoted', phrase) | ('word', word) | ('break', ',') in order."""
    out = []
    for m in _TOKEN.finditer(q):
        quoted = m.group(1) if m.group(1) is not None else m.group(2)
        if quoted is not None:
            phrase = _SPACE.sub(' ', quoted).strip(' ,')
            if phrase:
                out.append(('quoted', phrase))
            out.append(('break', ''))
        elif m.group(3):
            out.append(('break', ','))
        elif any(c.isalnum() for c in m.group(4)):
            out.append(('word', m.group(4).strip('.;:()[]{}!?')))
    return out


def _runs(tokens: list[tuple[str, str]], synonyms: bool) -> list[tuple[str, bool]]:
    """(term, quoted) in order. Runs of unquoted words are joined where they name a listed
    condition (longest first), when synonyms are on."""
    out: list[tuple[str, bool]] = []
    run: list[str] = []

    def flush():
        i = 0
        while i < len(run):
            take = 1
            if synonyms:
                for n in range(min(CONCEPT_MAX_WORDS, len(run) - i), 1, -1):
                    if _listed(' '.join(run[i:i + n])):
                        take = n
                        break
            out.append((' '.join(run[i:i + take]), False))
            i += take
        run.clear()

    for kind, text in tokens:
        if kind == 'word':
            run.append(text)
        else:
            flush()
            if kind == 'quoted':
                out.append((text, True))
    flush()
    return out


def parse(q: str, mode: str = 'any', synonyms: bool = True) -> Query:
    raw = _SPACE.sub(' ', (q or '')).strip()
    mode = mode if mode in MODES else 'any'
    groups: list[Group] = []
    seen: set[str] = set()
    ignored: list[str] = []
    for text, quoted in _runs(_tokens(raw), synonyms):
        key = ('"' if quoted else '') + text.lower()
        if key in seen:
            continue
        own = compile_phrase(text, whole=quoted)
        if own is None:
            continue
        if len(groups) >= MAX_TERMS:
            if key not in seen:
                ignored.append(f'"{text}"' if quoted else text)
            seen.add(key)
            continue
        seen.add(key)
        syns: list[Term] = []
        if synonyms and not quoted:
            for syn in _listed(text):
                if syn == text.lower():
                    continue
                pat = compile_phrase(syn)
                if pat is not None:
                    syns.append(Term(syn, pat))
        groups.append(Group(text, quoted, Term(text, own), tuple(syns)))
    together = None
    if len(groups) > 1:
        together = compile_phrase(' '.join(g.text for g in groups), whole=groups[-1].quoted)
    return Query(raw=raw, mode=mode, use_synonyms=synonyms, groups=tuple(groups),
                 together=together, dropped=len(ignored), ignored=tuple(ignored))


def close_available() -> bool:
    try:
        import rapidfuzz  # noqa: F401
    except ImportError:
        return False
    return True


# British to American, for comparing spellings only.
_AMERICAN = ((re.compile('ae|oe'), 'e'), (re.compile('our'), 'or'), (re.compile('sulph'), 'sulf'),
             (re.compile('ll'), 'l'), (re.compile('is(?=e|ing|ation)'), 'iz'), (re.compile('yse'), 'yze'),
             (re.compile('re$'), 'er'))
# Word starts that mean opposite or different things a letter or two apart.
_OPPOSITES = (('hyper', 'hypo'), ('macro', 'micro'), ('inter', 'intra'), ('abduct', 'adduct'))
_ENDINGS = ('s', 'es', 'd', 'ed')


def _american(word: str) -> str:
    for pat, to in _AMERICAN:
        word = pat.sub(to, word)
    return word


@lru_cache(maxsize=1)
def _real_words() -> frozenset:
    """Correctly spelt words, in American spelling: the redaction core's bundled English list and
    the words of our own synonym list (for medical words the English list lacks)."""
    from bps_redaction.words import word_list_path
    with open(word_list_path(), encoding='utf-8') as f:
        words = {w.strip().lower() for w in f}
    for term in all_terms():
        words.update(_VOCAB_WORD.findall(term.lower()))
    return frozenset(_american(w) for w in words)


def is_misspelling_pair(word: str, cand: str) -> bool:
    """Whether two lower-case words a letter or two apart are worth treating as the same word
    (ADR-220): not opposites, and not two different correctly spelt words."""
    for a, b in _OPPOSITES:
        if (word.startswith(a) and cand.startswith(b)) or (word.startswith(b) and cand.startswith(a)):
            return False
    w, c = _american(word), _american(cand)
    if w == c or any(word == cand + e for e in _ENDINGS):
        return True
    real = _real_words()
    return not (w in real and c in real)


def with_close_spellings(query: Query, vocabulary) -> Query:
    """The query with each eligible term's close spellings from `vocabulary` (the lower-case words
    of the file being searched). Unchanged when rapidfuzz isn't installed."""
    try:
        from rapidfuzz import process
        from rapidfuzz.distance import OSA
    except ImportError:
        return query
    words = list(vocabulary)
    if not words:
        return query
    groups = []
    for g in query.groups:
        word = g.text.lower()
        if g.quoted or len(word) < CLOSE_MIN or not word.isalpha():
            groups.append(g)
            continue
        most = 1 if len(word) < 9 else 2
        taken = {word} | {t.text.lower() for t in g.synonyms}
        close: list[Term] = []
        for cand, dist, _ in process.extract(word, words, scorer=OSA.distance, score_cutoff=most,
                                             limit=CLOSE_PER_TERM * 4):
            if (dist == 0 or cand in taken or cand[0] != word[0] or not cand.isalpha()
                    or abs(len(cand) - len(word)) > most or g.own.pattern.match(cand)
                    or not is_misspelling_pair(word, cand)):
                continue
            pat = compile_phrase(cand, whole=True)
            if pat is not None:
                close.append(Term(cand, pat))
                taken.add(cand)
            if len(close) >= CLOSE_PER_TERM:
                break
        groups.append(Group(g.text, g.quoted, g.own, g.synonyms, tuple(close)))
    return Query(raw=query.raw, mode=query.mode, use_synonyms=query.use_synonyms,
                 groups=tuple(groups), together=query.together, dropped=query.dropped,
                 ignored=query.ignored)


_VOCAB_WORD = re.compile(r'[A-Za-z]{4,}')


def vocabulary(texts) -> set[str]:
    """The distinct lower-case words (4+ letters) in some texts."""
    out: set[str] = set()
    for t in texts:
        if t:
            out.update(w.lower() for w in _VOCAB_WORD.findall(t))
    return out


def match(query: Query, text: str | None) -> Match | None:
    """How `text` matches `query` (its best way), or None."""
    if not text or query.empty:
        return None
    spans: list[tuple[int, int]] = []
    found: list[str] = []
    via_synonym: list[str] = []
    via_close: list[str] = []
    for g in query.groups:
        own = [m.span() for m in g.own.pattern.finditer(text)]
        syn_hits: list[str] = []
        for s in g.synonyms:
            hits = [m.span() for m in s.pattern.finditer(text)]
            if hits:
                spans += hits
                syn_hits.append(s.text)
        close_hits: list[str] = []
        for c in g.close:
            hits = [m.span() for m in c.pattern.finditer(text)]
            if hits:
                spans += hits
                close_hits.append(c.text)
        spans += own
        if own:
            found.append(g.label)
        elif syn_hits:
            found.append(f'{g.label} (as {", ".join(syn_hits)})')
            via_synonym += syn_hits
        elif close_hits:
            found.append(f'{g.label} (as {", ".join(close_hits)})')
            via_close += close_hits
    total = len(query.groups)
    if not found or (query.mode == 'all' and len(found) < total):
        return None
    spans = _merge(spans)
    if len(found) < total:
        return Match('some', ', '.join(found), spans, len(found), total)
    if via_close:
        return Match('close', ', '.join(via_close), spans, total, total)
    if via_synonym:
        return Match('synonym', ', '.join(via_synonym), spans, total, total)
    if total == 1 or (query.together is not None and query.together.search(text)):
        return Match('exact', query.raw, spans, total, total)
    return Match('all_words', query.raw, spans, total, total)


def _merge(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def snippet(text: str, m: Match, side: int = SNIPPET_SIDE) -> list[tuple[str, bool]]:
    """The text around the first hit as (piece, is_hit) parts, whitespace collapsed.

    Parts are plain strings: the template escapes them, so nothing from the record is ever
    rendered as markup."""
    if not m.spans:
        return [(_SPACE.sub(' ', text[: 2 * side]).strip(), False)]
    first_s = m.spans[0][0]
    start = max(0, first_s - side)
    end = min(len(text), m.spans[0][1] + side)
    # Stretch to whole words, but not through a very long token (a URL, a run of characters).
    floor, ceil = max(0, start - 20), min(len(text), end + 20)
    while start > floor and text[start - 1].isalnum():
        start -= 1
    while end < ceil and text[end].isalnum():
        end += 1
    parts: list[tuple[str, bool]] = []
    if start > 0:
        parts.append(('… ', False))
    pos = start
    for s, e in m.spans:
        if e <= start or s >= end:
            continue
        s, e = max(s, start), min(e, end)
        if s > pos:
            parts.append((text[pos:s], False))
        parts.append((text[s:e], True))
        pos = e
    if pos < end:
        parts.append((text[pos:end], False))
    if end < len(text):
        parts.append((' …', False))
    return [(_SPACE.sub(' ', p), hit) for p, hit in parts if p]


def score(m: Match, field_weight: float = 1.0, years_ago: float | None = None) -> float:
    """Best-match order: how it matched (for Any, how many of the terms) x where, x a little for
    more hits, plus a little for recent."""
    base = KIND_WEIGHT.get(m.kind, 0.3)
    if m.kind == 'some':
        base += 0.4 * m.found / max(m.total, 1)          # always below a match on every term
    base *= field_weight
    more = 1 + 0.05 * min(m.count - 1, 6)
    recent = 0.0 if years_ago is None else max(0.0, 0.1 * (1 - min(years_ago, 10) / 10))
    return round(base * more + recent, 4)
