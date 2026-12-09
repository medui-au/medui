-- Full Patient File Search (ADR-212): a patient's live incoming documents (CORRESPONDENCEIN), one
-- row per document, with what BP lists for each. The content is read from the document store.
-- Confidential documents (flag 1) come back without their listing text, to be counted only.
-- Param: INTERNALID.
SELECT
    D.DOCUMENTID,
    CONVERT(VARCHAR(10), D.CORRESPONDENCEDATE, 120) AS ItemDate,
    CASE WHEN D.CONFIDENTIALFLAG = 1 THEN 1 ELSE 0 END AS Confidential,
    ISNULL(D.CLINICALIMAGE, 0)                      AS ClinicalImage,
    CASE WHEN ISNULL(D.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(D.CATEGORY)    END AS Category,
    CASE WHEN ISNULL(D.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(D.SUBJECT)     END AS Subject,
    CASE WHEN ISNULL(D.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(D.DETAIL)      END AS Detail,
    CASE WHEN ISNULL(D.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(D.CONTACTNAME) END AS ContactName,
    CASE WHEN ISNULL(D.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(D.COMMENT)     END AS Comment
FROM CORRESPONDENCEIN D
WHERE D.INTERNALID = ?
  AND D.RECORDSTATUS = 1
ORDER BY D.CORRESPONDENCEDATE DESC, D.DOCUMENTID DESC
