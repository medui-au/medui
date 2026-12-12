---
title: Searching a patient's whole file
area: Patients
roles: [doctor, admin]
reviewed: 2026-12-12
related: [patient-record]
---

**File Search** (Patient Data → 🔎 File Search) looks for a word or phrase everywhere in one
patient's file, in Best Practice and in MedUI, and lists every item it's found in. It only reads:
nothing in the patient's record is changed. It's available to doctors and administrators.

## Searching {#searching}

Type one or more search terms and press **Search**. The switches on the title line say how to
search and what to search in:

- **Notes** (ticked to start with): progress notes and scribe transcripts.
- **History** (ticked to start with): everything else in the file: results, letters, incoming
  documents and their summaries, past history, allergies, medicines and the other records.
- **AI Generated** (not ticked to start with): chatbot conversations and AI outputs.

- **Exclude mapped docs** (ticked to start with): leaves out the documents that the practice's
  **document exclusion signatures** match (Admin → Mapping Tables → `doc_exclusion_signatures`):
  the same ones the document store doesn't read or summarise, such as the practice's own care
  plans. A signature is looked for in an incoming document's subject and detail, an outgoing
  letter's subject or a result's name; a signature set to look in the summary (or anywhere) is
  also looked for in the document's text and summary. A document left out isn't searched at all,
  not even its listing. Untick it to search those documents too.

What you left unticked is named under **What was searched**, with how many items it holds.

- **Any / All:** with **Any** (the default), an item is listed if it has at least one of your
  terms; items with more of them come first. With **All**, an item must have every term.
- **Spaces and commas** both just separate terms: `metformin renal` and `metformin, renal` are
  the same search.
- **"Quotes"** make an exact phrase one term: `"hearing impaired"` finds those words together, in
  that order, as whole words, and never brings in synonyms.
- **Word starts:** an unquoted word of 4 or more letters also finds longer words that start with
  it: `diabet` finds diabetes and diabetic. Words of 1 to 3 letters (`AF`, `MI`, `CCF`) are found
  only as whole words, so `af` doesn't find "after". Words may be split by any spaces or
  punctuation: `heart failure` also finds "heart-failure".
- **Synonyms:** with **Synonyms** ticked, a term in the synonym list also finds the others in its
  group: `heart failure` finds CCF, CHF, LVF…, and `af` finds atrial fibrillation. Words that
  together name a listed condition (`heart failure`) stay one term; a comma between them
  (`heart, failure`) makes them two. Choosing **Any** ticks **Synonyms** and choosing **All**
  unticks it; you can change it either way. Some groups are broad (`diabetes` includes HbA1c and
  blood glucose): untick **Synonyms** to search for your words only.
- **Close spellings:** with **Close spellings** ticked (the default), a single word of 5 or more
  letters (not in quotes) also finds words in this patient's file that differ by one letter, or two for words of 9 or more letters, and start
  with the same letter. Two letters swapped count as one. So `metfromin` finds "metformin", and
  `diabetes` finds a mistyped "diabeties". Two different correctly spelt words aren't close
  spellings (`heart` doesn't find "heat"), and nor are opposites such as hypertension and
  hypotension; British and American spellings are (`anaemia` finds "anemia"). So a slip that makes
  another real word ("prostrate" for prostate) isn't found, and a medical or drug name that isn't
  in MedUI's word list can still bring in a similar one. Untick the box to leave close spellings
  out. They're named under the headline and on each item, and they rank last.
- **Searched for** under the headline lists every term searched, with the synonyms in italics,
  and any close spellings found. Up to 20 terms (400 characters) are used; any more aren't searched, and the page
  names them.

A search reads the whole file each time it runs, so a very large file can take a minute or more.
While it runs, the page says **Searching the whole file…** with the seconds so far.

What it searches: progress notes, results, outgoing letters, incoming documents (scans) and their
stored summaries, past history, allergies, family and social history, medicines and prescribing
history, immunisations, requests, actions, reminders, appointments, contact notes, and MedUI's
chatbot conversations, scribe transcripts, care plans and AI outputs. Items from MedUI show
who made them; anything written by an AI is marked **AI-written**.

## Reading the results {#results}

The headline gives the number of items found, and the **first** and **latest** date the search
words appear in the file.

The **timeline** has one row per kind of record and a dot for each item found (larger dots for
exact matches). Click a dot to go to that item; click a year to show that year only, and click it
again to show everything. Shaded years have documents that haven't been read yet.

**Show by:**

- **Best match** puts items with every term, side by side as typed, first; then every term
  anywhere; then every term with a synonym; then every term with a close spelling; then (with
  **Any**) items with some of the terms, the more terms the higher. Matches in a diagnosis, past
  history or allergy count for more than one in an appointment comment, and recent items come a
  little higher.
- **Date** lists the newest first, by year.
- **Source** groups the items by kind of record.

Each item shows how it matched (**Exact** or **All, as typed**; **All the terms**; **Synonym**; **Close spelling**;
or, with **Any**, which of the terms it has, such as **1 of 2: metformin**), the text around the
first match, **Show all** for the whole text with every match marked, and **Open ↗** to see it in
its own screen. A document found in its text, its summary and its listing is shown once, with
"also in…" underneath.

The results are what the record says, found by matching words. You still read the record and
decide what it means; an item can be missing because it was worded differently.

## What was searched {#what-was-searched}

Every search says what it searched. The line above the results gives the number of items searched;
open it for each kind of record, how many of its items were searched, and why any weren't:

- **not read yet:** an incoming document whose text the document store hasn't read. Only its
  listing (category, subject, sender, comment) was searched. **Read them now** queues them; search
  again once they're read (a few minutes for most patients).
- **OCR is off / the document store is off on this installation:** scanned documents can't be
  read here, so only their listing is searched.
- **text removed after the retention window:** the document's text has been removed as set in
  Setup; its summary, if there is one, is still searched.
- **left out by a practice document signature:** documents **Exclude mapped docs** left out.
  With the box unticked they're searched, and the page says so.
- **confidential in BP:** records Best Practice marks confidential are never searched; they are
  counted so you know they're there.
- **a photo:** clinical images have no text; their listing is searched.
- **Not searched: this BP database doesn't have what it needs:** this Best Practice database lacks
  a table or column that part of the search reads (seen with the demo data). The rest of the file
  is still searched; under **Rest of the record**, the parts that couldn't be searched are named.

Outgoing letters that the document store hasn't read are read from Best Practice during the search
(and not kept). Records BP marks as deleted or replaced, and billing, claims and audit records, are
left out on purpose.

## AI context {#ai-context}

The **AI context** tab, above the results, shows how big these results would be if they were given
to an AI query as context. It is for measuring: **nothing on it is sent to any AI**, and nothing is
stored.

The results are rolled up as one document (JSON), in this order:

- the patient's age and sex (nothing that identifies them);
- the latest height (metres), weight and blood pressure recorded, each with its date;
- the latest eGFR, as the laboratory wrote it, and the latest HbA1c, each with its date;
- every active and inactive past-history item, with its year when recorded;
- what was searched for, and what couldn't be searched;
- the first and the latest match;
- then the best matches, taken in best-match order until the budget is used, and listed by date.
  An item is put in whole or left out; the document says how much was left out.

Values not recorded show as `null`. Best-match order is the order of the word matching (exact
matches, important places, recent items first); it isn't a judgement of clinical importance.

**Ask AI about these results ↗** (beside the tabs) opens the AI assistant with this search
filled in as its [Searched Context](help:ai-assistant.searched-context), with the style and budget
chosen here. Nothing is sent until you type your question and run it.

The table gives the size at budgets of 5,000, 10,000 and 20,000 tokens and with no limit, for two
kinds of text: **Passages** (the text around each match) and **Whole items**, and how many of the
best matches fit. Tokens are estimated at 3.5 characters each, as the document store counts them,
before redaction; redacted text is usually a little longer. Working out the table redacts nothing.

Choose **Passages** or **Whole items** and a **Budget**: the matching row is highlighted, and
**Ask AI about these results** takes that choice. Changing it redacts nothing. Press **Preview
Context** to redact that choice as an AI run would (only the matches that fit the budget) and show
it below, in full or redacted, with its redacted size and what the pre-send check found. That
usually takes a few seconds and says **Working** meanwhile. If you change the choice afterwards,
the document is greyed out until you press **Preview again**. The preview is only for looking:
**Use Results With AI ↗**, beside it, goes straight to the AI assistant with the same choice. A run from the AI assistant searches
and redacts again itself, so what it sends follows the record as it is then. The same **Exclude mapped docs**
choice applies here: a document left out of the search is left out of this document too. You stay responsible for what the
record says; the document only gathers what the search found.
