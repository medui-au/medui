"""Full Patient File Search (ADR-212): reading one patient's record from BP (read-only)."""
from __future__ import annotations

import re

import pyodbc

from app.sql.query_loader import ReadOnlySession, load_query

# SQL Server: a table or view (42S02) or a column (42S22) this BP database doesn't have. Seen on the
# demo data, which keeps only the BP columns MedUI read when it was made.
_MISSING_STATES = ('42S02', '42S22')

STRUCTURED_PARAMS = 24          # the '?' placeholders in file_search_structured.sql, all INTERNALID
STRUCTURED_COLUMNS = ('Lane', 'Kind', 'ItemKey', 'ItemDate', 'Title', 'B1', 'B2', 'B3')


def structured_parts(sql: str) -> list[tuple[str, str, int]]:
    """file_search_structured.sql as its parts: (label, statement, '?' count) each. A part's label is
    its comment ('-- Past history', 'UNION ALL -- Allergies and reactions'); its statement names the
    columns, which only the first part does in the UNION."""
    parts = []
    for i, chunk in enumerate(re.split(r'\n\s*UNION ALL\b', sql)):
        comments = [c.strip() for c in re.findall(r'--([^\n]*)', chunk)]
        label = (comments[-1] if i == 0 else comments[0]) if comments else f'part {i + 1}'
        body = re.sub(r'--[^\n]*', '', chunk).strip()
        statement = f"SELECT * FROM ({body}) AS part ({', '.join(STRUCTURED_COLUMNS)})"
        parts.append((label, statement, body.count('?')))
    return parts


class NotInThisBP(Exception):
    """A query names a table or column this BP database doesn't have: that source is skipped."""


class BPRecord:
    def __init__(self, session: ReadOnlySession):
        self._s = session

    def _run(self, name: str, params: list, sql: str | None = None) -> list[dict]:
        try:
            return self._s.execute(sql if sql is not None else load_query(name), params)
        except pyodbc.ProgrammingError as exc:
            if exc.args and exc.args[0] in _MISSING_STATES:
                raise NotInThisBP(name) from exc
            raise

    def visits(self, patient_id: int) -> list[dict]:
        return self._run('file_search_visits', [patient_id])

    def reports(self, patient_id: int) -> list[dict]:
        return self._run('file_search_reports', [patient_id, patient_id])

    def scans(self, patient_id: int) -> list[dict]:
        return self._run('file_search_scans', [patient_id])

    def letters(self, patient_id: int) -> list[dict]:
        return self._run('file_search_letters', [patient_id])

    def structured(self, patient_id: int) -> list[dict]:
        return self._run('file_search_structured', [patient_id] * STRUCTURED_PARAMS)

    def structured_by_part(self, patient_id: int) -> tuple[list[dict], list[str]]:
        """The structured query one part at a time, for a BP database that lacks a table or column
        some parts read (the demo data): (rows of the parts that ran, labels of those that couldn't).
        Only called after the whole query failed, so a full BP never runs it."""
        rows: list[dict] = []
        missing: list[str] = []
        for label, statement, n in structured_parts(load_query('file_search_structured')):
            try:
                rows += self._run('file_search_structured', [patient_id] * n, statement)
            except NotInThisBP:
                missing.append(label)
        return rows, missing

    def prescribing(self, patient_id: int) -> list[dict]:
        return self._run('file_search_prescribing', [patient_id])
