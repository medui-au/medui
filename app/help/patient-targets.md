---
title: Patient targets
area: Patients
roles: [doctor, nurse]
reviewed: 2026-12-15
related: [decisions, practice-protocols, care-plans, patient-record]
---

**Patient Data → Patient Targets** (or **Targets** in Patient Tools) shows a patient's
current targets: blood pressure, LDL cholesterol, HbA1c and the others the practice protocol
covers, plus any individual targets their doctor has set. Nurses can see them; doctors set and
change them. MedUI never sets a target itself and never says whether one has been met.

## Setting and changing targets {#overview}

Each measure shows the patient's current target, who set it and when, with the latest result
from Best Practice beside it for reference. A doctor presses **Change** to choose again.

Where a measure has no target yet, the options come from the practice protocol (Admin →
Practice Protocols). If the protocol has a rule for a condition **coded** in the patient's record,
that option is **preselected** and the reason is shown, for example *Practice protocol v1: IHD
coded*. A rule can also use the latest measurements (BMI 25 or over, aged 70 or over), shown
under *From the latest measurements*. Where a target holds a figure worked out for this patient,
such as the weight at a BMI of 25, you see the patient's own figure, and it is saved as shown. You can:

- keep the preselected option;
- choose another option;
- set an **individual target** for this patient, with an optional reason;
- choose **No target for now**.

**Background** under each option shows the guidelines and the practice's reason for it. Some
options are marked as targets the GP sets: you enter the value.

**Add a measure** brings in measures that aren't preselected for this patient, including
measures that are for individual patients only (such as uACR, urate and waist).

Nothing is saved until you press **Save targets**. Only
new and changed targets are saved. A measure showing a preselected option is saved with it; choose
**No target for now** to leave it unset. If you try to leave the page another way with changes not
saved, the browser asks first. To write a care plan with these targets, see
[Decisions pages](help:decisions.overview).

## My default targets {#my-defaults}

**User Data → My Default Targets** is for doctors whose usual target differs from the practice's. Enter your
own target and a short reason; leave a line empty to use the practice's. Your default is offered to
you on a decisions page for a target the patient doesn't have yet. It changes no patient's
target, and other doctors aren't offered it. If you change it later, patients whose target came
from it are flagged to you at their next plan; their target stands until you change it. Administrators can see every doctor's defaults.

## The protocol and guidelines behind them {#protocol}

**Practice protocol** and **Guidelines** at the top of My Default Targets, Patient Targets and the decisions page open in a
new tab, for anyone signed in to read:

- **Practice protocol**: the version in use: each target option, who it suits, why the practice chose it, the guideline
  section behind it, and the wording a care plan prints;
- **Guidelines**: those that targets in the protocol cite, with a link to each publisher's page. An administrator sees the whole library.

Neither can be changed there. Ask an administrator to change the protocol.

## History {#history}

A target is never overwritten. A change closes the old target and keeps it, so **Earlier
targets** under each measure lists every target that was set, by whom, when, under which
protocol version and why.
