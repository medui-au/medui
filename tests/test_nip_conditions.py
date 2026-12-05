"""ADR-203: the NIP condition table: two rows, eligible and possibly eligible."""
from app.services import nip_conditions as nc


def test_defaults_follow_the_agreed_split():
    pe, pp, _ = nc.DEFAULTS[nc.PNEUMOCOCCAL]
    se, sp, _ = nc.DEFAULTS[nc.SHINGLES]
    assert (len(pe), len(pp), len(se), len(sp)) == (23, 17, 14, 32)
    for e, p in ((pe, pp), (se, sp)):
        assert len(set(e)) == len(e) and len(set(p)) == len(p) and not set(e) & set(p)
    # Codes the funding tables exclude for adults are in neither pneumococcal list.
    for excluded in (1470, 1345, 3063, 7505, 8120, 8119, 7504, 7503):
        assert excluded not in pe and excluded not in pp
    assert 462 not in pe + pp and 462 in sp       # lung cancer: shingles only, on chemotherapy


def test_covid_row_is_severe_immunocompromise_only():
    ce, cp, note = nc.DEFAULTS[nc.COVID]
    assert ce == () and len(cp) == len(set(cp)) == 13      # nothing here is severe on its own
    assert set(cp) <= set(nc.DEFAULTS[nc.SHINGLES][0]) | {5892, 2862}
    for not_severe in (3958, 3959, 7506, 2882, 2853, 462, 3170, 265):   # asplenia, CKD 5, autoimmune
        assert not_severe not in cp
    assert 'severe immunocompromise only' in note


def test_codes_read_from_the_table(monkeypatch):
    from app.services import mapping_service
    rows = [{'vax_type': 'Pneumococcal', 'eligible_codes': '1, 2;3', 'possibly_eligible_codes': '3, 4, x'},
            {'vax_type': 'Shingles', 'eligible_codes': '', 'possibly_eligible_codes': '9'},
            {'vax_type': '', 'eligible_codes': '7', 'possibly_eligible_codes': ''}]
    monkeypatch.setattr(mapping_service, 'get_table', lambda name: True)
    monkeypatch.setattr(mapping_service, 'get_rows', lambda name, page, per_page: (rows, len(rows)))
    nc.reset_cache()
    try:
        got = nc.codes()
    finally:
        nc.reset_cache()
    assert got == {'Pneumococcal': (frozenset({1, 2, 3}), frozenset({4})),
                   'Shingles': (frozenset(), frozenset({9}))}
