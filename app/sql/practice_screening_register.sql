-- Every National Cancer Screening Register alert Best Practice holds for an active patient (ADR-263), with the last
-- visit, the next appointment and any open colonoscopy reminder. No parameters.
SELECT
    P.INTERNALID                                             AS patient_id,
    TRIM(P.SURNAME) + ', ' + TRIM(P.FIRSTNAME)               AS patient,
    DATEDIFF(YEAR, P.DOB, GETDATE()) - CASE WHEN MONTH(P.DOB) > MONTH(GETDATE())
        OR (MONTH(P.DOB) = MONTH(GETDATE()) AND DAY(P.DOB) > DAY(GETDATE())) THEN 1 ELSE 0 END AS age,
    N.CategoryText                                           AS category,
    N.DisplayText                                            AS alert,
    S.LastSync                                               AS last_sync,
    LV.VISITDATE                                             AS last_visit,
    LV.USERID                                                AS last_doctor_id,
    TRIM(U.FIRSTNAME) + ' ' + TRIM(U.SURNAME)                AS last_doctor,
    NA.APPOINTMENTDATE                                       AS next_appointment,
    R.REMINDERDUE                                            AS colonoscopy_due
FROM PatientNCSRNotifications N
JOIN PATIENTS P ON P.INTERNALID = N.InternalID AND P.PATIENTSTATUS = 1
OUTER APPLY (SELECT MAX(X.NCSRLastSynchronised) AS LastSync FROM PatientNCSRStatus X WHERE X.InternalID = N.InternalID) S
OUTER APPLY (SELECT TOP 1 V.VISITDATE, V.USERID FROM VISITS V
             WHERE V.INTERNALID = N.InternalID AND V.RECORDSTATUS = 1 ORDER BY V.VISITDATE DESC) LV
LEFT JOIN USERS U ON U.USERID = LV.USERID
OUTER APPLY (SELECT MIN(A.APPOINTMENTDATE) AS APPOINTMENTDATE FROM APPOINTMENTS A
             WHERE A.INTERNALID = N.InternalID AND A.RECORDSTATUS = 1 AND A.APPOINTMENTDATE >= CAST(GETDATE() AS DATE)) NA
OUTER APPLY (SELECT MAX(M.REMINDERDUE) AS REMINDERDUE FROM REMINDERS M
             WHERE M.INTERNALID = N.InternalID AND M.RECORDSTATUS = 1 AND M.REMINDERSTATUS = 1
               AND M.REASONTEXT LIKE '%colonoscopy%') R
WHERE N.RecordStatus = 1 AND ISNULL(N.Hidden, 0) = 0;
