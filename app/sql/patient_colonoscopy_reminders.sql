-- The patient's open reminders, for the colonoscopy program (ADR-262, app/services/colonoscopy.py), which picks out
-- the colonoscopies. Open: not deleted and not completed. One already sent still counts: the patient is on the program.
-- Parameter: patient_id.
SELECT TRIM(REASONTEXT) AS REASONTEXT, REMINDERDUE
FROM REMINDERS
WHERE INTERNALID = ? AND RECORDSTATUS = 1 AND REMINDERSTATUS = 1;
