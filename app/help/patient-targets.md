---
title: Patient targets
area: Patients
roles: [doctor, nurse]
reviewed: 2027-01-02
related: [decisions, practice-protocols, care-plans, patient-record]
---

**Patient Data → Patient Targets** (or **Targets** in Patient Tools) shows a patient's
current targets: blood pressure, LDL cholesterol, HbA1c and the others the practice protocol
covers, plus any individual targets their doctor has set. Nurses can see them; doctors set and
change them. MedUI never sets a target itself and never says whether one has been met.

## Setting and changing targets {#overview}

Each measure shows the patient's current target, who set it and when, with the latest result
from Best Practice beside it for reference. A doctor presses **Change** to choose again.

MedUI lists the targets the practice has approved beside the conditions coded in the record.
You choose each one: nothing is chosen for you. An option from the practice protocol (Admin → Practice Protocols)
whose rule fits the record is marked *For this record*, with the reason, for example *Practice protocol v1: IHD coded*.
If more than one fits, each is marked.

Rules read active history items. Four count even when marked inactive in Best Practice, because they still matter after the event: ischaemic heart disease,
stroke or TIA, vascular disease, and a stent, bypass or similar. The reason then says *recorded, inactive*: check that the entry is right before you choose. Badges and a
plan's conditions still use active items only.

A rule can also use BMI 25 or over, aged 70 or over and recorded as a non-drinker, shown
under *Also from the record*. A figure MedUI works out for this patient, such as the weight at a BMI of 25, is shown *for information* and
isn't offered as a target: enter your own if you want one. You can:

- choose an option marked for this record;
- choose another option;
- set an **individual target** for this patient, with an optional reason;
- leave it at **No target for now**.

**Background** under each option shows the guidelines and the practice's reason for it. Some
options are marked as targets the GP sets: you enter the value.

**Add a measure** brings in measures with nothing marked for this patient's record, including
measures that are for individual patients only (such as uACR, urate and waist).

Nothing is saved until you press **Save targets**. Only
new and changed targets are saved. If you try to leave the page another way with changes not
saved, the browser asks first. To write a care plan with these targets, see
[Decisions pages](help:decisions.overview).

## My default targets {#my-defaults}

Three choices lead to a patient's target:

1. **The practice** approves its protocol, with a target for each patient group.
2. **You**, once, in **User Data → My Default Targets**: for each practice target, **Affirm practice's**, or type your own with a short reason and press
   **Save my own**. *Rule and source* shows who it is for and the guideline behind it. A button at the top affirms all those you haven't chosen yet; read them first.
3. **For each patient**, a decisions page fills in what you chose where it fits the record, and you confirm it, change it or set one for that patient.

A target you haven't chosen in step 2 isn't filled in: you choose it for each patient. Nor is it filled in where more than one fits the record.
**Clear** goes back to choosing each time. If the practice later changes a target or who it is for, your choice is flagged and stops being filled in until you
choose again. Nothing here changes a target a patient already has, and other doctors aren't offered your choices. If you change your own target later, patients
whose target came from it are flagged to you at their next plan. Administrators can see every doctor's choices.

*Why this target* on the decisions page shows who made each choice, and when. The Targets page doesn't fill anything in.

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
