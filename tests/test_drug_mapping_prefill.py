"""The drug-mapping popup is filled from an unapproved starter-list row, to be checked.
Invented product only."""
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader

TEMPLATES = Path(__file__).resolve().parent.parent / 'app' / 'templates'


def render(existing=None, starter=None, suggested_atc=None):
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)))
    env.globals['url_for'] = lambda *a, **k: '/x'
    return env.get_template('clinical/_sections/drug_mapping_popup.html').render(
        patient_id=1, product_id=99999, brand_name='Examplor 10 mg tablet',
        existing=existing, starter=starter, suggested_atc=suggested_atc)


def test_starter_row_fills_the_form_with_a_check_note_and_no_pbs_lookup():
    html = render(starter=SimpleNamespace(generic_name='exampline', atc_code='Z99ZZ01'))
    assert 'value="exampline"' in html and 'value="Z99ZZ01"' in html
    assert "From MedUI's starter list: check before approving." in html
    assert 'pbs-suggest' not in html and 'Looking up PBS' not in html


def test_starter_row_without_atc_leaves_it_blank():
    html = render(starter=SimpleNamespace(generic_name='exampline', atc_code=None))
    assert 'value="exampline"' in html and 'name="atc_code"\n           value=""' in html


def test_nothing_known_asks_pbs_as_before():
    html = render()
    assert 'pbs-suggest' in html and 'starter list' not in html


def test_approved_mapping_shown_as_before():
    html = render(existing=SimpleNamespace(generic_name='exampline', atc_code=None),
                  suggested_atc='Z99ZZ02')
    assert 'value="exampline"' in html and 'value="Z99ZZ02"' in html
    assert 'pbs-suggest' not in html and 'starter list' not in html
