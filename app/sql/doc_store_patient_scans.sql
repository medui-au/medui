-- The document store (ADR-193): a patient's live, non-image documents, newest first.
-- Params: INTERNALID, months (NULL = whole history), months again.
-- Subject, Detail and ContactName are read only for the filters; never stored.
SELECT
    D1.DOCUMENTID,
    CONVERT(VARCHAR(10), D1.CORRESPONDENCEDATE, 120) AS DocDate,
    TRIM(D1.SUBJECT)     AS Subject,
    TRIM(D1.DETAIL)      AS Detail,
    TRIM(D1.ContactName) AS ContactName,
    D1.STORED,
    D2.DOCUMENTPAGEID
FROM CORRESPONDENCEIN D1
LEFT JOIN DOCUMENTPAGES D2 ON D1.DOCUMENTID = D2.DOCUMENTID
WHERE D1.INTERNALID = ?
  AND D1.RECORDSTATUS = 1
  AND ISNULL(D1.CLINICALIMAGE, 0) = 0
  AND (? IS NULL OR D1.CORRESPONDENCEDATE >= DATEADD(MONTH, -?, GETDATE()))
ORDER BY D1.CORRESPONDENCEDATE DESC, D1.DOCUMENTID DESC
