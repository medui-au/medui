-- The patient's past-history items, coded or not and in any status, for why they have colonoscopies (ADR-262,
-- app/services/colonoscopy.py). A removed polyp or a treated cancer is often marked inactive, and still counts.
-- Parameter: patient_id.
SELECT ITEMCODE, TRIM(ITEMTEXT) AS ITEMTEXT, YEAR, PROVISIONAL
FROM PASTHISTORY
WHERE INTERNALID = ? AND RECORDSTATUS = 1;
