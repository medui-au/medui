-- The patient's past history for the short medical history in a care plan (ADR-245): names and
-- notes as recorded. Parameter: patient_id.
SELECT
    TRIM(ITEMTEXT) AS ItemText,
    YEAR AS ItemYear,
    LOCATIONCODE AS LocationCode,
    STATUSCODE AS StatusCode,
    ISNULL(PROVISIONAL, 0) AS Provisional,
    CAST(DETAILS AS VARCHAR(MAX)) AS Details
FROM PASTHISTORY
WHERE InternalId = ? AND RECORDSTATUS = 1
  -- STATUSCODE 0 is a "Reason for visit" copied to Past History: kept when coded (ADR-145).
  AND NOT (STATUSCODE = 0 AND ITEMCODE = 0)
ORDER BY CASE WHEN YEAR > 0 THEN 0 ELSE 1 END, YEAR DESC, ITEMTEXT;
