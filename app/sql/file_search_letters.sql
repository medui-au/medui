-- Full Patient File Search (ADR-212): a patient's live outgoing letters (CORRESPONDENCEOUT), with
-- what BP lists for each. The content is read from the document store, or from BP while searching.
-- Confidential letters (flag 1) come back without their listing text, to be counted only.
-- Param: INTERNALID.
SELECT
    L.RECORDID,
    CONVERT(VARCHAR(10), L.CORRESPONDENCEDATE, 120) AS ItemDate,
    CASE WHEN L.CONFIDENTIALFLAG = 1 THEN 1 ELSE 0 END AS Confidential,
    L.STORED,
    CASE WHEN ISNULL(L.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(L.CATEGORY)    END AS Category,
    CASE WHEN ISNULL(L.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(L.SUBJECT)     END AS Subject,
    CASE WHEN ISNULL(L.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(L.CONTACTNAME) END AS ContactName,
    CASE WHEN ISNULL(L.CONFIDENTIALFLAG, 0) <> 1 THEN TRIM(L.COMMENT)     END AS Comment
FROM CORRESPONDENCEOUT L
WHERE L.INTERNALID = ?
  AND L.RECORDSTATUS = 1
ORDER BY L.CORRESPONDENCEDATE DESC, L.RECORDID DESC
