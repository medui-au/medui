-- The document store (ADR-193): one document as BP holds it now, read just before it is stored
-- (owner, status and where its content is). Param: DOCUMENTID. One row per page row, in page
-- order: older scans keep one page per row (ADR-207).
SELECT
    D1.DOCUMENTID,
    D1.INTERNALID,
    D1.RECORDSTATUS,
    TRIM(D1.SUBJECT)     AS Subject,
    TRIM(D1.DETAIL)      AS Detail,
    TRIM(D1.ContactName) AS ContactName,
    ISNULL(D1.CLINICALIMAGE, 0) AS CLINICALIMAGE,
    CONVERT(VARCHAR(10), D1.CORRESPONDENCEDATE, 120) AS DocDate,
    D1.STORED,
    D2.DOCUMENTPAGEID
FROM CORRESPONDENCEIN D1
LEFT JOIN DOCUMENTPAGES D2 ON D1.DOCUMENTID = D2.DOCUMENTID
WHERE D1.DOCUMENTID = ?
ORDER BY D2.PAGENUMBER, D2.DOCUMENTPAGEID
