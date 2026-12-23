---
title: Patient record
area: Patients
roles: [doctor, nurse]
reviewed: 2026-12-23
related: [results-outside-range, setup]
---

The patient record screen brings together what Best Practice holds about a patient. MedUI
reads it from Best Practice and doesn't change it.

## Document context {#document-context}

When the practice has turned on MedUI's document store, a short line under **Patient Tools**
says whether this patient's documents have been read, so that AI requests can use their full
text: letters, discharge summaries and reports, not only their titles.

- **Reading documents 3 of 9**, with a small spinner: MedUI is reading the patient's documents
  from the last 12 months (scanned documents, filed or inbox reports, and the practice's own
  letters sent about the patient, such as referrals). It reads documents one
  at a time in the background, so this can take a minute or two the first time. You can keep
  working.
- **✓ Document context ready**: every document MedUI reads for this patient has been read. MedUI keeps
  what it has read, so a patient opened before shows this at once, as do patients on the day's
  appointment book when the practice has MedUI read it in advance.
- **(2 documents unreadable)**: some documents gave no usable text (a poor scan, for example),
  were too large, or could not be read after several tries. Requests go ahead without them;
  open them in the viewer to read them yourself.
- **Document reading paused: OCR unavailable**: the service that reads scanned documents is not
  answering. MedUI tries again by itself.
- **No documents**: the patient has none MedUI reads.

Some documents are never read: routine blood pathology (histology and cytology are kept), ECG
printouts, script requests, the practice's own care plans and similar items the practice has
chosen to leave out. Every letter the practice sends is read, except letters marked
confidential in Best Practice; the newest come first, and the Letters sent block's size limit
decides how many go in. From a sent letter only the doctor's part goes to the AI: from "Dear …"
or "Re: …" to the signature, without the letterhead, the health summary the letter template adds
or anything pasted after the signature (Best Practice's own records carry those). A Patient Health
Summary printout is listed by date only. The whole letter stays in Best Practice and in the store. Opening a document in the viewer moves it to the front of the queue. Some older scans, mostly from the early 2000s, are kept by Best Practice one page at a time; the viewer shows them, and MedUI reads them, as one document with every page. Once a
document has been read, **[TXT]** loads its text straight away instead of reading it again; a
document read by [TXT] first is kept, so the next time is quick too. **[SUM]** shows the
document's stored summary when it has one: the summary the local model made when the document
was read, then the medicines, diagnoses, procedures and other items it states, each one found in
the document's text. Nothing is sent to an AI. **Run the full AI summary** runs the practice's
[SUM] workflow instead, as it does for a document with no stored summary.

If you start a care plan, handover or other AI request before the tick, it uses what has been
read so far, and says which documents were not yet included. What the documents say stays for
you to check against the originals in Best Practice.

The text MedUI reads is kept encrypted in MedUI's own database. It is sent to a cloud AI service
only with identifying details removed, as for any other request.

## Copy the history {#copy-history}

In the patient column, the copy icon at the right of the funding badges (707, 965 or 967) copies the
patient's medical history as plain text, one line for each category. It holds what the **Insert…**
menu on the AI assistant's draft adds: emergency contact or next of kin, chart alerts, vitals, current and past conditions
with their notes, allergies and reactions, and social and family history.

- **MedUI reads Best Practice when you click**, so what was recorded a moment ago is in it. Nothing
  is kept.
- **A green tick** means it is on the clipboard. Paste it into a letter, an email or a Best
  Practice note: it comes in as plain lines, with no formatting, ready to edit.
- **The icon turns red** if Best Practice couldn't be read, or the browser didn't allow the copy.
  Point at it to see why, then try again.
- The block begins "Your medical history in brief", because it was written for the patient's copy
  of a care plan. Change the heading after pasting if the reader is someone else.
- It holds names and phone numbers. You decide where it goes and check it before it is sent.

## Timeline links [TL] {#timeline}

A past history item that belongs to one of the practice's **search presets** shows a small
**[TL]** link, such as a myocardial infarction or atrial fibrillation for **Heart history**. Its
tooltip names the preset. Clicking it opens the AI assistant in a new tab, in its simple view,
with the preset's search filled in, and runs the **Timeline** workflow at once: a dated list of
what is recorded about the topic, found by a word search of the whole file (see
[Searched Context](help:ai-assistant.searched-context)). It is redacted, and a cloud request is
checked before it is sent, like any other request.

- The search finds words, not meaning: an event worded differently can be missed, and the budget
  leaves out the lower matches. The timeline ends by saying what wasn't searched. You check the
  record, and review and edit the draft before filing it, as with any draft.
- You can change the search or the words in the box and run again; nothing is saved to the preset.
- Only coded history items get a link: an item typed as free text has no item code. **Patient
  Data → Quick AI Reports** lists the presets too ("⚡ Heart history (timeline)"), for any patient.
- [TL] links appear only for users who can use AI, and only once the practice has made the
  **Timeline** workflow active. It comes with MedUI as a draft with no model: an administrator sets
  its model and activates it in the Pipeline Designer.

**The presets (administrators):** **Admin → Mapping Tables → search_presets**, one row per topic.
`label` names it; `conditions` (from condition_codes, comma-separated) and `item_codes` (Best
Practice past-history codes) choose the items that get the link; `search_terms` are the words, as
typed on File Search (up to 20 terms). `any_terms` and `synonyms` are as on File Search (blank
means yes); `style` (passages or whole) and `budget` (5000, 10000 or 20000) are blank for the
workflow's own; `workflow` names a Timeline workflow, blank for the first; `menu` also lists the
preset under Quick AI Reports, and a row with no conditions and no codes is always listed there;
`active` blank or ticked uses the row. The table starts with one row, Heart history. Changes show
within five minutes.

## Disease Profile {#disease-profile}

The **Disease Profile** panel, at the bottom of the left-hand column, shows badges for
conditions **recorded** in the patient's past history, from Best Practice's coded items
(active items only, including a coded *Reason for visit* that Best Practice copied to past history): diabetes (type 1, type 2 or unspecified; not borderline or gestational), IHD, hypertension, atrial fibrillation, stroke, CKD,
vasculopathy, COVID-19, a pacemaker, familial hypercholesterolaemia and revascularisation (CABG,
coronary angioplasty or stent, carotid endarterectomy, iliac stent). A BMI over 30 is shown with the weight and its date.

Which Best Practice item codes count as each condition is the practice's list: **Admin →
Mapping Tables → condition_codes**, one row per condition and code (diabetes, ckd, ihd and so
on, conditions that affect how results read, such as iron_deficiency, and the
[population chart](#population-chart)'s filters). Delete a row to stop a code counting,
add one to make it count; changes show within five minutes. It starts with the codes MedUI has
always used. Two columns name each code, for reading only; MedUI fills them in where they are
blank and never uses them to decide anything:

- **bp_item**: Best Practice's own dictionary name(s) for the code, synonyms separated by " / ".
  It needs read access to BP's BPSDrugs database; without it the column stays blank.
- **practice_item**: the wording most often recorded for the code in this practice's past
  history. Wording used by fewer than 3 entries is never used, so one patient's own text can't
  become a name. Codes nobody at the practice has used stay blank.

**Colonoscopy program.** A badge shows a patient with an open colonoscopy reminder in Best Practice: *Colonoscopy due
Mar 2027*, or *Colonoscopy was due Jun 2026* for up to a year after the due date. After a year the badge is outlined and
reads *Colonoscopy reminder lapsed*, and MedUI no longer counts the patient as on a program. Point to the badge for the reason in the
record: past bowel cancer, past colonic polyps, an inherited bowel cancer syndrome, inflammatory bowel disease, or bowel cancer in a
parent, sibling or child. Past history counts here whether active or inactive, by code (*colon_ca_polyps*, *colon_cancer*,
*colon_genetic* and *ibd* in condition_codes) or by wording. Other relatives, and an entry such as "family history colon cancer" that
doesn't say who, aren't counted. No badge doesn't mean the patient isn't on a program: a specialist may send the
recalls. The AI is told the same, with month and year only, in the Demographics block.

**Cancer screening register.** Where Best Practice has checked the patient against the National Cancer Screening Register, its alerts
show as badges: red for a positive FOBT or *follow up required*, amber where the register says *overdue*, with the date of the check (*NCSR 23 Dec 2026*).
A red one also puts a red triangle beside the mobile number at the top of the patient's card, on every page that has the card (point to it for the
detail), and is listed first in **Actions**, there and in the AI's Actions block. It has no due date, and it goes when Best Practice next checks the register and the alert is gone: marking an action done in Best Practice doesn't clear it. For
a cervical test the register says only *Follow up action required*, not the result. MedUI
shows what Best Practice last stored, which may have changed since. A bowel alert the register calls *overdue* is only outlined for a patient on a
colonoscopy program, as the register may not know about it. No badge doesn't mean the patient is up to date: they may not have
been checked. The AI is told the alerts, or that the patient wasn't checked, with the month and year of the check. The whole
practice's alerts are in [Cancer screening alerts](help:screening-register.overview).

Recorded CKD shows the stage only if one was recorded, the year it was recorded, and the
latest eGFR: *CKD stage 3B (recorded 2021) · eGFR 24, Mar 2026*. A recorded stage can fall
out of date as the eGFR changes; the two side by side let you see whether the record needs
updating. A recorded stage 1 or 2 (kidney damage with a normal eGFR) correctly sits beside an
eGFR over 60.

**Results badges.** Two badges describe results, not a recorded diagnosis. They are on for every
user until you untick them in **My settings → Patient record**; your choice applies only to you, on
the patients you view. Each tick box is worded as the rule itself,
and the badge appears only when the patient meets it:

- **HbA1c**, for adults where diabetes isn't coded: *the highest of the last 3 HbA1c results is
  6.5% (48 mmol/mol) or more*. The badge shows those 3 results with their dates, in %,
  for example *HbA1c 6.1% (Jan 2026) · 6.8% (Jun 2026) · 6.4% (Oct 2026)*. A result the
  laboratory reported in mmol/mol is converted to % for the badge with the IFCC–NGSP master
  equation (% = 0.09148 × mmol/mol + 2.152, to one decimal), and the tooltip gives the
  laboratory's own mmol/mol value beside it. A sample reported in both units counts once; a result
  that can't be read is skipped, so the 3 are the last 3 readable ones. Each result is compared
  with the threshold in its own unit. 6.5% (48 mmol/mol) is the diagnostic threshold in the RACGP handbook and the
  Australian Diabetes Society's 2015 statement, which ask for confirmation on a different day.
- **eGFR**, where CKD isn't coded: *the last eGFR is below 59*. The badge shows that result and
  its date, for example *eGFR 54 (Oct 2026)*. Laboratories report whole numbers, so a result of
  exactly 59 doesn't show the badge, although KDIGO's category G3a (below 60) includes 59. Values
  are read as the laboratory wrote them: *>90* is not below 59, and a value that can't be placed
  either side of 59 shows no badge.

Where the record has a condition that affects how HbA1c reads, the HbA1c badge is still shown,
and its tooltip says which way the condition pushes HbA1c, with the relevant latest results:
- **may raise it** (the result may overstate glucose): iron deficiency (with ferritin and
  haemoglobin), B12 or folate deficiency (B12, folate, haemoglobin), asplenia;
- **may lower it** (glucose may be higher than the result suggests): haemolysis, pregnancy
  recorded near the time of the results;
- **either way**: a haemoglobin variant (depends on the laboratory's method), advanced CKD
  (recorded, or a latest eGFR below 30).

What each condition means here, its wording, its source and the results shown with it are the
practice's list: **Admin → Mapping Tables → influences** (situation *hba1c_interpretation*).
Transfusions and iron infusions are rarely recorded, so the tooltip mentions them.

Recorded diabetes shows its type (if recorded), the year and the latest HbA1c. Both diabetes
tooltips list the Australian HbA1c targets for reference, and both CKD tooltips the KDIGO 2024
categories (eGFR G1–G5, urine albumin/creatinine A1–A3); MedUI doesn't compare them with the
patient's results or pick out a category.

The **Criterion review** page (Doctor Data) uses the published criteria instead: two HbA1c
results of 6.5% or more on different days, and eGFR below 60 for more than 3 months. So a
patient can be on that list without a badge, or the other way round.

What you stay responsible for: a badge is a fixed rule applied to the results; it doesn't
diagnose diabetes or CKD, MedUI doesn't stage CKD, and the eGFR badge doesn't use urine albumin.
Whether the patient has diabetes or CKD, and recording it, is your decision.

## Charts {#charts}

**Patient Charts** draws each curated test over time: glucose, cholesterol (total, HDL, LDL),
eGFR, urine albumin, HbA1c, TSH, PSA, ferritin, FIB-4, weight and blood pressure.

- The shaded band is the **laboratory's range**, from the most recent result that has one;
  the caption says which result. A laboratory's range can change over time (for PSA, with
  age), so earlier results may have been reported against a different range.
- Points above or below the band are labelled *Above range* and *Below range*. MedUI doesn't
  draw targets on the charts. A patient's own targets, set by their doctor, are on **Patient Data →
  Patient Targets** (see [Patient targets](help:patient-targets.overview)).
- Tests the laboratory reports without a range (FIB-4, which MedUI calculates from the
  results; weight; blood pressure) have no band.
- **FIB-4** is calculated by MedUI, not reported by the laboratory: (age × AST) / (platelets ×
  √ALT) (Sterling et al., Hepatology 2006), from AST and ALT on the same day and the platelet
  count nearest to that day (within 30 days), with the age on that day. The chart's caption says
  so; hover over a point to see the age, AST, ALT and platelets it came from. MedUI shows no
  cut-off or flag for it, and AI workflows receive it labelled as calculated, with the same
  inputs and formula. The weight caption gives the BMI and the
  weights that correspond to BMI 20 to 25 for the recorded height.
- **BMI** is worked out from the latest weight and the latest height, even when they were
  measured on different days (Best Practice's own BMI needs both on the same day). A height
  measured before 18 is not used for a patient who is now 18 or older: the weight and height
  are still shown, without a BMI, until a height is recorded again.
- Weight is shown as recorded, to one decimal place (it was rounded to whole kilograms
  before MedUI 0.38.4, BMI included).
- The eGFR caption lists the KDIGO categories for reference.
- **Print** (or the browser's Print, Ctrl+P) prints the charts in black and white, under one
  line with the patient's name, date of birth and the date printed.

What you stay responsible for: reading the results against the patient's circumstances,
including any target that applies to them.

## Population chart {#population-chart}

**Charts → Patient Scatter** in the top menu draws one point per patient. Its
**Conditions** filters (diabetic, atrial fibrillation, hypertension, sleep apnoea,
osteoarthritis of weight-bearing joints, depression or anxiety) use the same condition list and
the same rule as the Disease Profile: active past history items, coded. So a patient with the
badge is also in the chart's filter. Sleep apnoea, osteoarthritis of weight-bearing joints and
depression or anxiety have no badge; their codes are rows *osa*, *wboa* and
*depression_anxiety* in condition_codes. A condition with no rows at all uses MedUI's
built-in codes. Height and weight measured before 18 aren't used.

- **Sliders.** A slider left at its full range filters nothing. Once you move it, only patients
  with a value inside the range count, so narrowing BMI leaves out patients with no BMI.
- **Who is plotted.** A patient is drawn only if they have a value for both axes. The count
  above the chart says how many are plotted of those matching the filters, and how many have
  no value for each axis (*1,240 plotted of 5,300 matching the filters · 3,900 have no BMI*).
- **Show patients with no value** draws them in grey strips: along the bottom for those with no
  value on the vertical axis (at their place on the horizontal one), and down the left side for
  the reverse. Their height within a strip means nothing; it only spreads them out. Patients
  with neither value are counted in the corner and are in the list.
- **Ages** are exact, to one decimal, so patients of the same age in years don't sit on top of
  one another.
- **The list** below the chart shows the patients matching the filters, or only those with no
  value for an axis, with the two axis values and their next appointment. It, and its **CSV**
  and **Markdown** downloads, are available for 500 patients or fewer: narrow the filters (sex,
  age, conditions) for a larger group. Each download is recorded in Application Usage
  (*patient_list.export*). A download holds patients' names: keep it within the practice and
  delete it when you're done.

What you stay responsible for: the chart shows what is recorded, coded and active; a patient
whose condition is recorded only as free text, or as inactive, isn't in the filter.

## Vaccine eligibility (NIP) {#nip}

For patients aged 50 and over (and Aboriginal and Torres Strait Islander people for influenza),
MedUI works out funded eligibility under the National Immunisation Program for influenza,
COVID-19, pneumococcal, shingles (Shingrix) and RSV, from age, Aboriginal and Torres Strait
Islander status (as recorded; *not recorded* counts as no), the condition codes in
Admin → Mapping Tables (nip_condition_codes), and the doses recorded at this practice. Medicines
aren't read.

- **Pneumococcal, shingles and COVID-19 below the age groups:** an *active* Past History item whose code is
  in the table's **eligible** list (a condition the Australian Immunisation Handbook's funding table
  lists without conditions, such as a haematological malignancy) shows as funded. A code in the
  **possibly eligible** list (an edge case, or a condition funded only at a stage, within a time or
  on a listed immunosuppressive therapy) shows as *possibly eligible, the doctor decides*. Inactive
  items don't count. Each condition-based result says to confirm eligibility against the NIP
  schedule. The table has one row per vaccine; an administrator can add or move codes there.

- **COVID-19** follows the NIP criteria (health.gov.au): free for adults 75+ (two doses a year,
  about 6 months apart); 65–74 and Aboriginal and Torres Strait Islander adults 50–74 (one a year,
  and the schedule allows a second in the year with a medical risk condition); and adults 18–64
  with severe immunocompromise (one a year, and a second in the year allowed). Severe
  immunocompromise comes from the table's COVID-19 row: its starting list holds conditions that are
  severe only during or soon after treatment (blood cancers, transplants, chemotherapy), so they show
  as *possibly eligible, the doctor decides*. Autoimmune conditions aren't on it. A Medicare card or eligibility is needed.
  Adults 18–64 without severe immunocompromise aren't funded: the schedule lists a dose each year
  as an option. Under 18, the Australian Immunisation Handbook has the recommendations.
- **RSV and Capvaxive** are single doses in the program: once one is recorded, however long ago, MedUI doesn't
  list that vaccine again. The Australian Immunisation Handbook has the few people who need more.
- Beside Immunisations, a small grey line, **"NIP-funded for this age or risk group; no dose
  recorded within the schedule's interval: …"**, names those vaccines, each with the last dose
  recorded here (or *none recorded*); a condition-based result says *possibly eligible, the doctor
  decides* where it is one. Hover over it for the schedule it follows (the 2026 NIP
  schedule, from 1 July 2026, with COVID-19 as updated 1 October 2026) and its source
  (health.gov.au). It states the schedule and the record; it isn't a reminder.
- The **Vaccine Eligibility (NIP)** data block (for AI workflows) gives, per vaccine, the basis, the
  last recorded dose, a note stating what the schedule says and what is recorded, and the
  schedule's version and source. The notes don't advise the patient.

What you stay responsible for: vaccines given elsewhere may not be recorded here (check the
Australian Immunisation Register), and a condition counts only if it meets the NIP criteria: you
confirm eligibility against the schedule, and decide the *possibly eligible* ones.

## Results Rollup {#results-rollup}

**Patient Data → Results Rollup** gathers the full text of the patient's pathology and
radiology reports and copies it to the clipboard, for pasting into a letter or referral. A
best-guess batch is ticked when it opens; tick or untick any report, or use **Deselect all**
to start from none. **Copy to Clipboard** puts the selected reports' text on the clipboard;
a ✓ shows when it is there. Check what you paste.

## Medicine names (administrators) {#medicine-names}

An administrator sees a button beside each current medication that has no generic name
mapped yet, and a ✓ beside one that has. The button opens a small form: the Best Practice
product name, its **generic name** and an optional **ATC code**. **Approve** saves the
mapping, which MedUI then uses for that product wherever it lists medicines by generic name.
**Skip** closes the form without saving.

The form is filled for you where MedUI can: from MedUI's starter list when the product is on
it (the form says so), otherwise from the PBS public listing. Either way it is a suggestion:
check the generic name and code against the product before approving. A medicine already
mapped from MedUI's starter list is in use straight away; its form says so. Correct it there if
it's wrong; **Approve** records that an administrator has checked it.
