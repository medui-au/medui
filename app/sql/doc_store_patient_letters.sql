-- The document store (ADR-193): a patient's live outgoing letters (CORRESPONDENCEOUT), newest
-- first. Letters marked confidential in BP are never read. Subject, recipient and sender are read for
-- the filters and the bundle listing only; never stored.
-- Params: INTERNALID, months (NULL = whole history), months again.
SELECT
    RECORDID,
    CONVERT(VARCHAR(10), CORRESPONDENCEDATE, 120) AS DocDate,
    TRIM(SUBJECT)     AS Subject,
    TRIM(CONTACTNAME) AS Recipient,
    TRIM(SENDERNAME)  AS Sender,
    STORED
FROM CORRESPONDENCEOUT
WHERE INTERNALID = ?
  AND RECORDSTATUS = 1
  AND ISNULL(CONFIDENTIALFLAG, 0) = 0
  AND (? IS NULL OR CORRESPONDENCEDATE >= DATEADD(MONTH, -?, GETDATE()))
ORDER BY CORRESPONDENCEDATE DESC, RECORDID DESC
