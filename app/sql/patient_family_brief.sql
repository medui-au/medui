-- Family history entries for the short medical history in a care plan (ADR-245). Deleted entries are left out.
-- Parameter: patient_id.
SELECT TRIM(R.RELATIONNAME) AS Relation, TRIM(F.CONDITION) AS Condition, F.DISEASECOMMENT AS Comment
FROM FAMILYHISTORYDETAIL F
INNER JOIN RELATIONS R ON F.RELATIONCODE = R.RELATIONCODE
WHERE F.INTERNALID = ? AND F.RECORDSTATUS = 1
ORDER BY F.RECORDID;
