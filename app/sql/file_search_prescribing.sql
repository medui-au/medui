-- Full Patient File Search (ADR-212): prescribing history, one row per product (how often, first and last).
-- Same columns as file_search_structured.sql. Its own statement, so a BP database without these tables
-- (the demo data) loses only this part. Param: INTERNALID.
SELECT 'meds' AS Lane, 'Prescribed' AS Kind, 'rx:' + LEFT(TRIM(si.PRODUCTNAME), 80) AS ItemKey,
       CONVERT(VARCHAR(10), MAX(p.SCRIPTDATE), 120) AS ItemDate,
       TRIM(si.PRODUCTNAME) AS Title,
       CONCAT('Prescribed ', COUNT(*), ' times, first ', CONVERT(VARCHAR(10), MIN(p.SCRIPTDATE), 103)) AS B1,
       CAST(MAX(si.INSTRUCTIONS) AS VARCHAR(MAX)) AS B2, CAST(NULL AS VARCHAR(MAX)) AS B3
FROM SCRIPTITEMS si JOIN PRESCRIPTIONS p ON p.SCRIPTID = si.SCRIPTID
WHERE si.INTERNALID = ? AND si.RECORDSTATUS = 1 AND p.RECORDSTATUS = 1
GROUP BY TRIM(si.PRODUCTNAME)
