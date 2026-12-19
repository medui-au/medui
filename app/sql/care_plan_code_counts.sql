-- Coded past-history items on active patients' lists: how many patients have each (ADR-244).
-- For Practice Protocols → Condition names. No parameters; no patient is identified.
SELECT PH.ITEMCODE, COUNT(DISTINCT PH.INTERNALID) AS N
FROM PASTHISTORY PH
JOIN PATIENTS P ON P.INTERNALID = PH.INTERNALID
WHERE PH.RECORDSTATUS = 1 AND PH.ITEMCODE > 0 AND PH.STATUSCODE IN (0, 1)
  AND P.RECORDSTATUS = 1 AND P.PATIENTSTATUS = 1
GROUP BY PH.ITEMCODE;
