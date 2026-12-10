-- Full Patient File Search (ADR-212): a patient's current progress notes, with the visit's reasons.
-- Confidential visits (VISITS.CONFIDENTIAL = 1) come back without text, to be counted only.
-- VISITS.EXAM is not read: in the practice's BP it holds no words (2001–2009 layout characters only),
-- and the demo data doesn't have it.
-- Param: INTERNALID.
SELECT
    V.VISITID,
    CONVERT(VARCHAR(10), V.VISITDATE, 120)              AS ItemDate,
    COALESCE(TRIM(V.DRNAME), '')                        AS DrName,
    ISNULL(V.CONFIDENTIAL, 0)                           AS Confidential,
    CASE WHEN ISNULL(V.CONFIDENTIAL, 0) = 0 THEN V.HISTORY    END AS History,
    CASE WHEN ISNULL(V.CONFIDENTIAL, 0) = 0 THEN V.VISITNOTES END AS VisitNotes,
    CASE WHEN ISNULL(V.CONFIDENTIAL, 0) = 0 THEN R.Reason     END AS Reason
FROM VISITS V
OUTER APPLY (
    SELECT STRING_AGG(TRIM(VR.REASON), '; ') AS Reason
    FROM VISITREASON VR
    WHERE VR.VISITID = V.VISITID AND VR.RECORDSTATUS = 1
) R
WHERE V.INTERNALID = ?
  AND V.RECORDSTATUS = 1
ORDER BY V.VISITDATE DESC, V.VISITID DESC
