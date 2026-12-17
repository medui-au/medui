"""Two LOINC codes some laboratories use for another test count only in the right units (ADR-238).
The queries run on Best Practice's SQL Server, so these tests read their text."""
import re
from pathlib import Path

import pytest

SQL = Path(__file__).resolve().parents[1] / 'app' / 'sql'
EGFR = ('patient_egfr_series', 'review_egfr', 'patient_get_demographics', 'patient_json_demographics',
        'patient_json_demographics_noid')


def _text(path: Path) -> str:
    return ' '.join(re.sub(r'--[^\n]*', '', path.read_text(encoding='utf-8')).split())


@pytest.mark.parametrize('name', EGFR)
def test_comment_code_is_an_egfr_only_in_egfr_units(name):
    """Both halves of each query (inbox and filed results) ask for the unit."""
    sql = _text(SQL / f'{name}.sql')
    guarded = re.findall(r"LOINCCODE = '15423-7' AND LTRIM\((?:[IR]V\.)?UNITS\) LIKE 'mL/min%'", sql)
    assert len(guarded) == 2 and sql.count('15423-7') == 2


def test_parietal_cell_code_is_b12_only_in_b12_units():
    sql = _text(SQL / 'patient_marker_results.sql')
    guarded = re.findall(r"= '5271-2' AND \(LTRIM\([IR]V\.UNITS\) LIKE 'pmol/L%' OR LTRIM\([IR]V\.UNITS\) LIKE 'pg/mL%' "
                         r"OR LTRIM\([IR]V\.UNITS\) LIKE 'ng/L%'\)", sql)
    assert len(guarded) == 2 and sql.count('5271-2') == 3          # and once where it is named b12


def test_no_other_query_reads_the_two_codes():
    users = {p.stem for p in SQL.rglob('*.sql') if re.search(r'15423-7|5271-2', _text(p))}
    assert users == {*EGFR, 'patient_marker_results'}
