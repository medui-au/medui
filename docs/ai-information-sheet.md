# MedUI — AI information sheet

**For:** practices deciding whether to use MedUI's AI functions, the clinicians who use them, and
anyone reviewing them. **You'll know:** every AI function MedUI ships, what each is for, what it
reads, where it can run, its limits, and where it sits against MedUI's intended purpose.

**Version:** MedUI 0.82 (pre-release, December 2026). This sheet changes with any release that adds,
removes or rewords a shipped AI function; see the [changelog](../CHANGELOG.md).
**Support:** [getting help](support.md), or an issue at
[github.com/medui-au/medui/issues](https://github.com/medui-au/medui/issues), without patient details.
A security problem goes privately: [SECURITY.md](../SECURITY.md).

## In brief

- MedUI's AI functions **draft**: summaries, notes, answers about the record, letters and plan
  wording. Every output is a draft for a health professional to review, edit and approve before it
  is filed or sent. Nothing acts on its own.
- AI is **off until the practice sets it up**: it chooses the AI providers and models, and switches
  on each workflow. The seeded workflows arrive as drafts with no model.
- **Local or cloud.** A local model runs on the practice's own equipment, and nothing leaves the
  practice. Before anything goes to a cloud model, MedUI removes the patient's identifiers and
  practitioners' names, and puts them back in the reply on screen. No redaction method is perfect.
- **Audio is not redacted.** With a cloud speech-to-text service, the consultation recording goes
  to that service as it is. A local speech-to-text server keeps it in the practice.
- **The practice chooses providers that don't train on or keep its data**, speech-to-text included
  (see [For the practice](#for-the-practice)).
- The practice sees what is sent: the Sending and Sent tabs show the request as the AI service
  receives it, and the instructions it was given.

## Intended purpose and regulatory status

MedUI is a workflow tool for appropriately registered health professionals working in a medical
practice. It helps them find, organise, present, summarise and document information that is already
in the patient record or was stated in the consultation, shows what named, published guidance says,
with its source, when they ask, and streamlines practice communication and administration. AI
features produce drafts for the health professional to review, edit and approve. MedUI does not
diagnose, recommend treatment or investigations, triage or monitor patients. It provides
information. Clinical judgement, decisions about a patient's care and the record remain with the
health professional.

The full statement, including what MedUI is not for, is in [intended purpose](intended_purpose.md).
MedUI has not been assessed by the Therapeutic Goods Administration and is not included in the
Australian Register of Therapeutic Goods. It is supplied for the purpose above. A practice that
writes its own prompts or workflows to diagnose, recommend treatment, triage or advise patients is
using MedUI outside that purpose, is responsible for that use, and may become the manufacturer of
a medical device.

## The AI functions

Each function runs one of the practice's AI workflows (the seeded workflow names are given in
*italics*). "Reads" is what the workflow gives the AI; for a cloud model it is redacted first.

### AI assistant (from a patient)

| Workflow | What it is for | Reads |
|---|---|---|
| *Case Summary* | A factual summary of the recorded patient data, for the clinician to review | The patient's record (a data bundle the practice can change) |
| *Consultation To-Do List* | Items the record shows as outstanding, and recent issues, for the next doctor | The patient's record |
| *User Query* | An answer to a question the clinician types about this patient's record | The patient's record and the question |
| *Search question* | An answer to a question the clinician types, from a word search of the patient's file (**File Search → Ask AI about these results**, or **Searched Context** in the assistant) | What the search found, with age, sex, latest measurements, eGFR and HbA1c, and the past history |
| *Timeline* (the **[TL]** links and search presets) | A dated list of what is recorded about one topic, such as the heart, with no interpretation | The same, for the practice's search words for that topic |
| *Diabetes Education - Medication* | A draft information sheet on the groups of diabetes medicines, in the order the Australian diabetes algorithm introduces them, for the clinician to check before giving it | The patient's record, as context |

The assistant also offers the practice's other prompts (for example a results grid or a health
timeline) as requests the clinician can choose. **Limits:** a summary can leave things out, add
things that aren't recorded, or misread a date or value: check it against the record. *Search
question* and *Timeline* see only what the word search found: an item worded differently is missed,
and the lower matches are left out when they don't fit. The AI is told to say what wasn't searched.

### Document summary (beside a document or result)

| Workflow | What it is for | Reads |
|---|---|---|
| *Document Summary* (the **[SUM]** link) | A summary of one clinical document or report, for the clinician | The document's text |
| *Summarise Document* | A document summary with the patient's record for orientation only | The document's text and the record |

*Summarise Document* is the workflow behind the **[EXP]** link, which is hidden in this release and
starts nothing. With the document store on, **[SUM]** first shows the document's stored summary
(below) when it has one, marked as such, with a button to run *Document Summary* instead.
**Limits:** the text of a scanned document comes from text recognition (OCR), which can misread;
check the summary against the document.

### Document store summaries (optional, local models only)

| Workflow | What it is for | Reads |
|---|---|---|
| *Document Enrichment (local)* | With the document store on and summaries switched on, a short summary of each stored document and the items it states (medication changes, diagnoses, problems, procedures, follow-up, things it says are absent), each with a quote; shown by [SUM] and in the document blocks | One document's text, unredacted: **local models only**, and MedUI refuses a cloud model |

It runs in the hours set in Application Setup → Document store, never for a cloud model. MedUI
checks each reply before keeping it: an item whose quote isn't found in the document is dropped,
and a summary with figures the document doesn't contain is marked for review or held back. A doctor
can review a sample of them, or just the flagged ones (Application Setup → Document store → Review
enrichments), and correct a summary by hand or have it made again; a corrected summary is used in
place of the model's. **Limits:** an item can still be misread or
missed, and a summary is not the document: check it against the document before relying on it.

### Chatbots

| Workflow | What it is for | Reads |
|---|---|---|
| *Patient Chatbot* | Questions about what is recorded for a patient, answered only from the record, one run per question | The patient's record and the conversation |
| *PII Erasure* | The generic chatbot's first step: a **local** model removes identifying details from the question. Local models only; nothing is sent out | The question |
| *Chatbot Generic* | Reference questions with no patient context (a medicine, a guideline, a form), with sources | The question, after rule-based redaction |

**Limits:** the generic chatbot has no patient record and is not for a particular patient's
presentation. If a question includes a patient's details, the reply says so and gives general
information only. Sources are suggested by the AI and can be wrong: check them. Without a local
model there is no erasure step, and the chat says so.

### Scribe

| Step | What it is for | Reads |
|---|---|---|
| Speech-to-text (the practice's ASR model) | Turning the consultation's audio into a transcript | The recording, **not redacted** |
| Speaker labels (a local model) | Marking who said what, where the speech-to-text service doesn't | The transcript; local models only |
| *[SCRIBE] Cloud Normal*, *[SCRIBE] Cloud Issues List* | A draft consultation note, in prose or as an issues list, from the transcript | The transcript |

**Limits:** the note is written from what was said: check it against the consultation and what was
examined. Names spoken differently from how they are recorded can get past redaction; the Sending
tab shows what will go. Follow the practice's policy on telling patients and asking their consent
before recording.

### Writing and planning

| Workflow | What it is for | Reads |
|---|---|---|
| *[LIB] Library Pipeline* | Drafting or changing a practice document in the Library (an information sheet, a letter template) | The request and the document; no patient context |
| *GPCCMP v1* | Putting the patient's concerns, goals and what was agreed, as the doctor typed them, into plain words for a one-page care plan (GP Chronic Condition Management Plan) | The names of the conditions and what the doctor typed. Nothing else from the record |
| *GPCCMP v2* | Writing the opening and linking text of the same kind of plan as a letter, around finished sentences the doctor ticked | The names of the conditions, the sentences the doctor ticked and what the doctor typed. Nothing else from the record |

**Who does what in the care plan:**

- **The doctor** completes a decisions page first: the conditions, each target, the patient's concerns
  and goals, which of the practice's standard lines and referrals apply, and the next review. Nothing
  is sent to the AI until the doctor affirms the page.
- **The AI** only words what the doctor typed under the patient's concerns and goals. It isn't shown
  the targets, results, medicines, vaccines or, in v1, the practice's standard lines.
- **In v2 the doctor ticks finished sentences** for the conditions in the record. The practice wrote or approved each one; none is
  ticked in advance, except those in the patient's last plan. The AI is shown them, and marks where each goes; MedUI prints the sentence itself, so the AI can't reword it.
- **What a medicine does**, in v2's medicines list, is the practice's approved wording, the same for every patient. No AI writes it.
- **MedUI, without AI,** prints the targets as affirmed, the latest results, the medicines, the review
  date, the vaccines the doctor ticked (eligible under the National Immunisation Program by MedUI's fixed
  rules) and the practice's own lines word for word. It doesn't compare a result with its target.
- **MedUI then checks the AI's wording, without AI:** a number, medicine, referral, judgement,
  dose or consent wording the doctor didn't type is listed above the plan, for the doctor to correct in
  it. A condition the doctor didn't choose is never printed. The checks can miss things, so the doctor
  reads the plan before printing or sending it.

The older multi-page draft (*GP Chronic Condition Management Plan (draft)*) is no longer shipped unless
the practice switches its pages on (`GRID_CARE_PLANS_ENABLED=true`). An installation that already has its
workflow keeps it.

Two other AI uses have no shipped workflow: the care-plan **recipe assistant** (wording a reusable
recipe, with no patient context) and the **AI Analytics** tab on a data source chart (Charts menu), which
appears only once the practice creates an active workflow named with [DATA]. A practice that wants
them creates its own workflow.

![The guards on one AI request, in order: start, assemble and redact, security pre-check (refuses
a cloud model unless fully redacted), privacy check, model, restore names, draft for
review.](images/medui-guards-on-a-request.svg)

All three diagrams, on a page of their own: [how data moves](how-data-moves.md).

## Limits that apply to every function

- **Drafts only.** AI can leave things out, add things that aren't there, or get a number, date or
  name wrong. The health professional checks every draft against the record, the document or the
  consultation before using it, and remains responsible for what is filed or sent.
- **Medicine names come from a starter list.** The patient's medicines go to the AI with their
  Best Practice name and, where MedUI has one, a generic name and ATC code from its starter list
  or the practice's own mappings. A wrong mapping can give a wrong generic name beside the right
  product name; an administrator corrects it in the medication's form.
- **The seeded wording is a starting point.** The seeded prompts and workflows come from MedUI's
  earlier versions, written for one practice. They have not been clinically validated for others. A practice
  reviews each one, and the data it reads, before switching it on.
- **Redaction is not perfect.** It recognises identifiers by their pattern and from the practice's
  own lists. Something written unusually can get through, so check the Sending tab when it appears.
- **Models differ, and change.** Output depends on the model the practice chooses. A provider can
  change a model without notice. The practice's AI-use policy records which providers and models
  are in use.
- **No clinical decisions.** No AI function diagnoses, recommends treatment, ranks options, triages,
  monitors or raises alerts.

## What is not AI

These work the same with AI switched off, and each shows its rule, inputs and source:

- the eGFR and HbA1c badges (on unless a user switches them off), the criterion review, FIB-4 and NIP funding
  eligibility;
- the practice's approved targets, listed beside the conditions coded in the record for the doctor to choose, once for all
  their patients or for each patient, and the care plan's targets, prevention and review lines;
- the colonoscopy program badge, and the National Cancer Screening Register alerts, which are the
  register's own, as Best Practice last stored them;
- rule-based redaction;
- text recognition of scanned documents (OCR).

## For the practice

- Adopt an AI-use policy before switching AI on: MedUI includes a template (Governance → AI-use
  policy). MedUI keeps every saved version, who approved it and when, with the list of providers
  and models in use when it was saved.
- Choose local or cloud models for each workflow. Cloud models get redacted requests only, under
  the practice's obligations under the *Privacy Act 1988*.
- **Choose providers that don't train on or keep the practice's data.** Before enabling a cloud
  provider or model, **including a cloud speech-to-text service**, the practice checks its terms and
  data settings: it must not be permitted to train on the practice's requests or recordings, or to
  keep them beyond a limited period for abuse and safety monitoring (zero data retention where the
  provider offers it). Terms change, so the check is repeated at each policy review. The AI-use
  policy template includes this rule and records the check in its Appendix A.
- **Decide how long MedUI keeps AI records** (Application Setup → Maintenance → Data retention).
  Chats are stored with the patient's details restored, and AI run records with the reply; both
  hold patient identifiers. MedUI deletes them, with scribe transcripts and sent messages, when
  an administrator presses **Purge**: chats with no activity in the chosen period (90 days to
  start), in any state, and run records past theirs (180 days to start) that no kept record still
  refers to. Anything worth keeping belongs in Best Practice. The usage record (who, when, which
  task and model, local or cloud) holds no patient reference and is kept.
- Report a problem with an AI output through the practice's own process, and to the MedUI
  maintainers without patient details ([getting help](support.md)).

[Back to MedUI](../README.md)
