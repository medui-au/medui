-- Current medicines on active patients' lists: how many entries each product name has (ADR-244).
-- For Practice Protocols → Medicines. No parameters; no patient is identified.
SELECT RX.PRODUCTID, RTRIM(RX.DRUGNAME) AS DRUGNAME, COUNT(*) AS N
FROM CURRENTRX RX
JOIN PATIENTS P ON P.INTERNALID = RX.INTERNALID
WHERE RX.RECORDSTATUS = 1 AND RX.RXSTATUS = 1
  AND P.RECORDSTATUS = 1 AND P.PATIENTSTATUS = 1
GROUP BY RX.PRODUCTID, RTRIM(RX.DRUGNAME);
