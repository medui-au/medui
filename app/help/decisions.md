---
title: Decisions pages
area: Patients
roles: [doctor]
requires_ai: true
reviewed: 2027-01-02
related: [patient-targets, ai-assistant, practice-protocols]
---

Some workflows in the AI Assistant start with a **decisions page**: you enter or affirm what you
decided, and only then does the AI run. The AI only puts what you typed into plain words. It
doesn't choose conditions, targets or referrals, and it isn't shown your targets.

## Completing the page {#overview}

There are two care plan workflows, **GPCCMP v1** and **GPCCMP v2**. They lead to a similar plan, so use the one you prefer.
In v1 the AI words what you and the patient agreed, and the practice's standard lines are printed under it. In v2 you tick the
practice's own sentences and the AI writes the text around them ([GPCCMP v2](help:decisions.sentences)).

For **GPCCMP v1**, choose the workflow in the AI Assistant and press **Run**. The page opens and nothing has been sent.

- **Conditions**: those coded in the record are ticked. Untick, tick or add your own.
- **Targets**: a target the patient already has stands until you change it. MedUI lists the targets the practice has approved beside
  the conditions coded in the record. A **NEW** line has the one you affirmed or replaced for all your patients in
  [My default targets](help:patient-targets.my-defaults) filled in where it fits, for you to confirm or change. You choose the others here,
  or *No target*, and the plan waits until you have. Heart disease, stroke or TIA, vascular disease and stents or bypasses bring up their
  targets even when marked inactive in Best Practice, and the reason says so; the condition itself isn't ticked. One chosen in the last plan is filled in too. The weight at a BMI of 25 is shown
  *for information*, not as a target. Mark each new target *discuss at this visit* or *discussed already*.
- **Why this target**, under each target, opens to show who approved, affirmed and chose it, and when, the practice protocol's rule in full,
  what was found in this patient's record, the guideline cited, and the sum behind a weight MedUI worked out. It says so where no guideline is cited, and
  where something in the rule isn't known for this patient. It follows the target you choose, and stays after a target is set. What was
  found is read from the record now, not when the target was set. Check it before you confirm; it isn't printed or sent to the AI.
- **The patient's concerns and goals**: type or dictate. This, with the names of the
  conditions, is all the AI is given. Leave it empty and the plan has no AI wording.
- **Standard goals, actions and referrals**: from the practice protocol, printed word for
  word. Untick any line that doesn't apply or differs from what you agreed.
  Referrals start unticked unless they were in the last plan.
- **Vaccines and screening**: nothing here is ticked for you, and only what you tick is printed. None of it is sent to the AI.
  - **Vaccines** are those the patient is eligible for under the National Immunisation Program with no dose recorded within the
    schedule's interval, by the same rules as [the patient page](help:patient-record.nip). The line under each gives the reason.
    *May be government-funded* means the condition may or may not qualify: you decide. Check the Australian Immunisation Register, allergies and medicines yourself.
    **Select all** ticks every vaccine listed, and **Clear all** unticks them; it doesn't touch the screening list. Check each one still suits the patient before you affirm.
  - **Bowel screening**: a patient with an open colonoscopy reminder, due ahead or in the last year, is offered a line with the month it
    is due, instead of the home bowel test. Where the reminder's date passed more than a year ago, or the record has bowel cancer, colonic
    polyps or an inherited syndrome with no open reminder, neither is offered. A note says why, and you decide with the patient. The note
    isn't printed.
  - **Cancer screening register**: a line says what Best Practice last heard from the register, with the date, or that it hasn't checked the
    patient. After a positive FOBT the home bowel test isn't offered: you decide with the patient. This isn't printed either. The line is
    left out where Best Practice has no register information.
  - **Screening and checks** come from the practice protocol.

Read the sentence at the bottom, choose whom you discussed the targets with, tick it, and press
**Affirm and write the plan**. MedUI saves the sentence with your name, the date and the time, saves the
patient's targets, and starts the AI. If you change anything after ticking, tick it again.

**Save for later** keeps what you entered without affirming it. **Cancel** discards it. Either way
nothing is run and no target changes.

## GPCCMP v2: sentences for the patient's conditions {#sentences}

The **GPCCMP v2** workflow has its own page. Under **Conditions to name in this plan**, those coded in the record are ticked;
untick any you would rather not name. Only names and sentences the practice has approved appear ([how they are approved](help:practice-protocols.wording)). Other coded conditions, which have no care plan name or sentences yet, are listed under them. **Sentences for this plan** then lists the practice's own sentences for those conditions, and they change as you tick
and untick. None is ticked for you unless it was in the last plan. Tick only those that suit this patient: you are responsible for what is printed.

Each ticked sentence is printed exactly as it reads on the page. The AI is shown the ticked sentences, the conditions and what you type under
**The patient's concerns and goals**, and writes only the text around them. Notes about the patient, such as a worry about weight or something they
refused, are meant to be left out of the letter and listed above the plan for you to decide. Read the plan before you give it to the patient.

An administrator edits the sentences and condition names under **Admin → Practice Protocols** ([care plan wording](help:practice-protocols.wording)).

## The finished plan {#plan}

In both workflows, the medicines list can say what each medicine does and what is good to know about it. These are the practice's own words, the
same for every patient, edited under **Admin → Practice Protocols → Medicines**. They print only for medicines an administrator has approved, and the
rest are left blank; if none of the patient's medicines is approved, the two columns are left out. Check they suit this patient.

MedUI prints the targets exactly as you affirmed them, with the latest result beside each one where there is one, and the medicines from the
record. MedUI doesn't compare a result with its target. Results without a target are listed separately with the laboratory's range and flag. The AI's sentences are checked against what you typed. Anything that looks added, left out or unclear is listed
above the plan, in a box that isn't printed. **The sentence itself is still in the plan**: edit or delete it there if it is wrong. The
checks can miss things too, so **read the plan before you print it or send it**.

A practice line that is word for word the same under two conditions is printed once. The later condition
says which heading it is listed under.

**Print** gives portrait pages. **Print, 2 columns** uses landscape A4 and takes fewer pages, with smaller
text, so portrait is easier for anyone who needs larger print. Choose double-sided in the print window.

The plan ends by saying it rests on the practice's protocols and on your belief that the patient understands and agrees with
its goals, and asks them to tell you if something doesn't match. It has no lines to sign. MedUI doesn't record consent:
write the patient's agreement, what may be shared and the copy offered in your consultation notes.

### Adding a block to the plan {#add-to-plan}

**Insert…** above the finished plan adds a block to it, as it does on any draft in the AI assistant. Choose **At the top**, or click in the
plan in **Edit** first and choose **Below the cursor**: the block goes after the paragraph, list or table you clicked in, never into the middle of it.

**Medical history (small print)** is put together from Best Practice, with no AI. It has the emergency contact (or the next of kin if there
isn't one), chart alerts, vitals, current and past conditions with their years and notes, allergies and reactions, social history and family history.

**Chart alerts** are the conditions in the [Disease Profile](help:patient-record.disease-profile), a BMI over 30, and results that meet its
rules where the condition isn't recorded: a latest eGFR below 59, or an HbA1c of 6.5% or more in an adult's last 3. Those are printed as results, with
*not recorded* beside them. They aren't a diagnosis: talk to the patient about them before they read it here.

**Vitals** are the latest weight, height, BMI, blood pressure and eGFR on one line, as beside the patient's record. The figure in brackets
after the BMI is how far the weight is above a BMI of 25, or below a BMI of 20. Delete it if it won't help the patient.

The notes beside a condition were often written for clinicians, and the block can hold things the patient may not want others to see.
**Read it, and delete anything that shouldn't be there.** A line down the side marks the block on screen and isn't printed.

The **Remove** button takes the whole block out again. A block isn't kept if you run the plan again.

## What the scribe is told {#scribe}

If your practice has switched it on, the scribe can be told that a care plan was affirmed for the
patient in the 48 hours before the visit, not counting weekends, and which targets you marked to discuss. It is
not given the targets themselves, and is told to record only what was said.
