"""Patient document lists are ordered by the document's date, not its BP id.

A record imported from another practice gets new, higher ids for old documents, so ordering by
id put them above this practice's newer ones (and into the AI's last-10 documents block).
"""
import re
from pathlib import Path

import pytest

SQL = Path(__file__).resolve().parents[1] / 'app' / 'sql'


@pytest.mark.parametrize('name, date_column, id_column', [
    ('patient_scans', 'CORRESPONDENCEIN.CORRESPONDENCEDATE', 'DocumentId'),
    ('patient_letters', 'CORRESPONDENCEOUT.CORRESPONDENCEDATE', 'RECORDID'),
    ('patient_json_scans', '[CORRESPONDENCEIN].[CORRESPONDENCEDATE]', '[DOCUMENTID]'),
])
def test_documents_ordered_by_date_then_id(name, date_column, id_column):
    text = (SQL / f'{name}.sql').read_text()
    order = re.search(r'ORDER BY (.+?);', text, re.S).group(1)
    # The table-qualified column: the bare name would sort by the dd/mm/yyyy text alias.
    assert [p.strip() for p in order.split(',')] == [f'{date_column} DESC', f'{id_column} DESC']
