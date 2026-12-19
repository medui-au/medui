-- Is the patient recorded in Best Practice as Aboriginal and/or Torres Strait Islander (1, 2, 3), or as neither (999)?
-- 1, 0, or NULL when nothing about it is recorded. As Is_ATSI in patient_json_demographics.sql.
SELECT
    CASE
        WHEN MAX(CASE WHEN ETHNICCODE IN (1, 2, 3) THEN 1 ELSE 0 END) = 1 THEN 1
        WHEN MAX(CASE WHEN ETHNICCODE = 999 THEN 1 ELSE 0 END) = 1 THEN 0
    END AS IsATSI
FROM PATIENTETHNICITY
WHERE INTERNALID = ? AND RECORDSTATUS = 1;
