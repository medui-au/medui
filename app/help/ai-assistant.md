---
title: The AI assistant
area: AI functions
roles: [doctor]
requires_ai: true
reviewed: 2026-12-22
related: [ai-drafts, scribe]
---

The **AI assistant**, opened from a patient, runs the practice's AI workflows on that patient's
record (for example a summary of the record) or answers a question you type about it. It
gives you a draft to review.

## Choosing what to run {#choosing}

- **Function / Pipeline:** the workflows the practice has switched on; ★ marks the default.
  Choosing one shows what it does.
- **Model:** the workflow's own model, unless you choose **Override model** and pick another.
  Each says *(local)* or *(cloud)*; see [local and cloud models](help:ai-drafts.local-cloud).
- **Prompt / Query:** type a question about the patient, or add to the workflow's request.
  🎤 dictates into the box.
- **Instructions given to the AI:** the standing instructions this workflow gives the AI,
  read-only, folded until you open them.

- **Searched Context:** shown for the workflows the practice allows it on (see
  [Searched Context](#searched-context)).

Press **▶ Run**. **Progress** shows each step; a cloud request may stop on the **Sending** tab
first (see [the Sending tab](help:ai-drafts.sending)).

## Searched Context {#searched-context}

**Searched Context** gives the AI the results of a search of this patient's whole file (see
[File Search](help:file-search.searching)) instead of the workflow's usual part of the record.
Use it when your question is about one topic across the whole history, such as everything
recorded about the heart.

Tick **Searched Context** and fill in the form:

- **Search for:** the words, as on the File Search page, up to 20 terms (400 characters). Any more aren't
  searched: the run says which as it starts, and the AI is told they weren't searched. **Label** (optional) names the topic
  for the request, such as "Cardiac history".
- **Any / All**, **Synonyms**, **Close spellings**, **Notes / History / AI Generated** and **Exclude mapped docs**:
  as on the File Search page.
- **Passages** (the text around each match) or **Whole items**, and a **Budget** in tokens:
  5,000, 10,000, 20,000 or the model's limit. A model with a smaller context takes less.

The AI is given: the patient's age and sex, the latest height, weight, blood pressure, eGFR and
HbA1c, the past history, what was searched and what couldn't be, the first and latest match, and
the best matches that fit the budget, listed by date. It is redacted like any other request, and a
cloud request is checked before it is sent, as always.

What you choose is used for this run, and stays on the page for another run while it is open; it
isn't saved.

**File Search → Ask AI about these results** opens the AI assistant in a simpler view. So does
choosing a workflow that always uses a search, such as **Search question** or **Timeline**, from
the list here: the search form opens for you to fill in, and the list stays at the top so you can
choose another workflow. The simpler view has:

- the search, in one line, with **Change** to open its form;
- the model, which you can override;
- one box, **What do you want the AI to do?**, for your own words;
- **What the AI is given** (closed until you open it): the instructions, then the workflow's
  prompt. Your words go where it says `{{input.user_prompt}}`, and the redacted search results
  where it says `{{data.file_search}}`.

Type your request and run it. **All options** shows the usual AI assistant: the workflow list, and
the workflow's prompt in the box if you haven't typed anything. It stays that way until you open
the page again.

A **[TL]** link on the past history card, or a preset under **Quick AI Reports**, opens the same
simple view with the preset's search and the **Timeline** workflow, puts "Timeline of what is
recorded about …" in the box and runs at once (see [Timeline links](help:patient-record.timeline)).

The search finds words, not meaning: an item worded differently can be missed, and the budget
leaves out the lower matches. The request tells the AI to say what wasn't searched, and you still
check the record.

Some workflows always use a search (the box is ticked and can't be unticked); the practice
decides which workflows allow it, because a workflow built on particular parts of the record
needs those parts.

## The draft {#output}

The **Output** tab holds the draft, under the reminder that it is a draft (see [AI drafts](help:ai-drafts.drafts)).
Give it a **Title / Label** and **Date**, edit it, then:

- **Edit** and **Preview**: the draft is text you edit, with a few marks for its layout (Markdown):
  `### ` at the start of a line makes a heading, `**words**` bold, `- ` a list item, and
  `<small>…</small>` small print. **Preview** shows it laid out exactly as it prints and goes to Best
  Practice; double-click a line there to edit it. A care plan laid out by MedUI opens in Preview;
- **Print**, **Copy** (plain text);
- **Insert…**: adds a block made from the patient's record, with no AI, such as the
  [medical history in small print](help:decisions.plan): at the top of the draft, or (after you click
  in the draft in Edit) after the paragraph the cursor is in, with a thin line (`---`) above and below it. The draft then shows in **Preview**, laid out
  as it prints; **Edit** to change it. **Remove** takes it out again while it is unchanged;
- **Tidy Up**: tidies spacing and line breaks by fixed rules, with no AI: joins lines broken in
  the middle of a sentence, removes stray blank lines and spaces, and keeps headings, lists,
  'Label: value' lines and signatures on their own lines. It never changes a word;
- **BP →**: file it in the patient's Best Practice record;
  Choose the format beside the button:
  - **PDF**: looks like the printed page, with the patient's name on each one. Chosen for you on a care
    plan laid out by MedUI;
  - **Rich text**: keeps headings, bold, lists and tables, and can be copied from. Chosen for you on
    other answers;
  - **Plain text**: words only, with small tables lined up;
  - **HTML**: a web page;
  - **PIT (old)**: the text report MedUI sent before.

  Apart from PIT, each has your edits, the patient's name, the title and the date at the top. Best Practice
  matches it by surname, first name and date of birth, so check it reached the right patient. The green tick
  means the file was written, not that Best Practice has imported it;
- **SMS**, **Email**: open Comms for this patient with the text filled in, to review and send.

Print, Copy, **BP →**, SMS and Email all take the draft with your edits. Email keeps its tables,
headings and bold: **Raw** shows the marks for them and **Rendered** shows how the email will look; it has
no small print. Copy, SMS and BP as PIT are plain text, so each row of a table becomes a line of text.

**Pasting.** Text with formatting (from a web page, a letter, or the [copied medical
history](help:patient-record.copy-history)) is turned into the same marks as you paste it: headings, bold, lists,
tables and small print stay, colours and fonts don't. You can then edit it like the rest, for example add `### `
to make a line a heading. Plain text goes in as it is.

**What the AI wrote is tidied for layout,** not changed: a table with blank lines between its rows is kept as
one table, and a heading written without a space after `###` is still a heading. If laying it out would lose a
word, the draft is printed as plain paragraphs instead, so nothing goes missing.

The line beside the buttons says what was redacted and whether the model was local or cloud. For a
cloud model it ends with the run's **cost** in US dollars, as the provider reported it. If the
provider doesn't report one, no cost is shown.

**Sent to AI** shows what went to a cloud AI (see [the Sent tab](help:ai-drafts.sent)).
