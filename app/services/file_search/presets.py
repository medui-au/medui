"""Search presets (ADR-219): a practice-editable table naming a topic, the history items it
belongs to and the words to search for.

An admin mapping table, search_presets (Admin → Mapping Tables), the same machinery as
condition_codes (ADR-108): created on first use with its starting row (Heart history), read
through a five-minute cache. A row with conditions or item codes gives the matching past history
items a [TL] link (a Timeline run of that search); a row with neither, or with `menu` ticked,
is listed under Quick AI Reports.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from flask import current_app

TABLE = 'search_presets'
COLUMNS = (('label', 'TEXT'), ('conditions', 'TEXT'), ('item_codes', 'TEXT'),
           ('search_terms', 'TEXT'), ('any_terms', 'BOOLEAN'), ('synonyms', 'BOOLEAN'),
           ('style', 'TEXT'), ('budget', 'INTEGER'), ('workflow', 'TEXT'), ('menu', 'BOOLEAN'),
           ('active', 'BOOLEAN'), ('note', 'TEXT'))
DESCRIPTION = (
    'Search presets for the Timeline workflow, ADR-219. label names the topic. conditions '
    '(from condition_codes, comma-separated) and item_codes (BP past-history item codes, '
    'comma-separated) choose the past history items that get a [TL] link. search_terms are the '
    'words, as typed on File Search. any_terms / synonyms as on File Search (blank: yes). style '
    'passages or whole and budget 5000 / 10000 / 20000, blank for the workflow\'s own. workflow: '
    'a [TL] workflow by name, blank for the first active one. menu: also under Quick AI Reports '
    '(a row with no conditions and no codes always is). active: blank or ticked to use the row.')
_TTL = 300
_mem: tuple[list, float] | None = None

HEART_TERMS = ('angina, "myocardial infarction", coronary, stent, angioplasty, CABG, '
               '"atrial fibrillation", "heart failure", cardiomyopathy, pacemaker, echocardiogram, '
               'cardiologist, valve, tachycardia')
DEFAULT_ROWS = (
    {'label': 'Heart history',
     'conditions': 'ihd, af, cardiomyopathy, pacemaker, revascularisation',
     # heart failure; valves; rhythm; LVH; VSD (Best Practice dictionary codes)
     'item_codes': '1345, 1347, 1348, 1350, 6178, 6179, 7226, 3694, 3695, 3840, 4479, 2316, 13256, '
                   '4172, 2662, 4475, 9520, 2214, 4509',
     'search_terms': HEART_TERMS, 'any_terms': True, 'synonyms': True, 'style': 'passages',
     'budget': 20000, 'menu': True, 'active': True,
     'note': 'No bare "heart" or "cardiac": they bring in routine examination lines.'},
)


@dataclass(frozen=True)
class Preset:
    id: int
    label: str
    conditions: tuple[str, ...]
    item_codes: frozenset
    terms: str
    any: bool
    synonyms: bool
    style: str | None
    budget: int | None
    workflow: str | None
    menu: bool

    @property
    def coded(self) -> bool:
        return bool(self.conditions or self.item_codes)

    @property
    def in_menu(self) -> bool:
        return self.menu or not self.coded

    def spec(self) -> dict:
        """The Searched Context form's values (clean_spec checks them)."""
        out = {'terms': self.terms, 'label': self.label, 'any': self.any,
               'synonyms': self.synonyms}
        if self.style:
            out['style'] = self.style
        if self.budget:
            out['budget'] = self.budget
        return out

    def request(self) -> str:
        """The words a [TL] run puts in the request box."""
        return f'Timeline of what is recorded about {self.label}.'


def _flag(value, default: bool = True) -> bool:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, str):
        return value.strip().lower() in ('1', 'true', 't', 'yes', 'y')
    return bool(value)


def _codes(raw) -> frozenset:
    out = set()
    for part in str(raw or '').replace(';', ',').split(','):
        part = part.strip()
        if part.isdigit():
            out.add(int(part))
    return frozenset(out)


def _names(raw) -> tuple[str, ...]:
    return tuple(dict.fromkeys(p.strip().lower() for p in str(raw or '').replace(';', ',').split(',')
                               if p.strip()))


def from_row(row: dict) -> Preset | None:
    """A table row as a Preset; None for an inactive row or one with no label or words."""
    label = str(row.get('label') or '').strip()
    terms = str(row.get('search_terms') or '').strip()
    if not label or not terms or not _flag(row.get('active')):
        return None
    style = str(row.get('style') or '').strip().lower() or None
    try:
        budget = int(row.get('budget')) if row.get('budget') not in (None, '') else None
    except (TypeError, ValueError):
        budget = None
    return Preset(id=int(row['id']), label=label[:120], conditions=_names(row.get('conditions')),
                  item_codes=_codes(row.get('item_codes')), terms=terms,
                  any=_flag(row.get('any_terms')), synonyms=_flag(row.get('synonyms')),
                  style=style if style in ('passages', 'whole') else None, budget=budget,
                  workflow=str(row.get('workflow') or '').strip() or None,
                  menu=_flag(row.get('menu'), default=False))


def ensure_table() -> bool:
    """Create and fill the table if it isn't there. True if it was created now."""
    from app.services import mapping_service
    if mapping_service.get_table(TABLE):
        return False
    mapping_service.create_table(TABLE, 'Search presets (Timeline)', DESCRIPTION)
    for col, col_type in COLUMNS:
        mapping_service.column_add(TABLE, col, col_type)
    for row in DEFAULT_ROWS:
        mapping_service.row_insert(TABLE, dict(row))
    return True


def presets() -> list[Preset]:
    """The active presets, in table order, cached for five minutes. Empty if the table can't
    be read (nothing shows a [TL] link then)."""
    global _mem
    if _mem and (time.monotonic() - _mem[1]) < _TTL:
        return _mem[0]
    from sqlalchemy.exc import SQLAlchemyError
    from app.extensions import db
    from app.services import mapping_service
    try:
        ensure_table()
        rows, _total = mapping_service.get_rows(TABLE, page=1, per_page=1000)
    except (ValueError, SQLAlchemyError) as exc:
        db.session.rollback()
        current_app.logger.error('search_presets unreadable: %s', exc)
        return []
    result = [p for p in (from_row(r) for r in rows) if p]
    _mem = (result, time.monotonic())
    return result


def clear_cache() -> None:
    global _mem
    _mem = None


def get(preset_id) -> Preset | None:
    """An active preset by id; None for an unknown or inactive one."""
    try:
        pid = int(preset_id)
    except (TypeError, ValueError):
        return None
    return next((p for p in presets() if p.id == pid), None)


def codes_of(preset: Preset, condition_codes: dict) -> frozenset:
    """The item codes a preset covers: its own and its conditions' (condition_codes)."""
    out = set(preset.item_codes)
    for c in preset.conditions:
        out |= condition_codes.get(c, frozenset())
    return frozenset(out)


def by_item_code(items: list[Preset] | None = None, condition_codes: dict | None = None) -> dict[int, Preset]:
    """{BP item code: the first preset covering it}."""
    if items is None:
        items = presets()
    if condition_codes is None:
        from app.services import condition_codes as cc
        condition_codes = cc.codes() if any(p.conditions for p in items) else {}
    out: dict[int, Preset] = {}
    for p in items:
        for code in codes_of(p, condition_codes):
            out.setdefault(code, p)
    return out


def menu(items: list[Preset] | None = None) -> list[Preset]:
    """The presets listed under Quick AI Reports."""
    return [p for p in (presets() if items is None else items) if p.in_menu]


def timeline_workflow(preset: Preset | None = None):
    """The active [TL] workflow a preset runs: the one it names, else the first by name.
    None if there is none (no [TL] links or menu entries then)."""
    from sqlalchemy import func
    from app.models.pipeline import Pipeline, PipelineStatus
    q = (Pipeline.query.filter(func.lower(Pipeline.classifier).in_(('[tl]', 'tl')),
                               Pipeline.status == PipelineStatus.active)
         .order_by(Pipeline.name))
    found = q.all()
    if preset and preset.workflow:
        named = next((p for p in found if p.name.strip().lower() == preset.workflow.lower()), None)
        if named:
            return named
    return found[0] if found else None
