# Portable seed data

Seed assets live in `app/seed_assets/`. `manifest.json` records the format version,
SHA-256 checksums, counts and provenance. They are included in the app image.
The installer reads only these packaged files, never `.legacy/` or its database.

| Package | Contents |
| --- | --- |
| Starter | 14 system prompts, 20 user prompts, 4 data bundles, 15 draft pipelines, 6 inactive message templates |
| Reference | 402 drug mappings (generic name and ATC code, in use), 59 vaccine mappings, installed with the starter package |
| Admin lists | 18 identifier labels, 13 document exclusion signatures, and three empty lists (`always_redact`, `first_names`, `name_variants`), installed with the starter package |

The source is a read-only extraction of legacy MedUI reference/configuration
records on 1 October 2026. No patients, users, run history, credentials, AI accounts,
models, practice settings or author/approval identities are included. Internal
prompt IDs are resolved by name in the destination database. BP product/vaccine
identifiers are retained because they are the lookup keys; check them against the
receiving practice's BP dictionary before use.

## Install or preview

Apply schema migrations and installation defaults first. In the host venv:

```bash
.venv/bin/flask --app wsgi install seeds --dry-run
.venv/bin/flask --app wsgi install seeds
```

The reference data (`reference.json`) is part of every installation since 0.66.0;
`--include-reference-data` is still accepted and changes nothing.

For Docker, rebuild the app image to include the assets, then use the equivalent
command:

```bash
docker compose --profile app build app
docker compose --profile app run --rm app flask --app wsgi install seeds --dry-run
docker compose --profile app run --rm app flask --app wsgi install seeds
```

Installation is insert-only: existing names and BP identifiers are skipped,
including customised or disabled records. Existing bundles and pipelines are
preserved as a whole; missing children are not inserted into an existing parent.
It does not set default workflows, enable AI/messaging, or select an AI model.
Repeated runs add no duplicates. Errors roll back the entire transaction, including
new mapping tables. Dry runs exercise the writes and roll them all back. Existing
mapping tables with incompatible columns or a missing registry entry cause a
rollback rather than being overwritten. Back up the database before installation.

## After an upgrade: seed resync

Installation never changes what is already there, so after `git pull` and a rebuild
the database still holds the previous release's seeded prompts and workflows,
including any the release has dropped. The resync brings them up to the release:

```bash
.venv/bin/flask --app wsgi install resync-seeds --dry-run     # list what would change
.venv/bin/flask --app wsgi install resync-seeds               # apply
```

(Docker: `docker compose --profile app run --rm app flask --app wsgi install resync-seeds …`
after rebuilding the image and running `db upgrade`.)

- **Updated:** seeded system prompts, prompts and workflows that are still exactly as
  an earlier release seeded them. Each release's seeds are fingerprinted in
  `app/seed_assets/seed_history.json`.
- **Kept:** each workflow's model, data bundle, status (draft or active) and other step
  settings; each prompt's model, assistant listing and active flag; everything the
  practice created.
- **Edited here:** a seeded item the practice has changed is listed and left alone.
  To take the release version anyway: `--replace "<name>"` (repeatable). The exception is
  the NIP condition codes, which follow the release (below).
- **Added:** seeded items new in the release, as `install seeds` would.
- **Given new settings:** a setting a release adds (a system prompt's scope, a workflow's
  notice) is filled only where the item has none; a choice already made is kept.
- **Dropped from the release:** listed. With `--archive-dropped`, workflows are archived
  and prompts made inactive, never deleted. A dropped prompt still used by one of the
  practice's own workflows, or a system prompt still named by an active prompt, is kept.
- **Reverting:** a replaced prompt's earlier text is kept in `user_prompt_versions`; a
  replaced system prompt stays as its inactive earlier version. Back up the database
  first all the same.

Data bundles and message templates are not changed by the resync. One transaction:
any error rolls back everything.

## AI scope and notices (seed format 4)

Every seeded system prompt names its **scope instruction** (`scope_key`): `record`
for prompts that work from the record, `scribe` for the consultation write-ups,
`general` for the generic chatbot and the Library assistant, and `none` only for
the two utilities whose output is processed text (PII eraser, text formatting
cleanup). A workflow can override it on its prompt step (Diabetes Education uses
`general`, as it works from no record), and chooses its on-screen **notice** on its
inference step (`summary` for the summary workflows, `scribe` for the write-ups;
otherwise the page's default). The wordings themselves are installed by
`db upgrade` and edited in Application Setup → AI scope. On an existing install
the seed resync fills a scope or notice only where none has been chosen.

## Review before use

System/user prompts are available for selection, but are not global defaults and
are not added to assistant quick-select menus. Workflows are drafts with
`redact_all` (except PII Erasure and Document Enrichment, below); review their prompts and bundle contents, configure a provider/model,
and activate only the workflows the practice wants. Some standalone prompts are
provided as library material without a corresponding workflow. Clinical wording
is inherited and has not been clinically validated by the packaging tests.

Two care plan workflows, **GPCCMP v1** and **GPCCMP v2**, each with its decisions page and its own system and user
prompts, are added by `install seeds` and `install resync-seeds` (new rows only, matched by name), as
drafts with no model. Once an administrator gives one a model and activates it, it is in the AI assistant; v1 is also
listed in the top menu. Each opens its decisions page first. The AI is then given only the names of the conditions and what
the doctor typed, and for v2 the sentences the doctor ticked. MedUI prints everything else.

For v2 the same commands add three tables of starter wording: condition names, phrases and medicine information (which v1 prints too)
(`app/services/plan_phrases.py`, `medicine_info.py`). **Every row arrives unapproved**, and only approved rows are offered or printed:
the practice's clinical lead reads, edits and approves them in Admin → Practice Protocols. Much of this wording was drafted by AI from
general knowledge and has not been validated for any practice. A table that is already there is never changed.

The older
multi-page draft's workflow is added only where `GRID_CARE_PLANS_ENABLED=true`.
The same commands add the **starter protocol** (`app/services/starter_protocol.py`): targets published in Australian guidelines, with their sources, for a practice to accept, change or leave
out, as **draft version 1**. Six others are one general practice's own choices, not set by a cited guideline for the whole group: they are marked *practice choice*, and
each is accepted or left out on its own. It is added once, and only where the practice has no protocol version at all: a practice's own protocol is never
touched, and one that discarded the starter isn't given it again. No care plan uses it until an administrator has accepted each of its sections and
approved it (Admin → Practice Protocols). Its condition wording and prevention lines are examples from that practice, de-identified. They have
not been clinically validated for any other practice. A practice can instead discard it and build its own by hand or with the setup wizard. The same commands add the Australian guidelines the wizard cites to the
guideline library (new rows only, matched by title; an edited guideline is never changed), and eight
laboratory **result tokens** (LDL, total and non-HDL cholesterol, HbA1c, urine ACR, eGFR, urate, ferritin) with the LOINC
codes Australian laboratories were seen to send. A token is added only if its key and codes aren't already in use;
each practice checks the codes against its own results (Admin → Practice Protocols → Result tokens). [Every LOINC code MedUI uses](loinc-codes.md) is listed with its LOINC name. The
wizard's options, example condition wording (from a general practice's care-plan library,
de-identified) and prevention lines are in `app/services/protocol_catalogue.py`; the starter protocol uses the same
condition wording and prevention lines.

The **Document Enrichment (local)** workflow (classifier `[CLS]`) is what the document store
uses for its stored summaries. It is a draft with `redact_none` and no model: it reads one
document's text unredacted, so it runs only on a local model, and the pipeline's security check
refuses a cloud one. To use it: switch the document store on, then in Application Setup →
Document store choose this workflow and a local model with a context long enough for your
documents. MedUI checks each reply before keeping it (quotes must be found in the document).

The **Search question** (classifier `[SEARCH]`) and **Timeline** (`[TL]`) workflows read the results
of a File Search of the patient's file instead of a data bundle. They are drafts with no model, so
until they are activated **Ask AI about these results** has no workflow of its own to run and no
[TL] links appear. The searches behind the [TL] links are the `search_presets` mapping table, which
MedUI makes on first use with one row, Heart history; after that the table is the practice's.

Message templates are inactive. Review their text and configure this practice's
identity and delivery settings before activating them. Practice-specific phone,
website and facility references have been removed or generalised.

**Drug names.** The 402 drug mappings are installed in use: each gives the generic name and
ATC code for a Best Practice product, shown beside the product's own name on the patient page
and in the AI data blocks (it adds to the product name, never replaces it). They come from the
maintainer and clinical lead's practice, keyed by BP product identifier; a practice on a
different BP drug-database version can find a product that doesn't match. An administrator opens
a medication's mapping form on the patient page to check or correct one: a seeded row says
"From MedUI's starter list, in use", and **Approve** records the check. A product not on the
list gets its form filled from the PBS listing, to check before approving. Mappings changed or
approved here are never changed by a later install or resync.

**Vaccine tables.** The vaccine mapping (each BP vaccine's name and the disease it covers) is
installed with it, so the NIP funding-eligibility line is assessed from the start. Five vaccine
rows with no numeric BP identifier were omitted. The **NIP condition codes** (which Past History
codes make a patient below the age groups eligible, or possibly eligible, for a funded
pneumococcal, shingles or COVID-19 vaccine) are installed too (or made the first time the line is
shown), from lists that follow the Australian Immunisation Handbook's funding tables,
mapped to BP condition codes by the maintainer and clinical lead. Only active Past History items
count; an "eligible" code shows as funded, a "possibly eligible" one as *possibly eligible, the
doctor decides*, and each says to confirm eligibility against the NIP schedule. Both are edited in
Admin → Mapping Tables. The vaccine mapping is then the practice's: a resync never changes it. The
NIP condition codes **follow the release**: a resync brings the Pneumococcal, Shingles and COVID-19
rows to the release's lists **even if they were edited here**, and lists every code it removed or
added, so a code the practice wants can be put back; a row for another vaccine type is left alone.
The NIP
risk mapping of earlier releases is no longer read or installed; an installation that has it
keeps it, unused.

**Upgrading.** The seed resync (run by `./upgrade.sh`) adds the reference data an installation
lacks and puts into use the seeded drug rows an earlier release installed unapproved, where
nobody has changed them since.

Private summary-server blocks and workflows, experimental workflows, duplicate
local workflows, unredacted pipelines and the old external screening chain are
excluded. Document explanation prompts remain usable with the preserved OCR
functions; they do not require the old summary server. Old bundle placeholders
were converted to `{{data.blocks}}`, and the transcript placeholder to
`{{input.raw_transcript}}`. A caller must supply the inputs required by its prompt.

## Admin lists

`admin_lists.json` holds starting rows for admin-managed lists. Each list's table
is created, with its rows, **only if it doesn't exist yet**. After that the list
belongs to the practice: a later `install seeds` run never adds, changes or
restores rows in it, so a label switched off or deleted stays that way. An
installation made before this list existed gets it on its next `install seeds` run.

| List | Starting rows |
| --- | --- |
| `identifier_labels` | 18 labels such as UR, URN, MRN, Accession, Patient ID and Financial ID, all switched on. The value written after one becomes `[ID Removed]` in AI prompts. |
| `doc_exclusion_signatures` | 13 title signatures. MedUI's own outputs (chatbot replies, pathology explainers, document summaries filed back to the record) are switched on; common care-plan, form and appointment titles are present but switched off. |
| `always_redact` | Empty: strings this practice always wants removed. |
| `first_names` | Empty: first names to add to, or keep out of, the first-name sweep. |
| `name_variants` | Empty: extra nickname or spelling pairs beyond the built-in lists. |

See [redaction-lists.md](redaction-lists.md) for what each catches, and review them
in Admin → Mapping Tables.

## Maintaining the package

Edit the JSON assets intentionally and update their SHA-256 values and counts in
`manifest.json` in the same change. Do not export an entire installation database
into the package. Tests verify checksums, graph references, supported blocks,
transaction rollback and preservation of local edits. Package updates do not
replace existing prompts or mappings; changes to installed content need a separate
reviewed update process.

## Generic chatbot

The Chatbot page (questions without a patient) uses two of the seeded workflows, found
by their classifiers. Activate Chatbot Generic to use it; activate PII Erasure as well
if the practice has a local model:

| Workflow | Steps | Redaction | Model |
| --- | --- | --- | --- |
| PII Erasure (`[chatbot_generic_pii]`) | prompt → inference | `redact_none` | Default local model |
| Chatbot Generic (`[chatbot_generic]`) | prompt → inference → de-redaction | `redact_all` | Default chatbot model |

PII Erasure sends the question unredacted, so it must use a local model: choose one as
the default local model in Setup → AI Providers. Should a cloud model be selected
instead, the pipeline's security check refuses the run. Chatbot Generic applies
rule-based redaction to the question before its model sees it.

**Without a local model** (PII Erasure left as draft), the chatbot still works: on the
first message in each chat the user confirms a warning that there is no AI erasure step,
a banner stays on the page, and questions get the rule-based redaction only, which can
miss names typed in free text. Each such message is counted in the usage record
(`chatbot.message_no_erasure`). To refuse instead, set Setup → AI scope → "General
chatbot without the PII Erasure workflow" to **Not allowed**. While PII Erasure is
active it always runs first, and a failure refuses the message rather than falling back.
A pipeline's editor has **Activate** / **Deactivate** beside its status.

Common first names that are also English words (John, Peter, Mark…) are left out of
the first-name sweep; add the ones your practice wants caught to the `first_names`
mapping table with `include` true ([redaction lists](redaction-lists.md)).

Seed format 3 added `admin_lists.json` (above). Seed format 2 added what these need: an optional `redaction_policy` per workflow
(absent means `redact_all`), the two prompt-only step sequences, and an inference
step's `model_default` (`local` or `chatbot`), which names the kind of default model
rather than a model.
