-- The document store (ADR-193): a patient's live reports from both sources, newest first:
-- filed (INVESTIGATIONS) and inbox (INCOMINGREPORTS). TestName is read for the filters only.
-- Params: INTERNALID, months (NULL = whole history), months, then the same three again.
SELECT 'investigation' AS Source, i.REPORTID,
       CONVERT(VARCHAR(10), i.COLLECTIONDATE, 120) AS DocDate,
       TRIM(i.TESTNAME) AS TestName
FROM INVESTIGATIONS i
WHERE i.InternalId = ? AND i.RECORDSTATUS > 0
  AND (? IS NULL OR i.COLLECTIONDATE >= DATEADD(MONTH, -?, GETDATE()))
UNION ALL
SELECT 'inbox' AS Source, ir.REPORTID,
       CONVERT(VARCHAR(10), ir.COLLECTIONDATE, 120) AS DocDate,
       TRIM(ir.TESTNAME) AS TestName
FROM INCOMINGREPORTS ir
WHERE ir.InternalId = ? AND ir.RECORDSTATUS > 0
  AND (? IS NULL OR ir.COLLECTIONDATE >= DATEADD(MONTH, -?, GETDATE()))
ORDER BY DocDate DESC, REPORTID DESC
