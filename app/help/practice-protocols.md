---
title: Practice protocols
area: Administration
roles: [admin]
reviewed: 2026-12-27
related: [care-plans, patient-record, patient-targets]
---

**Admin → Practice Protocols** holds the practice's own protocol for GP Chronic Condition
Management Plans: the target options for each measure, the guidelines behind them, the wording
for each condition, and the prevention lines. It is the practice's content, not MedUI's. MedUI lists the targets the practice has approved beside the conditions coded in the record,
and the doctor chooses each one. When a version is approved, ask each doctor to open **User Data → My Default Targets** and affirm its targets, or put their
own in place ([how that works](help:patient-targets.my-defaults)). Until they do, each new target waits for them to choose on every plan.

## What the screen shows {#overview}

Anyone who sees the Admin menu can read every version. Doctors and nurses can read the version in use and the
guidelines from [the targets pages](help:patient-targets.protocol). Only an administrator can change a
draft, approve it, or edit the guideline library.

- **Measures and targets**: one card per measure (blood pressure, LDL cholesterol, HbA1c and so
  on), each with its options. An option has its label, the patient group it suits, the wording a
  plan uses, why the practice chose it, the guidelines it cites (section and a short quote), and
  its **rule**: whose record it is listed for. Measures marked *Individual patients only* (such as uACR, urate and
  waist) aren't part of the GPCCMP protocol: a GP sets them for one patient, and none of their
  options has a rule. **Edit measure → Part of** moves a measure into the protocol or out of it.
- **Condition modules**: the practice's wording for each condition (goals, measures, monitoring,
  standard services, patient information, safety-netting and "For the GP" reference text). No
  targets here, and no named medicines or doses in patient text.
- **Prevention lines**: screening and prevention wording that MedUI works out from recorded age,
  sex, coded history and smoking. The AI never decides which lines apply.
- **Guidelines**: the library, shared with care-plan recipes.
- **Result tokens**: which record value or laboratory codes each result comes from (below).
- **Versions**: the version in use, the draft, and earlier versions.
- **Condition names**, **Phrases** and **Medicines**: [the care plan wording](#wording), approved row by row.

Each measure also shows the **result token** its latest value comes from. An administrator can relink it with **Edit measure**. Only tokens
that measure the same thing are offered:
- blood pressure, alcohol and weight take their own record value;
- LDL cholesterol, total cholesterol, HbA1c, urate and urine ACR take only tokens whose LOINC codes are all known for
  that test, in the same unit;
- a measure with no known codes takes no token.

**Total cholesterol** has no target from a guideline. The starter protocol has a practice choice for it; the wizard has none. To set one, start a draft, add an option to its card with a rule,
and approve the draft. Once a doctor chooses it for a patient, care plans show the result beside that target, without
the laboratory's range. Its token must not hold codes for cholesterol in other body fluids (such as 29765-5), or the
link is flagged and no result is shown.

A link that no longer matches is flagged, and its latest value isn't shown to GPs. Measures aren't
versioned, and changing one never changes a patient's target.

## Result tokens {#tokens}

A token tells MedUI where a result comes from, so a care plan can show the latest one beside its target.
Tokens aren't part of a protocol version: a change applies at once. Only an administrator can change them.

- **Record tokens** are filled from the patient's record as recorded: `bp` (the latest reading,
  systolic and diastolic together), `weight`, `height`, `bmi` (from the latest weight and height),
  `weight_excess` (kg above the weight for BMI 25, or below BMI 20), `weight_bmi25` (the weight that gives
  a BMI of 25 at the latest height, in whole kg, dated by that height; these and `bmi` are left out for an adult whose latest height was measured before 18), `age`, `sex`, `alcohol` and
  `smoking` (from social history). `fib4` is the latest FIB-4, calculated by MedUI from age, AST, ALT and platelets as in
  the Pathology data block; its date is the day of the AST and ALT. It isn't a laboratory result, and MedUI shows no cut-off. Administrators can relabel them, set an age after which a
  reading is shown as older, or turn one off.
- **Result tokens** (administrators) name a result and the LOINC codes that match it in Best
  Practice, with the expected unit and an age after which a value is shown as older. A code used
  in two tokens is flagged, since one result would fill both. **Pick…** lists
  every code in the practice's results from the last 5 years, with the names and units laboratories
  used; type to filter, and **Add** a code. If Expected unit is empty, it takes that code's main unit;
  change it if needed. Codes reported under a name and unit shared with one
  already in the token are marked *same name and unit*: they may be the same test, and you decide.
  A result with no unit recorded isn't treated as a different unit.

MedUI starts with eight result tokens: `ldl_c`, `cholesterol_total`, `non_hdl_c`, `hba1c_ngsp`, `uacr`, `egfr`,
`urate` and `ferritin`. **Check them against your own laboratories with Pick…** before relying on them. A laboratory may send a
code that isn't in the token: its results are then missed, and an older result can appear as the latest.
Installing, upgrading or running the wizard adds only missing tokens. It never changes one you have set up, and skips any whose codes
another of your tokens already uses. To stop using a token, untick **Active**.

## Care plan wording {#wording}

Three tabs hold the practice's own words for care plans written from sentences. They aren't part of a protocol version:
each row is approved on its own, and a change applies to the next plan. Plans already made keep the wording they had.

- **Condition names**: how a plan names a condition to the patient ("a history of stroke"), and the Best Practice codes that mean it.
  A code belongs to one name. The goals and monitoring for a condition are under **Condition modules**.
- **Phrases**: finished sentences offered to the doctor when one of their conditions is coded. The doctor ticks those that suit the
  patient, and they are printed word for word. `{conditions}` and `{your conditions}` are filled with the patient's own.
- **Medicines**: what a medicine does and what is good to know, printed in both GPCCMP v1 and v2. Every patient on it gets the same words, so they must hold
  whatever it was prescribed for. A product is matched by your approved brand-to-generic mapping, or by a name in the row.

**Only approved rows are used.** Starter rows arrive waiting for approval, and much of their wording was drafted by AI: read each one, check it
against your own references, and change what you want before you approve it. The practice is responsible for the wording it approves.

An administrator can **Approve**, **Unapprove**, **Edit**, **Add** and **Remove** rows. **Approve all shown** approves the rows your search and
filter leave on the page. An edit saved without approving isn't used until it is approved. If someone else has changed a row since you opened the
page, nothing is saved and you are asked to reload. A condition name that a phrase uses can't be removed: unapprove it, or take it off the phrase first.

Names show how many active patients have each code, added up, so someone with two of them counts twice. Medicines show how many entries they have on active
patients' current lists. Both start with the most used. Below the table are the common codes or medicines with no row yet,
and **Changes**: who changed what, when, and the old wording. Changes made in **Mapping Tables** aren't recorded there.

## Rules {#rules}

A rule says whose record an option is listed for, using the Disease Profile's coded
conditions (for example `isDiabetes`, `isIHD`, `isCVA`, `isVasculopathy`, `isRevascularisation`,
`isCKDRecorded`, `isFH`, `isHT`). It is written as a short JSON object:

- `{"any": ["isIHD", "isCVA"]}`: at least one is coded;
- `{"all": [...]}`: all are coded; `{"none": [...]}`: none is coded (parts combine);
- `{"always": true}`: the fallback for everyone else.

**When two rules fit.** The fallback is used only when no other option of that measure fits. If two others fit, both are
listed: the decisions page says *More than one target matches the record: choose one*. To give one group the stricter target,
leave its conditions out of the other rule with `none`, as in [the example](help:practice-protocols.example).

Four flags come from elsewhere in the record, not coded conditions: `isBMI25plus` (BMI 25 or over,
from the latest weight and adult height, for people 18 and over only; a weight older than the BMI
token allows doesn't count),
`isAge70plus`, `isNonDrinker` (alcohol status recorded as Nil in Best Practice, with no drinks entered; a patient
with no alcohol status recorded isn't counted), and `isATSI` (recorded in Best Practice as Aboriginal, Torres Strait
Islander, or both). Many patients may have nothing recorded for this, and `isATSI` is then off, so check that it is
recorded. MedUI doesn't give the AI this flag. For example, `{"all": ["isBMI25plus"], "none": ["isAge70plus"]}` lists an
option for people with a BMI of 25 or over who are under 70. With no weight or height recorded,
the option isn't listed.

An option's label can hold a result token in braces, such as
`{weight_bmi25} kg or less (the weight at a BMI of 25)`. MedUI works out the patient's own figure and shows it
beside the measure *for information*. It isn't offered as a target: the GP enters their own. A target set from such a
label before this change stands as it is.

The order number only sets the order of the list (lowest first). An option with no rule can still be chosen from the list. Which Best Practice
codes count as each condition is **Admin → Mapping Tables → condition_codes**.

A rule never chooses a target. The GP chooses every one, and MedUI records whether it was one listed for the record,
another of the practice's, or their own.

## Example: three levels of target {#example}

This shows how groups and rules fit together. It is an illustration, not a recommended protocol: your practice
decides its own groups and targets. The wizard writes rules like these for you from your answers.

**LDL cholesterol**, with three options:

| Patient group | Example target | Order | Rule |
|---|---|---|---|
| Established vascular disease | < 1.4 mmol/L | 10 | `{"any": ["isIHD", "isCVA", "isVasculopathy", "isRevascularisation"]}` |
| Diabetes, CKD or familial hypercholesterolaemia, without vascular disease | < 2.0 mmol/L | 20 | `{"any": ["isDiabetes", "isCKDRecorded", "isFH"], "none": ["isIHD", "isCVA", "isVasculopathy", "isRevascularisation"]}` |
| Everyone else | GP sets individually | 90 | `{"always": true}` |

What three invented patients would be offered:

- **Coded ischaemic heart disease and diabetes**: < 1.4 mmol/L. The second rule leaves out anyone with vascular disease, so
  only one target fits. Without its `none` part both would fit, and the doctor would have to choose each time.
- **Coded diabetes only**: < 2.0 mmol/L.
- **Neither coded**: the fallback, so the GP sets a target or none.

The doctor can always choose a different target for the patient. After approving a protocol, open the decisions page for a few patients you
know, one from each group, and check each is offered what you expect.

## The starter protocol {#starter}

A new MedUI has a protocol waiting as **draft version 1**: targets published in Australian guidelines, with their sources, for your practice to
accept, change or leave out. Six other targets are one general practice's own choices, and are marked. It also has example wording for 16 conditions and
10 prevention lines. An upgrade adds it too, but only where the practice has never had a protocol.
**No care plan uses any of it until your practice approves it.** The protocol is then your practice's own.

An administrator, with the practice's clinical lead, goes through it on the **Measures and targets**, **Condition modules** and
**Prevention lines** tabs:

1. Read each section and check it against the guidelines it cites. A target's **Why** says where it comes from.
2. Change what your practice wants (**Edit option**, **Edit module**, **Edit line**), or remove an option.
3. Choose **Read and accepted**. MedUI records who and when, and goes to the next section waiting. **Undo** takes it back.
4. When none is waiting, approve the version on the **Versions** tab ([Drafts and approval](#versions)).

- **Practice choice** marks a target that no guideline cited sets for that whole group, such as total cholesterol below 4.0 mmol/L or the weight at a
  BMI of 25. Each one has two buttons: **Accept this choice** and **Leave out**. One left out is listed under its measure, and **Put back** returns it as
  it came. A target you add with no guideline is marked the same way: remove it with **Edit option**.
- **Leaving a target out can change who gets the others.** Without the lower blood pressure target for higher-risk patients, for example, they are offered the one for
  everyone else. Read the rest of that measure before you accept it.
- **A section you change waits again**, even if it was accepted before, so what is approved is what was read.
- The work can be spread over days and shared between administrators.
- Condition names, phrases and medicines are separate: approve them on [their own tabs](#wording).

To choose each target yourself from nothing instead, discard the draft on the **Versions** tab and use [the wizard](#wizard). **Load the starter
protocol**, on the same tab, brings it back as it came, without your changes. An upgrade never adds it twice.

## Setting up with the wizard {#wizard}

Instead of [the starter protocol](#starter), a practice can build its own with **Set up with the wizard** (on the
empty screen, or under Versions). Discard the draft first if there is one. The wizard asks one question at a time:

1. **Practice targets**: for each measure, use it or leave it out. If you use it, choose the target
   for each patient group (for example, LDL cholesterol for people with established coronary
   disease, for people with diabetes, CKD or familial hypercholesterolaemia, and for everyone else).
   Each choice shows the Australian guidelines it rests on, with the section and a short quote.
   **GP sets individually** means the practice sets no target for that group.
   Alcohol has its own question for people recorded as non-drinkers. Total cholesterol has no question, as
   the national guideline sets no target: add an option yourself if the practice wants one.
2. **Individual measures** (uACR, urate, waist, weight): offer them to GPs for one patient, or leave them out.
3. **Condition wording**: example goals, monitoring and patient information for each condition,
   from a general practice's care-plan library, de-identified. Keep or drop each one.
4. **Prevention lines**: include or leave out each screening and prevention line.

Nothing is chosen for you, and every question needs an answer. **Build the draft** makes a new
draft version from your answers and adds the guidelines it cites to the library. The draft
changes nothing until it is approved: read it through on each tab, edit what the practice wants
changed (every option, module and line can be edited), then approve it. The guidelines and
wording are a starting point, current when MedUI was released; the practice checks them against
the current editions and stays responsible for the protocol it approves.

The wizard doesn't approve any wording for **GPCCMP v2**. Read and approve that on the **Condition names**, **Phrases** and
**Medicines** tabs ([care plan wording](help:practice-protocols.wording)).

**Guidelines → Add the Australian guidelines the wizard cites** adds the same guidelines without
running the wizard. It only adds ones that aren't there (matched by title) and never changes a
guideline the practice has edited.

## Drafts and approval {#versions}

The version in use is never edited. To change the protocol, start a **draft** (a copy of the
version in use), change it, then **approve** it with the next review date (normally 12 months). Approving asks you to tick a
sign-off: that you have read the version through and that its targets, wording and prevention lines
are the practice's own decisions, reviewed against the guidelines it cites. The starter protocol also needs
[every section accepted](#starter) first.
Approving retires the previous version; retired versions stay readable, so every target set
under them can be traced to the exact option and wording. Discarding a draft loses its changes.

Review the protocol at least yearly, and whenever a guideline it cites changes: mark the old
guideline superseded on the Guidelines tab, then update the options that cite it in a new draft.

## Decision record {#record}

**Versions → Decision record (print)** shows a version as a printable record: each measure's
options, who each suits, whose record it is listed for (in words), why the practice chose it and the
guidelines it cites; the condition modules with the wording a plan prints; the prevention lines and who they apply to; and the
guidelines cited. MedUI builds it from the protocol itself, so it always matches what MedUI uses.
Keep a printed or saved copy with each approved version for the practice's records.

## Targets to review {#review}

**Versions → Targets to review** lists patients' current targets that need a look:

- set under an option the protocol in use no longer has, or now words differently;
- set under an option citing a guideline since marked superseded.

Nothing changes by itself: each patient's GP reviews the target at the next plan or review (open
the patient's targets from the list). Individual targets are the GP's own and aren't listed. Use it
at the 12-monthly protocol review and after marking a guideline superseded.
