-- One patient's National Cancer Screening Register check and alerts, as Best Practice last stored them (ADR-263,
-- app/services/screening_register.py). InUse is 0 while Best Practice holds no check for anyone. One row per alert;
-- one row with no alert otherwise. A deleted alert isn't read; one hidden in Best Practice is only counted.
-- A Best Practice database without these tables is a normal case: the caller treats it as "not available".
-- Parameter: patient_id.
SELECT U.InUse, S.NCSRStatus, S.NCSRBowelOptOut, S.NCSRCervicalOptOut, S.NCSRLastSynchronised, N.CategoryText, N.DisplayText, N.Hidden
FROM (SELECT CAST(? AS int) AS PatientID,
             CASE WHEN EXISTS (SELECT 1 FROM PatientNCSRStatus) THEN 1 ELSE 0 END AS InUse) U
OUTER APPLY (SELECT TOP 1 NCSRStatus, NCSRBowelOptOut, NCSRCervicalOptOut, NCSRLastSynchronised
             FROM PatientNCSRStatus WHERE InternalID = U.PatientID ORDER BY NCSRLastSynchronised DESC) S
LEFT JOIN PatientNCSRNotifications N ON N.InternalID = U.PatientID AND N.RecordStatus = 1;
