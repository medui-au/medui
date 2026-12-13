---
title: Decisions pages
area: Patients
roles: [doctor]
requires_ai: true
reviewed: 2026-12-13
related: [patient-targets, ai-assistant, practice-protocols]
---

Some workflows in the AI Assistant start with a **decisions page**: you enter or affirm what you
decided, and only then does the AI run. The AI only puts what you typed into plain words. It
doesn't choose conditions, targets or referrals, and it isn't shown your targets.

## Completing the page {#overview}

For **GP Chronic Condition Management Plan**, choose the workflow in the AI Assistant
and press **Run**. The page opens and nothing has been sent.

- **Conditions**: those coded in the record are ticked. Untick, tick or add your own.
- **Targets**: a target the patient already has stands until you change it. A **NEW** line shows your
  default, or the practice's. Where the record leads to more than one target, you choose. Mark each
  new target *discuss at this visit* or *discussed already*.
- **The patient's concerns and goals**: type or dictate. This, with the names of the
  conditions, is all the AI is given. Leave it empty and the plan has no AI wording.
- **Standard goals, actions and referrals**: from the practice protocol, printed word for
  word. Untick any line that doesn't apply or differs from what you agreed.
  Referrals start unticked unless they were in the last plan.
- **Vaccines and screening**: nothing here is ticked for you, and only what you tick is printed. None of it is sent to the AI.
  - **Vaccines** are those the patient is eligible for under the National Immunisation Program with no dose recorded within the
    schedule's interval, by the same rules as [the patient page](help:patient-record.nip). The line under each gives the reason.
    *May be government-funded* means the condition may or may not qualify: you decide. Check the Australian Immunisation Register, allergies and medicines yourself.
  - **Screening and checks** come from the practice protocol.

Read the sentence at the bottom, choose whom you discussed the targets with, tick it, and press
**Affirm and write the plan**. MedUI saves the sentence with your name, the date and the time, saves the
patient's targets, and starts the AI. If you change anything after ticking, tick it again.

**Save for later** keeps what you entered without affirming it. **Cancel** discards it. Either way
nothing is run and no target changes.

## The finished plan {#plan}

MedUI prints the targets exactly as you affirmed them, with the latest result beside each one where there is one, and the medicines from the
record. MedUI doesn't compare a result with its target. Results without a target are listed separately with the laboratory's range and flag. The AI's sentences are checked against what you typed. Anything that looks added, left out or unclear is listed
above the plan, in a box that isn't printed. **The sentence itself is still in the plan**: edit or delete it there if it is wrong. The
checks can miss things too, so **read the plan before you print it or send it**.

A practice line that is word for word the same under two conditions is printed once. The later condition
says which heading it is listed under.

**Print** gives portrait pages. **Print, 2 columns** uses landscape A4 and takes fewer pages, with smaller
text, so portrait is easier for anyone who needs larger print. Choose double-sided in the print window.

Agreement, sharing and the copy offered are left as lines to complete with the patient. MedUI doesn't
record consent here.

## What the scribe is told {#scribe}

If your practice has switched it on, the scribe can be told that a care plan was affirmed for the
patient in the 48 hours before the visit, not counting weekends, and which targets you marked to discuss. It is
not given the targets themselves, and is told to record only what was said.
