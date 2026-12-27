# Administrator setup guide

**For:** whoever sets MedUI up for the practice and looks after it: the practice's IT provider
or administrator. **When:** after any [installation recipe](install/README.md) has finished. The
steps are the same whether MedUI runs in a WSL2 instance on a Windows PC or on an Ubuntu
computer; the installation recipe pages cover the few parts that differ. An administrator can also open this
guide in MedUI: **Admin → Application Setup → Administrator setup guide**.

**The home page shows where the installation stands.** After signing in, an administrator's home
page lists each part below as ready (green), to do (amber), needed before MedUI can be used (red)
or switched off on purpose (grey), with links to the Setup tab and to the section here.

Commands run in the MedUI folder (`~/medui_os` by default) on the Ubuntu or WSL2 computer, as the
install user, not root. Never paste `.env`, API keys, passwords or patient details into a ticket,
chat or AI tool.

## In order

| Step | What | Needed for |
|---|---|---|
| 1 | [Sign in](#1-sign-in) as the administrator the installer created | Everything |
| 2 | [Connect Best Practice](#2-best-practice-connection) | Patients, and BP staff logins |
| 3 | [HTTPS for the workstations](#3-https-for-the-workstations), if not done during the install | Using MedUI from any other computer, and the scribe's microphone |
| 4 | [OCR](#4-ocr-liteparse): nothing to do unless it is switched off | Reading scanned documents |
| 5–8 | [AI](#5-turn-on-ai): turn it on, add a provider, activate workflows, check the guardrails | AI features only; leave out if the practice won't use AI |
| 9 | [Other optional features](#9-other-optional-features) | Messaging, PIT export, patient API |
| 10 | [Backups](#10-backups) | Every live installation |

A demo installation leaves out step 2: see [a demo installation](#a-demo-installation).

## What the administrator needs

**The BP read-only (EDBA) password.** MedUI reads BP's SQL Server with a read-only database
login. Best Practice Software supplies its password under an Elevated Database Access Agreement
(EDBA) with the practice, for access to `BPSPatients`, `BPSDocumentsInbox` and all the
`BPSDocuments` databases. The practice applies to BP for the agreement; whether it is granted is
decided by Best Practice Software. A [template](templates/bp-database-access-request.md) suggests
wording for the request. BP then provides a script that creates the login. Have ready:
the server name (usually a named instance, such as `BPSERVER\BPSINSTANCE`), the login and its
EDBA password. MedUI installs and runs without it, but shows no patients.

**AI provider keys, only if the practice will use AI:**

| Key for | Used for | Without a key |
|---|---|---|
| A language-model provider: OpenRouter, OpenAI, Anthropic, Groq or DeepSeek | The AI assistant, chatbots, document summaries, the scribe's write-ups and other workflows | A local Ollama or LM Studio server on the practice network needs no key and keeps requests inside the practice. |
| A speech-to-text provider: Deepgram | The scribe: turning the consultation's audio into text. **It receives the recording unredacted** (below). | A local Whisper server needs no key and keeps the audio inside the practice. |

Text sent to a cloud language model is redacted first; MedUI refuses cloud models for workflows
that don't redact. **Audio is not redacted:** with a cloud speech-to-text provider such as
Deepgram, the consultation recording itself goes to that provider, names and all, because names
can't be removed from audio the way they can from text. The transcript that comes back is
redacted before it reaches a cloud language model. If the audio must stay inside the practice,
use a local Whisper server; with Deepgram, its Australian address (`https://api.au.deepgram.com`)
keeps the audio in Deepgram's Australian region. The policy template below has a line for
telling patients which is used before a consultation is recorded. One provider is enough to
start. Read the practice
[AI-use policy template](templates/practice-ai-use-policy.md) before turning AI on for clinicians.

**For the workstations:** the name of the MedUI computer on the practice network, and a fixed
address for it (or a DHCP reservation), for HTTPS.

## MedUI's menu

Most steps here have a command in MedUI's menu. Open a shell on the MedUI computer: on Windows,
`wsl -d medui` from PowerShell (`medui_demo` for a demo); on Ubuntu, log in as the install user.
Then:

```bash
cd ~/medui_os && ./medui.sh
```

`./medui.sh help` lists the same commands one per line, and each prints the command it runs, so
it can be repeated by hand ([cheat sheet](cheatsheet.md)).

## Two places settings live

| Where | What | How a change takes effect |
|---|---|---|
| `.env` in the MedUI folder | Database and BP connection, secrets, feature switches (`AI_ENABLED` and others), the practice's timezone (`PRACTICE_TIMEZONE`) | Recreate the app container: `./medui.sh reload`. A plain restart keeps the old values. |
| **Admin → Application Setup** in MedUI | OCR service, AI providers and models, users, messaging | Immediately |

`PRACTICE_TIMEZONE` is a place such as `Australia/Melbourne`, never an offset: daylight
saving then changes by itself. The installer asks for it from a menu, with Windows' (or the
computer's) own timezone offered; `./install.sh --timezone melbourne` (a city, a state such as
`vic`, or a zone name) changes it. **Admin → Application Setup → General → Practice Timezone**
changes it too, at once and without a terminal; a zone set there takes precedence over `.env`
("The installation's" goes back to the `.env` value). It sets MedUI's local time, so
"today" on the day sheet is the practice's today.

Apply a `.env` change by hand (what `./medui.sh reload` runs):

```bash
docker compose --profile app up -d --force-recreate app
```

## First-time setup

### 1. Sign in

Open `http://127.0.0.1:5005` on the MedUI computer (or, once HTTPS is set up, its HTTPS address
from a workstation) and sign in with the local administrator created during installation. BP
users can sign in once the BP connection works; practice owners and managers become
administrators.

### 2. Best Practice connection

**Use the read-only account BP supplies for database access** ([above](#what-the-administrator-needs)).
MedUI only reads, and it checks what its login may do: **Application Setup → Database** shows
whether the login is read-only in every database it can open. If the login could change data,
administrators see a notice on every page, and MedUI won't run SQL written in Query Manager or
Best Practice data sources until the login is changed.

**The BP login can read every database it has access to on that server**, not only the
one in `BPSDB_DATABASE`: several of MedUI's queries name BP's databases directly. For a
test, demo or training installation, use a SQL Server that holds only test data, never the
practice's live server. Two choices:
- **A demo installation** (`./install.sh --demo`, below): MedUI's own invented demo databases,
  [medui_demodata](https://github.com/medui-au/medui_demodata), in a SQL Server of the
  installation's own, set up in one step. This is the usual choice.
- BP's sample databases, restored under BP's usual names on a SQL Server holding nothing else.

The installer doesn't ask for the BP connection. Set it with:

```bash
./medui.sh bp
```

It asks for the server, the database (`BPSPatients`), the login, its password and whether to
trust the server's certificate (usually yes on a practice network), writes them to `.env`,
recreates the app and checks the login. `./medui.sh bp-check` checks it again later. Then check
**Application Setup → Database** in MedUI. BP staff can then log in with their BP names.

By hand, the same settings are the `BPSDB_*` lines in `.env`, followed by `./medui.sh reload`.
A named instance takes **one** backslash in `.env`:

```text
BPSDB_HOST=192.0.2.10\BPSINSTANCE
BPSDB_TRUST_SERVER_CERTIFICATE=true
```

The second line is the usual setting for BP's self-signed certificate on a practice
network. More in [troubleshooting](troubleshooting.md#best-practice-connection).

**Medicine and vaccine names.** MedUI arrives with a starter list of generic names for
Best Practice products, in use straight away beside each medication's own name, and the vaccine
tables the NIP funding-eligibility line reads ([seed data](seed-data.md#review-before-use)). They
come from another practice's BP: an administrator checks a medicine's generic name in its form on
the patient page (the ✓ beside it) and corrects it there if it doesn't match.

### 3. HTTPS for the workstations

MedUI answers only on its own computer until HTTPS is on. If the installation didn't turn it on,
`./medui.sh https` does; opening its ports to the practice network differs by platform (the
[Windows](install/windows-live.md#6-what-is-particular-to-windows) and
[Ubuntu](install/ubuntu-live.md#5-what-is-particular-to-ubuntu) installation recipes say how).

Then, on each workstation, open the setup page once: `http://<MedUI computer's name>`. It offers
a one-file setup that makes the workstation trust MedUI's certificate, then goes on to
`https://<MedUI computer's name>`. Windows with Chrome or Edge needs nothing more; Firefox on
Linux needs the certificate imported by hand in its settings. HTTPS is also what lets a
workstation's microphone be used for the scribe. For group policy, Intune, Macs, iPads and the
practice's own certificate, see [HTTPS](https.md).

### 4. OCR (LiteParse)

**Nothing to do.** OCR reads the text of scanned documents with LiteParse, a container on the
MedUI computer that the installer starts. MedUI uses it automatically: the home page's
installation status shows it as answering, and **Application Setup → External Sources** says
it is in use. Nothing is sent off the computer.

- **On or off:** `OCR_ENABLED` in `.env`, on unless the installation was made with `--no-ocr`.
  `./medui.sh features OCR_ENABLED=off` (or `=on`) changes it, and removes or starts the
  container to match.
- **A different OCR server:** add it in **External Sources → + Add Service**; it is used
  instead of the built-in one. See [OCR](ocr.md).
- **The document store (optional, off to begin with):** MedUI reads each patient's documents
  once, keeps their text encrypted in its own database and reuses it for [TXT], [SUM] and the
  document blocks, instead of OCR-ing them again each time. `./medui.sh features
  DOCUMENT_STORE_ENABLED=on` switches it on and starts its reader (the `worker` container) beside
  the app; `=off` removes the reader and stops using the store; what it holds stays in the database. **Application
  Setup → Document store** says what is read and when (opening a patient, the appointment book
  overnight), and **Application Setup → App Monitor** shows the reader and the queue. The reader
  takes OCR time and memory on this computer: watch App Monitor for the first days. For stored
  summaries, choose the seeded **Document Enrichment (local)** workflow and a **local** model with
  a context long enough for your documents in Application Setup → Document store, then switch
  summaries on (it reads the documents unredacted, so a cloud model is refused).

### 5. Turn on AI

AI is off until it is switched on in `.env`. `./medui.sh features` asks about each optional
feature and recreates the app; `./medui.sh features AI_ENABLED=on` turns on AI alone. By hand:

```bash
grep -n '^AI_ENABLED' .env                                   # shows the current value
sed -i 's/^AI_ENABLED=.*/AI_ENABLED=true/' .env              # if the line exists
docker compose --profile app up -d --force-recreate app
```

If `grep` shows nothing, add the line with `echo 'AI_ENABLED=true' >> .env`
instead of the `sed` command. Until then, a provider's **Test** button reports "AI
features are disabled", and the AI menus and the document buttons ([TXT], [SUM],
[EXP]) are hidden or blocked. AI is available to doctors and administrators only.

Read the practice's [AI-use policy template](templates/practice-ai-use-policy.md)
before turning AI on for clinicians. In MedUI it is **Governance → AI-use Policy**: administrators
adapt it there (**Edit**), everyone can read it, and its Appendix A lists the providers and models
enabled at that moment. **Print or save as PDF** or **Download (.md)** keeps a dated copy with the
approved policy, and again whenever a provider or model changes.

### 6. Add an AI provider and models

In **Application Setup → Providers**: add a provider from a preset (OpenRouter, OpenAI,
Anthropic, a local Ollama or LM Studio, and others), enter its API key, press
**Test**, then **Fetch Models** and choose the models the practice will use in
**Models**. Local providers keep requests inside the practice; cloud providers
receive only redacted requests.

### 7. Review and activate workflows

Seeded workflows install as **drafts with no model**. In **Admin → Pipeline
Designer**, open each workflow the practice wants, read its prompt, select a
**Model** on the inference step, and press **Activate**. The document buttons need
their own workflows: [SUM] runs *Document Summary* and [EXP] runs *Summarise
Document*. So do two ways to ask AI about a File Search: **Ask AI about these results**
runs *Search question*, and the [TL] links beside past history items, with the searches
under **Quick AI Reports**, run *Timeline*; until *Timeline* is active they don't appear.

A cloud model works only with workflows whose redaction policy is `redact_all`
(all seeded workflows are). `redact_pii_only` and `redact_none` are refused for
cloud models. See [seed data](seed-data.md).

#### GP Chronic Condition Management Plans

Care plans and patient targets (Patient Data → Patient Targets) start with **no practice protocol in use**. A
**starter protocol** waits as a draft in **Admin → Practice Protocols**: targets published in Australian guidelines, with their sources, for the practice to accept, change or
leave out. Before doctors use care plans, an
administrator and the practice's clinical lead read it section by section, change what the practice wants, choose **Read and accepted** on
each section, and approve the version with a review date and the sign-off. Six targets marked *practice choice* are one general practice's own, not set by a cited guideline for the whole group:
accept each or leave it out.

To choose every target yourself instead, discard the draft (Versions tab) and use **Set up with the wizard**: one
question per measure and patient group, choosing among options from Australian guidelines (each
shown with the passage it rests on), plus example condition wording and prevention lines to keep or
drop. Nothing is chosen in advance. The wizard writes a **draft**: read it through, edit what the
practice wants changed, and approve it with a review date and the sign-off. The protocol can also
be built by hand from an empty draft (Versions tab). `install seeds` adds the cited guidelines to the
guideline library (new ones only). The clinical content is the practice's own and its responsibility.

Once the version is approved, **each doctor** opens **User Data → My Default Targets** once and affirms each practice target, or puts their own in its place
with a reason. What they chose is then filled in on a care plan where it fits the record, for them to confirm or change for that patient. Until they do, each new
target waits for them to choose.

The example condition wording is written for patients, because the plan prints it word for word.

Then, with AI on, choose a care plan workflow, give it a model and activate it as above. There are two, and a practice can
use either or both:

- ***GPCCMP v1*** appears in the top menu and the AI assistant. The doctor completes one page (conditions, targets, what was
  agreed) and affirms it; the AI words only what the doctor typed, and MedUI prints the rest.
- ***GPCCMP v2*** appears in the AI assistant. The doctor ticks finished sentences for the patient's conditions, which MedUI
  prints word for word, and the AI writes the text around them. **Approve its wording first**: the starter condition names,
  phrases and medicine information are in **Admin → Practice Protocols**, on three tabs, all waiting for approval. Much of it
  was drafted by AI. The practice's clinical lead reads each row, checks it against the practice's own references, changes what
  they want and approves it. Only approved rows are offered or printed.

On both, **Insert…** above the finished plan can add a small-print medical history from Best Practice, with no AI. Doctors can read the protocol and the guidelines from their targets pages, and each can keep their
own usual targets under **User Data → My Default Targets**.

The grid care plan is a second way to write a plan, and doesn't need AI: **Patient Data → Care Plan (Grid)**,
with its recipes under **Doctor Data → Care Plan Recipes**. The older multi-page GPCCMP stays in the menus
where AI is off. Where AI is on it is hidden; `GRID_CARE_PLANS_ENABLED=true` in `.env` brings it back.
In-app help: Care plans, Decisions pages, Practice protocols, Patient targets.

### 8. AI guardrails (Application Setup → AI scope)

Three layers start **on** in this edition, and each can be changed here:

- **Scope instruction**: a short boundary placed before every workflow's system
  prompt, e.g. *Record — organise and summarise what the record says*, or *Scribe —
  write up only what was said*. Each seeded system prompt names its wording; the
  practice default (`record`) covers the rest. A reply the AI marks as out of scope
  is flagged on screen and recorded on the run. The wordings are editable here.
- **Request check**: what a user types is checked for requests outside a workflow's
  purpose (asking for a diagnosis, for example). Recorded only.
- **Notices**: the one-line note above AI output ("AI draft — check it against the
  record…"). Each workflow can choose its notice on its inference step.

**Pre-send review.** Before anything goes to a cloud model, the prompt is checked
for the patient's or a practitioner's identifiers. A hit holds the request on a
**Sending** tab (AI assistant, chatbots, scribe) to remove or edit it before it
goes; afterwards **Sent** shows what was sent. Users can also choose to review every
request, in **My settings** (top menu), where the practice's defaults and locks
(Application Setup → User defaults) apply.

### 9. Other optional features

`MESSAGING_ENABLED`, `PIT_EXPORT_ENABLED` and `PATIENT_API_ENABLED` are switched on
in `.env` the same way as AI (`./medui.sh features`), and are configured in Application Setup.

#### Sending to Best Practice (the PIT folder)

MedUI sends care plans, letters, scribe notes and patient messages to Best Practice as files, which BP
imports from a shared folder on the practice network. The list beside each **BP →** button chooses the
format: PDF, rich text, plain text or HTML (in an `.oru` file), or the older PIT text report. BP imports
`.oru` files only if `oru` is among its report file extensions and it looks in this folder; if a job
copies files from here to BP's own folder, make sure it takes `.oru` files as well as `.pit`. Send one of
each to a test patient first. BP's own settings name that folder, often
something like `\\SERVER\BPS\Incoming`.

MedUI can't write to a Windows path such as `\\SERVER\share` directly, and the app runs in a
container that sees none of this computer's folders. So the share is mounted on this computer and
passed to the app, which sees it as `/pit`. One command does all of it:

```bash
./medui.sh pit
```

It asks for the share's path and a Windows (or domain) account that can write to it, then:

- mounts the share at `/mnt/<installation name>_pit` (for example `/mnt/medui_os_pit`), with the
  account's password in a file only root can read, and adds it to `/etc/fstab` so it is mounted
  again after a restart;
- sets `PIT_HOST_DIR` in `.env`, offers to turn PIT export on, and recreates the app;
- sets **Setup → Messaging → PIT Export Folder** to `/pit`, and writes and deletes a test file
  there.

| Later | Command |
|---|---|
| What is connected, and can MedUI write there? | `./medui.sh pit status` |
| Just the write check | `./medui.sh pit test` |
| A new password, or a different share | `./medui.sh pit` again |
| Disconnect it | `./medui.sh pit off` |

If the share isn't mounted (the server was off when this computer started, or the password
changed), MedUI can't write to `/pit`: sending to BP fails with that reason, and the home page's
installation status shows it, instead of writing files BP never reads. Once the share is back,
`sudo mount /mnt/<installation name>_pit` and `./medui.sh reload`, or run `./medui.sh pit` again.

If the computer that holds the share goes away while MedUI is running (a Windows update can turn its file
sharing off), Docker may refuse to start the app, with `error while creating mount source path … file exists`.
Run `sudo umount -l /mnt/<installation name>_pit` first, then the commands above.

A demo installation never connects a PIT folder: its files carry the demo's patient numbers, which
would attach to real patients.

### 10. Backups

```bash
./medui.sh backup
```

It backs up the database (and reads the dump back to check it), a copy of `.env`, the app's data
and, with HTTPS on, the `https` folder, into `backups/` in the MedUI folder. `./medui.sh backups`
lists them. `.env` holds the encryption key: encrypted records can't be recovered without it, so
keep the backups as safe as the database itself. `./upgrade.sh` makes its own backup before every
upgrade.

A backup on the same computer is not enough. To send an encrypted backup to a network share (a
NAS) every night:

```bash
./medui.sh backup-setup
```

It asks for the share and a login that can write to it, whether the share or MedUI keeps older
copies, and the time, then makes the **backup key** and shows it once: store it in the practice's
password manager or print it and lock it away, because no backup can be opened without it.
Setup → App Monitor shows the last backup that reached the share. Test the key now and then with
`./medui.sh restore --check <file>`, and rehearse a restore before you need one
([operations](operations.md#backup), with a worked example for a Synology NAS).

## A demo installation

For demonstrations, training and screen recordings; the installation recipes are
[Windows PC, demo](install/windows-demo.md) and [Ubuntu, demo](install/ubuntu-demo.md). A demo installation reads MedUI's invented
demo databases ([medui_demodata](https://github.com/medui-au/medui_demodata): a fictional
practice in Sampleford, with 43 patients, their results, letters and bookings; every row is
made up) in a SQL Server 2022 Express container of its own, and never Best Practice.

```bash
git clone <repository> ~/medui_demo && cd ~/medui_demo
./install.sh --demo
```

A new installation without `--demo` asks whether it is live or a demo; `--demo` answers that
for it. With `--yes` (scripts and agents) it is live unless `--demo` is given.

On Windows, `create_medui_wsl2.ps1` asks first whether the installation is live or a demo:
answer `d`, and the demo gets an instance (`medui_demo`), folder and ports of its own.

What `--demo` does, besides an ordinary installation:
- It asks you to accept Microsoft's SQL Server licence terms ([aka.ms/useterms](https://aka.ms/useterms)),
  once. SQL Server Express is free; its usage reports to Microsoft are turned off in its settings.
- It starts SQL Server (service `bpsql`, about 1.6 GB to download, up to 2 GB of memory). It has no
  port on the computer: only this installation's containers reach it.
- It downloads medui_demodata into `demodata/`, restores its three databases, and creates a
  read-only login that it writes to `.env` with the server (`BPSDB_HOST=bpsql`). A private
  copy of the demo data needs a GitHub token that can read it, as for upgrades
  ([operations](operations.md#upgrades)): `MEDUI_GIT_TOKEN`.
- It asks for one password for all the demo users. They log in by name on MedUI's login page:
  Dr Imogen Thistlewood (practice owner), Dr Callum Ravensworth (doctor), Rosalind Quenby
  (nurse), Tessa Wyndham-Lowe (reception) and others.
- It brings the data's dates up to today, so results, visits and bookings look recent.

Afterwards, `./medui.sh demo` shows the demo data, `./medui.sh demo refresh` brings the dates
up to today again (before a demo or a recording), and `./medui.sh demo password` sets a new
password for the demo users. When a MedUI release says the demo data has changed,
`./medui.sh demo update` downloads it and restores it in place of the demo databases (MedUI's own
data is kept), then asks for the demo users' password again and brings the dates up to today.

**A demo stays a demo.** MedUI keeps Best Practice's patient and user numbers in its own
database, with no record of which server they came from. So `install.sh` won't turn an existing
installation into a demo, and on a demo `./medui.sh bp` refuses: demo records would attach to
whichever real patients have the same numbers. For BP, use an installation of its own. A demo
and a live installation can share a computer (their own folders, names and ports); only one
can have HTTPS on port 443, and `./medui.sh use` switches which one runs.

## Updating MedUI

In the MedUI folder, `./upgrade.sh` does the whole update: it shows what's new, backs
up the database, settings and app data, builds the new version while the current one
keeps running, then upgrades the database, lists the seed changes for you to accept,
and starts MedUI. `./upgrade.sh --dry-run` shows the plan; `--to <tag>` picks a
release. If a step fails, it prints the commands that put the previous version back.
On Windows, `scripts/windows/upgrade_medui_wsl2.ps1` can also save a snapshot of the
whole WSL instance first ([Windows](../scripts/windows/README.md)).

The version shown at the foot of each page should then match the release. The steps by hand,
and the token a private copy needs: [operations](operations.md#upgrades). Prompts or workflows
you have edited are kept when the seeds are updated: [seed data](seed-data.md#after-an-upgrade-seed-resync).

## When something goes wrong

`./medui.sh status` shows what is running and its health, `./medui.sh logs` the app's recent
output, and `./medui.sh support` a summary to copy into a question, with no data or secrets.
Logs can contain patient details: share the error line, not the whole log.

[Troubleshooting](troubleshooting.md) has the symptoms and fixes, including every page giving a
500 error after `.env` was replaced or edited
([the database password](troubleshooting.md#set-the-database-password-to-the-one-in-env)).

## More help

- [Installing MedUI](install/README.md): the four installation recipes
- [Troubleshooting](troubleshooting.md): symptoms and fixes, the Windows installer,
  administrator access, starting fresh
- [Operations](operations.md): backups, restore and upgrades
- [HTTPS](https.md): access from workstations, certificates, trusting the MedUI root
- [OCR](ocr.md): LiteParse details
- [Seed data](seed-data.md): what the starter pack contains
