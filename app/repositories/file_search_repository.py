"""Full Patient File Search (ADR-212): reading one patient's record from BP (read-only)."""
from __future__ import annotations

from app.sql.query_loader import ReadOnlySession, load_query

STRUCTURED_PARAMS = 25          # the '?' placeholders in file_search_structured.sql, all INTERNALID


class BPRecord:
    def __init__(self, session: ReadOnlySession):
        self._s = session

    def visits(self, patient_id: int) -> list[dict]:
        return self._s.execute(load_query('file_search_visits'), [patient_id])

    def reports(self, patient_id: int) -> list[dict]:
        return self._s.execute(load_query('file_search_reports'), [patient_id, patient_id])

    def scans(self, patient_id: int) -> list[dict]:
        return self._s.execute(load_query('file_search_scans'), [patient_id])

    def letters(self, patient_id: int) -> list[dict]:
        return self._s.execute(load_query('file_search_letters'), [patient_id])

    def structured(self, patient_id: int) -> list[dict]:
        return self._s.execute(load_query('file_search_structured'), [patient_id] * STRUCTURED_PARAMS)
