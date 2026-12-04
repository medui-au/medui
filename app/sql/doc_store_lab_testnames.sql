-- The document store (ADR-193): every (provider, test name) pair filed in INVESTIGATIONS, from
-- which the routine-pathology test names are worked out (app/data/doc_store_filters.json).
-- Read at most once a day per process. No patient columns.
SELECT DISTINCT TRIM(PROVIDERNAME) AS ProviderName, TRIM(TESTNAME) AS TestName
FROM INVESTIGATIONS
WHERE TESTNAME IS NOT NULL
