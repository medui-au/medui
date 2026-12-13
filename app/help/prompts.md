---
title: Prompts and workflows
area: Administration
roles: [admin]
requires_ai: true
reviewed: 2026-12-13
related: [ai-drafts]
---

**Prompt Manager** and **Pipeline Designer** (practice managers and owners) set what the AI
functions do: the instructions each one gives the AI, and how a request is put together.

## Prompts {#overview}

- **System prompts** are standing instructions: how the AI should behave and what it may do.
  When the practice has switched it on (Application Setup → AI scope), MedUI adds its
  **scope** wording before each one, which keeps answers to the record and to drafting.
- **User prompts** are the request itself, often with the patient's record or a question put
  into it. Each is bound to a system prompt, and has a temperature and a length limit.
- Every change keeps a **version**, so you can see what changed and when. Users can read the
  instructions a workflow gives the AI on the AI pages.

The prompts MedUI ships with are reviewed against its intended purpose. When MedUI is updated,
prompts the practice has edited are kept as the practice left them.

## Workflows {#workflows}

**Pipeline Designer** builds each AI function (a *workflow* or *pipeline*) from steps:
**Data Assembly** (which parts of the record), **Prompt Assembly** (which prompt),
**Inference** (which model, which notice is shown above the output, and any extra request
parameters that replace the model's own for this workflow, such as `{"reasoning_effort": "low"}`;
a key set to `null` removes the model's value) and **De-redaction** (putting the real details back
into the reply). Each model's own parameters are set in Setup → Models.

- **Documents, full text (12mo)** and **Documents, full text (all)** are Data Assembly blocks
  that carry the letters and reports the practice received about the patient as full text from
  MedUI's document store, when the practice has turned it on. **Letters sent, full text (12mo)**
  and **(all)** carry the practice's own letters (referrals and similar), with their own, smaller
  limit, and each letter cut to the doctor's part with its author: no letterhead, template
  health summary or pasted reports (a Patient Health Summary printout is listed only). Add them
  only where what the practice asked matters, such as a handover. Routine blood pathology and the practice's filtered documents are
  left out. The newest documents come first, up to the practice's cap on document text (Setup →
  **Document store**); the rest are listed by date and title. The block's first line says how
  many went in as full text and what was left out. They are redacted like every other block
  before a cloud model sees them.
- Four more blocks use the **document enrichments** (Setup → **Document store**): what a local
  model noted from each document and code checked against its text. They cover the whole
  history of documents received, say in their first line how many documents they cover and
  how many aren't summarised yet, and report what the documents state. Best Practice stays the
  record.
  - **Documents, summaries:** a few lines on each summarised document, with its type, the
    author's role and the date. Administrative documents and ones with no clinical content are
    left out.
  - **Documents, full text (not summarised):** documents from the last 3 months, and older
    ones without a summary yet, as full text within the same cap. Use it with **Documents,
    summaries**: together they cover every document. Documents from the last 3 months appear
    in both, as a summary and in full. With no enrichments it carries the whole history as
    full text.
  - **Documents, medication changes:** medicines started, stopped, changed or withheld, grouped
    by medicine. Each change shows its date, the document's own words, and the document and
    who wrote it. A change restated by several documents is listed once. Medicines given only
    during a hospital stay aren't included. Prescribing in Best Practice shows what was
    actually prescribed.
  - **Documents, procedures:** procedures stated as done, at any age, grouped by procedure,
    each marked as from a report of the procedure or a mention in another document. Booked
    or recommended ones are listed only from the last 12 months, and only when no later
    document says they were done.
- **Data Assembly** can also gather **no patient data** (for a request that brings its own text,
  such as a document), or use **Searched Context**: the results of a File Search for the user's
  words in place of the bundle, as `{{data.file_search}}`. **Off** (the start) never; **Allowed**
  shows the Searched Context box in the AI assistant; **Always** only searches. Leave it off for a
  workflow that reads particular blocks. The step's **Search text default** and **Search budget
  default** fill the form. Two workflows that always search come with MedUI as drafts with no
  model: **Search question** (classifier `[SEARCH]`), which File Search's **Ask AI about these
  results** opens, and **Timeline** (classifier `[TL]`), which the [TL] links and search presets
  run. Set each one's model in its Inference step, then activate it.
- Its **classifier** decides where it appears: the AI assistant, a chatbot, the scribe, the
  Library. `[SEARCH]` and `[TL]` workflows appear in the AI assistant too, but are never its default.
- Its **redaction policy** decides what is removed before the AI sees it. Only a workflow that
  removes all identifiers may use a cloud model; MedUI refuses anything else.
- **Activate** makes it available; **Deactivate** puts it back to draft, and anything that
  looks for it by its classifier stops finding it.
- **Archive** puts away a workflow you no longer use: it is hidden from All Pipelines and
  can't be run, even as a test. **View archived** at the top of the list shows it again;
  **Unarchive** brings it back as a draft.

### Decisions and Compose steps {#decisions-step}

A **Decisions** step opens a page for the doctor to complete and affirm before anything goes to the AI. It must
be the first step. What the page marks for the AI becomes the `decisions` data block: add it to Data Assembly and use
`{{data.decisions}}` in the prompt. A **Compose** step, after DeRedaction, lays out the finished document and
checks the AI's wording. Neither calls an AI.

## Your practice's responsibility {#responsibility}

MedUI's intended purpose is documentation and workflow: finding, organising, summarising and
drafting from the record, with a health professional reviewing every draft. It covers the
prompts and workflows MedUI ships with.

**If the practice writes or changes a prompt so that it diagnoses, recommends treatment or
investigations, triages patients, or advises patients, that use is outside MedUI's intended
purpose, and the practice is responsible for it.** Under the TGA's rules the practice may
then be the manufacturer of a medical device. Keep prompts to organising, summarising and
drafting from what is recorded or was said, and test a changed prompt before activating it.
