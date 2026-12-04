-- The document store (ADR-193): the patients booked on one day, for the overnight prefill.
-- Param: the date (yyyy-MM-dd). INTERNALID only: no names or times.
SELECT DISTINCT APPOINTMENTS.INTERNALID
FROM APPOINTMENTS
WHERE CAST(APPOINTMENTS.APPOINTMENTDATE AS DATE) = CAST(? AS DATE)
  AND APPOINTMENTS.RECORDSTATUS = 1
  AND APPOINTMENTS.INTERNALID > 0
