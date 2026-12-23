-- How many active patients Best Practice has checked against the National Cancer Screening Register, the latest check,
-- and how many of those aged 45 to 74 seen in the last 12 months have never been checked (ADR-263). No parameters.
SELECT
    (SELECT COUNT(DISTINCT S.InternalID) FROM PatientNCSRStatus S
     JOIN PATIENTS P ON P.INTERNALID = S.InternalID AND P.PATIENTSTATUS = 1)       AS checked,
    (SELECT MAX(NCSRLastSynchronised) FROM PatientNCSRStatus)                       AS latest,
    (SELECT COUNT(*) FROM PATIENTS P
     WHERE P.PATIENTSTATUS = 1
       AND P.DOB <= DATEADD(YEAR, -45, GETDATE()) AND P.DOB > DATEADD(YEAR, -75, GETDATE())
       AND EXISTS (SELECT 1 FROM VISITS V WHERE V.INTERNALID = P.INTERNALID AND V.RECORDSTATUS = 1
                   AND V.VISITDATE >= DATEADD(MONTH, -12, GETDATE()))
       AND NOT EXISTS (SELECT 1 FROM PatientNCSRStatus S WHERE S.InternalID = P.INTERNALID)) AS never_checked;
