---
title: Application Setup
area: Administration
roles: [admin]
reviewed: 2026-12-13
related: [prompts, my-settings, ai-drafts]
---

**Application Setup** (Admin → Application Setup) is where practice managers set MedUI up for
the practice. A coloured dot beside each tab shows whether it is complete. Connection details
and secrets (Best Practice, the encryption key) are set when MedUI is installed, in its
settings file, not here.

The home page shows administrators the same picture for the whole installation: what is ready,
what still needs doing and what is switched off, each with a link to its tab here and to the
setup guide.

## General {#general}

- **Practice name** (shown in the top bar and on generated documents) and **phone**.
- **Practice timezone:** MedUI's local time, so "today" on the day sheet is the practice's
  today. *The installation's* uses the zone set at installation; choose another only if that
  is wrong. A place, so daylight saving changes by itself.
- **Encryption key:** whether the key that protects stored transcripts, messages and keys is
  set. Keep a copy of it with the backups: data encrypted under it can't be read without it.

## Patient record {#patient-record}

- The Disease Profile's **HbA1c and eGFR results badges** are not set here: they are on for every
  user, and each can untick them in My settings → Patient record (see the patient record help).
- **Doctor Data: Criterion Review** (on unless the practice switched it off here): a
  record-coding audit, listing patients whose results meet one of the published criteria where
  the condition isn't coded in the record. A criterion met is not a diagnosis. Off removes the
  page and its menu item. See [Criterion review](help:criterion-review.overview).

## Database {#database}

Whether MedUI can reach Best Practice's database, with the error if it can't. The connection
(server, database, a **read-only** login) is set in the installation's settings file; MedUI
never writes to Best Practice. Until the connection is set, an administrator's login opens this
tab.

Use the read-only account BP supplies for database access. Each time the tab opens, MedUI asks
the database server what its login may do, without trying a change: whether it is a server
administrator, has a write role or a write permission on any table, or can create or alter
tables, in every database it can open. **Read-only** means none of these. If the login could
write, the tab lists what it could do, administrators see a notice on every page, and MedUI
won't run SQL written in Query Manager or Best Practice data sources until the login is
changed. MedUI's own screens keep working. Stored procedures the login may run are listed for
information.

## AI providers {#providers}

- **AI Providers:** the AI services MedUI may use, local (on the practice's equipment) or cloud,
  with their address and key. **Fetch Models** lists what a provider offers, from its **Models
  URL**. A new OpenRouter provider starts with OpenRouter's zero-data-retention list, so only
  models whose providers don't keep the requests are offered; a new Groq provider starts with
  Groq's own list. You can change or clear the Models URL; blank uses the base URL's `/models`.
- **Default models:** used where a workflow doesn't name its own; the **default local model**
  is used where only a local model is allowed. **Default chatbot models** are separate.

## Models {#models}

Turn models on or off, give each a tier (Fast, Balanced, Quality), and mark speech-to-text
models as **ASR** so the scribe can use them.

**Extra request parameters** (under each model's name) are sent with every request to that model,
written as a JSON object. The usual use is a local reasoning model's thinking: with Ollama, MedUI
sends `{"reasoning_effort": "none"}` to turn it off, or `"low"`, `"medium"`, `"high"`. Ollama's
`"think"` setting has no effect here, because MedUI uses Ollama's OpenAI-compatible address. A
workflow's Inference step can override these for that workflow only. MedUI refuses anything it
sets itself (the model, the messages, temperature, maximum length); these settings never change
what is removed before the AI sees the text. Not used for Anthropic's own API.

**Context length** (optional, under each model's name) is how many tokens the model takes in one
request. Type the number and press **Save**; leave it blank to clear it. **Fetch Models** fills
it in where the provider's list gives one (OpenRouter's does) and the box is empty; a number
already entered is never replaced. Where several of OpenRouter's providers serve the same model
with different sizes, the smallest is used, because a request may go to any of them. Ollama's list
gives no size, so enter it for local models. For a local model it must be the context the server really runs: Ollama's
`OLLAMA_CONTEXT_LENGTH`, or the model's own `num_ctx`. MedUI can't change that, and a larger
number here makes Ollama silently cut what it can't fit. MedUI uses it to size document text:
- the document store sends less text to a model whose context is too small for the practice's cap
  (see **Document store**);
- **Document enrichment** cuts a very long document to fit, notes that it did, and won't run on a
  model with no context length (see **Document enrichment**).

On a speech-to-text (ASR) model the extra parameters go with every transcription request: as
query parameters for Deepgram (for example `{"numerals": true}`), as form fields for a Whisper
server. MedUI sets the model, the language, speaker turns and Deepgram's training opt-out itself.

**Speaker turns** (Deepgram ASR models only): Off, `latest`, `v2` or `v1`. When on, Deepgram
separates the speakers in each Scribe and Quick Scribe chunk, and the transcript shows
**[Speaker 1]** / **[Speaker 2]** turns. MedUI's own labelling step, which needs a local model,
is then skipped, so a practice with no local AI still gets turns. Deepgram numbers the speakers
afresh in every chunk, and doesn't say which one is the doctor; the note-writing workflow works
that out from what was said. Dictation never asks for it. `latest` follows Deepgram's newest
version; `v2` keeps it fixed.

A Deepgram provider's **Base URL** chooses where the audio is sent: `https://api.au.deepgram.com`
keeps it in Deepgram's Australian region; `https://api.deepgram.com`, or blank, is its global
service.

**Training opt-out.** Every recording MedUI sends to Deepgram carries its opt-out from the Model
Improvement Program (`mip_opt_out=true`), at either address. Deepgram says it then keeps the
audio only as long as it takes to process it, and doesn't use it to train its models. This
can't be switched off. To check it, look in the Deepgram Console under **Usage → Logs**, where each
request shows `mip_opt_out` as true.

## Tasks {#tasks}

- **Voice transcription (ASR):** the speech-to-text model the scribe uses.
- **AI Assistant models** and **Chatbot models:** which models doctors may choose from on those
  pages. Each list says which models are local and which are cloud.

## External sources {#external}

Outside services MedUI calls, each with its address and a health check: mainly the **OCR**
service that reads scanned documents. An installation's own OCR is used without an entry here;
add one only to use a different OCR server instead. A practice that runs its own compatible document server
can register it here too; most practices won't have one. (This isn't the summaries MedUI's AI
functions write.)

## Data sources {#datasources}

Data feeds for the **Charts** pages: a Best Practice query (from Query Manager), a web address
or a file.

## Users {#users}

Everyone who has logged in, with their level and type: **BPSDB Shadow** (a Best Practice user's
MedUI account, refreshed at each login) or **Local Admin**. **Edit** sets a title (Dr) and the
**BPS Patient ID** of a staff member's own patient record, which staff privacy (Maintenance)
uses, and a Best Practice user's **name in MedUI**: the name MedUI shows instead of their Best
Practice name (blank = the BP name; they can also set it in My settings). MedUI's redaction catches both.
A practice user's first name on its own ("Thanks, Sam") is also removed from text sent to a cloud
model, for every doctor and staff member in Best Practice, current or former. Two kinds are left in:
a first name that is also an ordinary word (Rose, Grace), and the first word of an account named for a
service rather than a person ("Telehealth Bookings"). To have an ordinary-word name removed, add it to
the **first_names** list (Admin → Mapping Tables) with *include* ticked; untick *include* to stop a
name being removed.
**App Admin** is for local accounts: a Best Practice user's administrator access comes
from their Best Practice group (see [logging in and access](help:logging-in.access)).

**A doctor's details.** Point at a doctor's name (marked ⓘ), or tab to it, to see their details as
Best Practice holds them: qualifications, AHPRA registration, HPI-I, provider numbers by site,
prescriber number, first patient visit, patient visits and patients seen. It's the same card each
doctor sees on their own name ([your details card](help:my-settings.details-card)). A doctor here is a
Best Practice user with a provider or prescriber number. Only administrators see this lookup.

**Preferred names outside MedUI.** Best Practice has no field for a preferred name, so tools that read
only Best Practice (such as a document summariser) don't know it. To cover them, add an **inactive**
user in Best Practice, in the same group as the practitioner (a doctor's group for a doctor), with the
preferred first name and surname. Inactive users can't log in, but every practitioner list MedUI and
those tools build from Best Practice includes them, so the preferred name is redacted and checked there
too. Keep it in step with the name set here.

## AI scope {#ai-scope}

Keeps the AI functions within MedUI's purpose: organising, summarising and drafting.

- **Scope instructions on** (off to begin with). When on, a short instruction is placed before
  every workflow's system prompt, and a reply the AI marks as out of scope is shown under a
  warning and recorded. When off, no scope instruction is sent. The wording (under *System prompt
  guardrail injections*) comes from the workflow, else its system prompt, else the **default** here.
- **Request check:** notes requests that ask for a dose, a second opinion, a prognosis and the
  like, on the run record.
- **General chatbot without the PII Erasure workflow:** *allowed with a privacy warning* or
  *not allowed* (see [the chatbots](help:chatbots.no-erasure)).
- **Notices above AI output:** the one-line "AI draft" notices, and their wording.

Every change of wording keeps a version, and each run records the version it used.

## User defaults {#user-defaults}

What each user starts with on **My settings**. Untick **Users may change** to fix a setting for
everyone: users then see it marked *Set by your practice*.

## Messaging {#messaging}

- **Outbound email (SMTP):** the mail server for emails to patients. **Test Connection** checks it.
- **SMS gateway:** SMS is sent by emailing a gateway that turns the message into an SMS.
- **Best Practice PIT export:** the shared folder Best Practice reads incoming reports from,
  used by **BP →** and **File to BP**. It is the folder on MedUI's server where that share is
  mounted, not a Windows path such as `\\SERVER\share`. MedUI never creates it: **Save** says
  if it doesn't exist or can't be written to, and sending to BP then fails with that reason
  instead of writing somewhere BP never reads.
- **Folder for documents (.oru):** where **BP →** writes PDF, rich text, plain text and HTML. Left blank, it uses the PIT folder. Best
  Practice must look in that folder, and list `oru` among its report file extensions. A file's name has the date and time,
  the patient's initials, their Best Practice ID and the format, such as `MEDUI_20261213184827_AB_1234_PDF_79100e55.oru`, so you
  can trace one that didn't arrive.

## Document store {#document-store}

When it is on, MedUI reads patients' documents and reports, and the letters the practice sends
(such as referrals), from Best Practice once, keeps their text encrypted in its own database, and gives AI requests the full text instead of titles or
summaries. Routine blood pathology (histology and cytology are kept), ECG printouts, script
requests and the documents your practice filters out (Admin → Mapping Tables →
doc_exclusion_signatures) are never read; nor are sent certificates, recall reminders, travel and
banking letters, records transfers, results letters, or letters marked confidential in BP. Best Practice stays the record: MedUI checks it every
time, so a document deleted or moved there drops out here too.

- **On this MedUI:** the store is switched on per installation, in `.env`
  (`DOCUMENT_STORE_ENABLED=true`), and MedUI restarted. On an installation run by `./medui.sh`,
  `./medui.sh features DOCUMENT_STORE_ENABLED=on` does both and starts the reader. **Runs the overnight prefill** and
  **Reading at a time** are set there too; one MedUI per database is enough for the prefill.
- **Reader (worker):** a separate service, `doc_store_worker.py`, does the reading one document
  at a time. The table shows when each reader last reported, its state and its open files. A
  reader that hasn't reported for a few minutes has stopped; one showing **paused** is waiting
  for the OCR service to answer again. It restarts itself as planned: every 24 hours, or sooner
  after a long run of documents.
- **What is read:** opening a patient reads their last 12 months; opening a document in the
  viewer reads that one first. With **… and then the rest of their whole history** on (off to
  begin with), opening a patient also reads every older document not yet stored, after the last
  12 months. Reading carries on after the patient is closed, and the documents are summarised in
  the enrichment hours like any other. **Read the appointment book in advance** reads the documents of
  the patients booked today (or tomorrow) once a night, from the start time: their last 12 months or
  their whole history, up to the set number of documents a night (1,500 to begin with). Documents still
  waiting at the stop time wait for the next night. If your OCR service is shared with other
  work, keep these hours to its quiet time.
- **How much document text a request carries:** every AI request carries at most the set number
  of tokens of received documents (20,000 to begin with; about 4 characters a token), and a
  workflow that adds the **Letters sent** block at most a further set number for the practice's
  own letters (8,000 to begin with). The newest
  documents go in as full text; older ones are listed by date and title, and the request says
  so. **Whole-history summaries** have their own, larger limit.
- **Local models:** each Ollama model must run with a context at least as large as the number
  shown (larger again for a workflow that also uses the Letters sent block) (the server's `OLLAMA_CONTEXT_LENGTH`, or the model's `num_ctx`). Ollama silently cuts
  anything longer, so a smaller context loses the end of the request.
- **Preview:** shows what a document block would carry for one patient (each document's form,
  date, title and size) without sending anything. The text itself isn't shown. For the
  medication changes and procedures blocks it lists each medicine or procedure with how many
  entries it has.

What the documents say stays for the doctor to check against Best Practice.

## Document enrichment {#document-store-enrichment}

On the Document store tab. When **Enrich documents** is on, a **local** model reads each stored
document once and notes what the document states:
- a few summary lines in its own words;
- a clinical content score from 1 to 5, and whether it is administrative;
- the medication changes, diagnoses, problems, procedures, follow-up and negatives it states,
  each with the words it came from.

MedUI then checks the reply against the document:
- an item whose words can't be found in the document is dropped;
- medicines given only during a hospital stay are dropped;
- a summary with several figures that aren't in the document is held back (its items stay); one
  with a single such figure is marked *review* and is still used in the data blocks. Nothing
  waits on that mark. To check them, pick a **Flagged** batch on the review page, where you can
  correct a summary by hand or have it made again (see
  [Reviewing enrichments](#document-store-review)).

The result is kept encrypted for as long as Best Practice keeps the document.

- **Off by default.** Off, no model is asked anything, and the store reads documents as before.
- **Pipeline:** a **[CLS]** pipeline, made in Pipeline Designer. Its prompt, model and settings
  are used, and a change there is picked up within a minute. Only a pipeline whose model is
  local can run, and the model needs its context length set (Setup → Models). Document text is
  never sent to a cloud model. Changing the prompt or model makes documents whose text is still
  stored eligible again.
- **Hours:** enrichment runs only between these times, and only when nothing is waiting to be
  read, one document at a time. Keep it to hours when the local model isn't needed for other work.
- **What you see:**
  - the model in use and how many documents are waiting;
  - results so far, by outcome (ok, review, withheld, truncated, no content, failed);
  - the reader's enrichment state.

  A reason is shown if enrichment can't run.
- **Used where a workflow asks for it.** Four Data Assembly blocks carry what enrichment noted
  (see [Prompts and workflows](help:prompts.workflows)), and **[SUM]** shows a document's stored
  summary. MedUI doesn't wait for a review: review a sample (see
  [Reviewing enrichments](#document-store-review)) before adding these blocks to a workflow.

The results report what a document states. They are not a record of the patient: Best Practice
stays the record, and the doctor checks what matters against it.

## Reviewing enrichments {#document-store-review}

**Review enrichments** on the Document store tab opens a page for checking enrichments made from
real documents, so the practice knows how well enrichment does before relying on it.

- **Pick** what to review:
  - **A random sample of 50:** enrichments made with the current prompt and model, taken in turn
    from scans, letters, filed reports and inbox reports. Another random sample can be picked once
    this one is finished. Only a random sample's counts say how well enrichment does overall.
  - **Flagged:** up to 50 summaries marked *review* or held back (figures not found in the
    document), newest document first, that haven't been in a batch before and haven't been
    corrected or made again since.
  - **Every summary for one patient** (up to 200): enter the patient's ID.

  A flagged or one-patient batch can be picked at any time; its counts describe those documents
  only.
- **For each document:**
  - **Left:** the stored text, with its title and date as Best Practice lists them now.
  - **Right:** the summary and the items. Click an item's quoted words to find them in the text.
  - **Open in viewer ↗** opens the document in the patient's viewer, in a new tab, as Best
    Practice holds it. **Next →** goes to the next document still to review.
- **You mark:**
  - **the summary:** right, minor errors, wrong, or invented content (it states something the
    document doesn't). For a "no clinical content" result: right, or wrong (it has clinical
    content).
  - **each item:** right, wrong detail (the document says it, but a drug, dose, change, date or
    label is wrong), or not in the document;
  - **items missed:** how many the document states that aren't listed.

  **All good** finishes the document in one click: whatever you haven't marked counts as right,
  and missed as 0 unless you entered a number. So when something is wrong, mark just that (or
  enter the missed count) and press **All good**. **Save and next** checks that everything is
  marked and outlines what isn't; **Save** keeps a half-finished document.
- **Correcting a summary:** the summary is in a text box. Change it and press **Save summary**
  (or any of the save buttons): MedUI asks you to confirm, then the data blocks use your summary
  for this document from now on, in place of the model's. Its items stay as they are. A change
  to the enrichment prompt or model doesn't replace a corrected summary. The marks stay on the
  model's summary, so they still say how the model did; the page then shows your summary under
  **Summary in use now**, with who edited it and when.
- **Resummarise** asks the local model to summarise the document again. The reader does it when
  it is free, outside the enrichment hours too, ahead of other documents; open the page again to
  see the new summary. It replaces the one in use, including one corrected by hand.
- **Best Practice is asked first.** A document it no longer offers (deleted, or moved to another
  patient) is skipped and not shown; **Next document →** goes on to the next.
- **What is kept:** for the review, only the marks and counts, with who reviewed and when, never
  any text. A corrected summary is kept encrypted like the model's, with who corrected it and
  when; the model's own summary is kept too.
- **The counts at the top:**
  - invented medicine changes, diagnoses or summary content (to pass, this must be 0);
  - items missed, as a share of the items the documents state;
  - marks by list.

  You decide whether the missed rate is acceptable.

## Maintenance {#maintenance}

The tab has two parts, each with its own **Save**: the privacy switches, then data retention
with **Purge** under it.

- **Staff privacy:** hides staff members' own patient records from colleagues; only that staff
  member can open their own record. It matches staff by their Best Practice user ID.
- **Privacy Review:** shows administrators the **Admin → Privacy Review** page, a list of the AI
  requests in which the pre-send privacy check found something, for review. Switching it off
  hides the page and keeps the reviews already saved; the check itself always runs. See
  [Privacy Review](help:privacy-review.overview).
- **Data retention:** how many days MedUI keeps scribe transcripts, sent messages, chatbot
  conversations and AI run records. A chat counts from its last message, whether it is still
  open, was ended with **New conversation** or was removed from the list; it goes with its
  messages and files, since chats are stored with the patient's details restored. Anything worth
  keeping belongs in Best Practice. Nothing is removed automatically: **Purge** removes the
  older ones when you choose (it can't be undone; keep backups). An AI run record that a chat, care plan, patient message
  or other record still refers to is kept, so that record keeps its AI detail; the page says how
  many were kept.

## App Monitor {#app-monitor}

**App Monitor** (under Monitor, at the foot of the tabs) shows how MedUI's background work is
going. It has no dot: there is nothing to set up. The figures are worked out when the tab opens;
open it again to refresh. It shows counts and times only, never a patient or a document.

**Documents** covers the document store:

- **Reader:** each computer running the reader (the worker service) and when it last reported.
  It reports every few seconds while it runs, and restarts itself as planned: every 24 hours, or
  sooner after a long run of documents.
- **Queue:** documents waiting to be read, by why they were asked for (an opened document, an
  opened patient, a whole history, the overnight prefill), with the oldest request's age.
- **Summaries:** whether summarising is on and inside its hours, and how many documents wait
  for a summary.
- **The table:** for the last 24 hours, 7 days, 30 days and year: documents read (and how many
  by OCR, with the median time), documents that couldn't be read or were too large, patients,
  documents summarised (with the median time), failed summaries, summaries for review or
  withheld, and the model's working time. A period longer than the store has been running is
  marked * and shows the same figures as the shorter one.

Where the nightly backup to a network share is set up (`./medui.sh backup-setup` on the MedUI
computer), a **Backup to the share** line above the tabs shows when a backup last reached the
share, its size, whether it was read back from the share and matched (or only checked before
sending, for a login that can only write), and a warning when none has for 36 hours or the last night failed, with the
reason.

Amber marks something to look at: a reader not seen for over 2 minutes (check its service), a
request waiting over an hour, or more than 2% of the last 24 hours' summaries failed.
