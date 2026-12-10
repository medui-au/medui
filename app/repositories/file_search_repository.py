"""Full Patient File Search (ADR-212): reading one patient's record from BP (read-only)."""
from __future__ import annotations

import pyodbc

from app.sql.query_loader import ReadOnlySession, load_query

# SQL Server: a table or view (42S02) or a column (42S22) this BP database doesn't have. Seen on the
# demo data, which keeps only the BP columns MedUI read when it was made.
_MISSING_STATES = ('42S02', '42S22')

STRUCTURED_PARAMS = 24          # the '?' placeholders in file_search_structured.sql, all INTERNALID


class NotInThisBP(Exception):
    """A query names a table or column this BP database doesn't have: that source is skipped."""


class BPRecord:
    def __init__(self, session: ReadOnlySession):
        self._s = session

    def _run(self, name: str, params: list) -> list[dict]:
        try:
            return self._s.execute(load_query(name), params)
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

    def prescribing(self, patient_id: int) -> list[dict]:
        return self._run('file_search_prescribing', [patient_id])
