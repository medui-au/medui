---
title: Cancer screening alerts
area: Patients
roles: [nurse, doctor, admin]
reviewed: 2026-12-23
related: [patient-record, decisions]
---

**Doctor Data → Cancer Screening Alerts** lists the National Cancer Screening Register alerts that Best Practice holds for the
practice's active patients: a positive FOBT, a cervical test that needs follow up, and screening the register calls *overdue*.

## Where it comes from {#overview}

Best Practice checks patients against the register and keeps the answer. MedUI reads that copy. It doesn't contact the
register, and can't start a check or clear an alert: do that in Best Practice.

- **Action needed** comes first: a positive FOBT, *follow up required*, and any wording MedUI doesn't recognise.
- **Overdue for screening** is closed until you open it.
- **Checked** is the date Best Practice last checked that patient. An alert may have been dealt with since.
- **Colonoscopy reminder** shows whether the patient has an open colonoscopy reminder in Best Practice. The register may
  not know about a colonoscopy program, and can call such a patient overdue. A referral or letter isn't looked for.

**A patient who isn't listed may not be up to date.** Best Practice may never have checked them; the page gives the number.
An alert hidden in Best Practice isn't listed here; the care plan page says that the patient has one.

The patient's name opens their record in a new tab. The list is worked out when the page opens; it isn't stored.

## If there is no information {#absent}

If Best Practice holds no register information that MedUI can read, the page says so. The practice may not use the register through
Best Practice, or have an older version. Patient pages and care plans then don't mention the register, and nothing
else changes.
