"""NIP condition codes (ADR-203): which Past History codes make a patient eligible, or possibly
eligible, for a funded pneumococcal, shingles or COVID-19 vaccine below the age-based groups.

An admin mapping table, nip_condition_codes (Admin → Mapping Tables), one row per vaccine type:

  vax_type                 Pneumococcal | Shingles | COVID-19
  eligible_codes           codes for conditions the NIP funds without question
  possibly_eligible_codes  edge cases, and conditions funded only on a listed therapy, at a
                           stage, or within a time: the doctor decides
  note                     free text: the source the lists follow

It is created and filled with the lists below on first use; after that it is the practice's.
The lists follow the Australian Immunisation Handbook tables of risk conditions for pneumococcal
vaccination (updated 30 September 2026) and for zoster vaccination (updated 24 October 2024), and
its levels of immunocompromise (updated 24 October 2025; COVID-19 is funded for severe only),
mapped to Best Practice condition codes by the maintainer and clinical lead.
"""
import time

from flask import current_app

TABLE = 'nip_condition_codes'
COLUMNS = (('vax_type', 'TEXT'), ('eligible_codes', 'TEXT'), ('possibly_eligible_codes', 'TEXT'),
           ('note', 'TEXT'))
DESCRIPTION = ('Past History codes for NIP-funded pneumococcal, shingles and COVID-19 vaccines below the age '
               'groups: eligible (funded without question) and possibly eligible (the doctor decides). '
               'Comma-separated Best Practice condition codes; active Past History items only.')

PNEUMOCOCCAL = 'Pneumococcal'
SHINGLES = 'Shingles'
COVID = 'COVID-19'

DEFAULTS = {
    PNEUMOCOCCAL: (
        (3958, 3959, 2176, 2222, 2226, 2350, 2175, 2264, 3765, 3814, 5892, 5762, 672, 414, 702, 598,
         928, 929, 7506, 2882, 2853, 584, 27671),
        (208, 211, 7693, 8320, 2374, 2346, 3047, 2490, 662, 3132, 1564, 4467, 1723, 1722, 1378, 1376,
         2039),
        'Australian Immunisation Handbook: risk conditions for pneumococcal vaccination and '
        'eligibility for NIP funding (updated 30 September 2026).'),
    SHINGLES: (
        (2175, 2222, 2226, 2176, 2350, 2264, 2346, 2374, 3047, 7506, 2882, 2853, 3765, 3814),
        (5892, 2862, 3102, 7318, 1249, 662, 3132, 1564, 3170, 265, 267, 233, 3171, 664, 4338, 1519,
         3340, 1261, 3243, 3222, 763, 1378, 2351, 5121, 3050, 5713, 3052, 5965, 889, 5550, 2752, 462),
        'Australian Immunisation Handbook: risk conditions and immunosuppressive therapies for '
        'zoster vaccination and eligibility for NIP funding (updated 24 October 2024). Possibly '
        'eligible includes conditions funded only on a listed therapy now or within 6 months.'),
    COVID: (
        (),
        (2175, 2176, 2222, 2226, 2350, 2264, 2346, 2374, 3047, 5892, 3765, 3814, 2862),
        'Australian Immunisation Handbook: levels of immunocompromise (updated 24 October 2025). '
        'COVID-19 is funded for severe immunocompromise only. These conditions are severe only '
        'during or soon after treatment (haematological malignancy relapsed, refractory or on '
        'multidrug or B/T-cell therapy within 6 months; stem cell transplant within 24 months; '
        'solid organ transplant within 12 months; chemotherapy within 3 months), so the doctor '
        'decides. Autoimmune conditions (severe only on high-dose therapy) are left out.'),
}

_TTL = 300
_mem: tuple[dict, float] | None = None


def _parse(raw) -> frozenset:
    return frozenset(int(p) for p in str(raw or '').replace(';', ',').split(',') if p.strip().isdigit())


def ensure_table() -> bool:
    """Create and fill the table if it isn't there. True if it was created now."""
    from app.services import mapping_service
    if mapping_service.get_table(TABLE):
        return False
    mapping_service.create_table(TABLE, 'NIP condition codes (pneumococcal, shingles, COVID-19)',
                                 DESCRIPTION)
    for col, col_type in COLUMNS:
        mapping_service.column_add(TABLE, col, col_type)
    for vax, (eligible, possibly, note) in DEFAULTS.items():
        mapping_service.row_insert(TABLE, {
            'vax_type': vax,
            'eligible_codes': ', '.join(str(c) for c in eligible),
            'possibly_eligible_codes': ', '.join(str(c) for c in possibly),
            'note': note,
        })
    return True


def codes() -> dict[str, tuple[frozenset, frozenset]]:
    """{vax_type: (eligible codes, possibly eligible codes)}, cached for five minutes. A code in
    both lists counts as eligible. Raises ValueError if the table can't be read."""
    global _mem
    if _mem and (time.monotonic() - _mem[1]) < _TTL:
        return _mem[0]
    from sqlalchemy.exc import SQLAlchemyError
    from app.extensions import db
    from app.services import mapping_service
    try:
        ensure_table()
        rows, _total = mapping_service.get_rows(TABLE, page=1, per_page=100)
    except SQLAlchemyError as exc:
        db.session.rollback()
        current_app.logger.error('nip_condition_codes unreadable: %s', exc)
        raise ValueError('nip_condition_codes unreadable') from exc
    result: dict[str, tuple[frozenset, frozenset]] = {}
    for row in rows:
        vax = (row.get('vax_type') or '').strip()
        if not vax:
            continue
        eligible = _parse(row.get('eligible_codes'))
        possibly = _parse(row.get('possibly_eligible_codes')) - eligible
        old_e, old_p = result.get(vax, (frozenset(), frozenset()))
        result[vax] = (old_e | eligible, (old_p | possibly) - (old_e | eligible))
    _mem = (result, time.monotonic())
    return result


def reset_cache() -> None:
    global _mem
    _mem = None
