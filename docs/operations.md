# Operations

## The MedUI menu

`./medui.sh` (in the MedUI folder) runs the tasks on this page from a menu, or one at a time:
`./medui.sh backup`, `./medui.sh upgrade`, `./medui.sh reload`... The
[cheat sheet](cheatsheet.md#the-medui-menu) lists them. The commands below are what it runs.

## Backup

PostgreSQL uses the Compose `postgres_data` volume. Container recreation does not
replace this volume. Never run `docker compose down -v` against an installation
whose data you need.

A MedUI backup is the database dump (read back to check it), a copy of `.env`, the
`app_data` volume, the `https` folder when HTTPS is on, and the release it was made by.
`.env` holds `MEDUI_ENCRYPTION_KEY`: encrypted records cannot be recovered without it,
and with HTTPS on, losing the `https` folder means installing a new root on every
workstation ([HTTPS](https.md)). The PIT folder (`./medui.sh pit`) is Best Practice's
share, backed up with the BP server, not here.

```bash
./medui.sh backup      # now, into backups/<date>-<version>-manual/ on this computer
./medui.sh backups     # list them, and the nightly backup's settings
```

`./upgrade.sh` makes one before every upgrade. A backup on the same computer is not
enough: if the computer fails or is encrypted by ransomware, its backups go with it.

### Nightly encrypted backup to a network share

```bash
./medui.sh backup-setup          # once: share, who keeps older copies, time, key, first backup
./medui.sh backup-setup status   # what is set up
./medui.sh backup-setup off      # stop it (files on the share and the key in .env stay)
```

Each night MedUI makes the backup above, encrypts it into one file,
`medui-<installation>-<date>-<time>-<version>.tar.age`, and copies it to a shared folder
on another computer, such as a NAS, with a `.sha256` file beside it. It keeps the last
two nightly backups on this computer as well.

- **The share** is connected only while the backup runs (in `/etc/fstab` with `noauto`;
  a systemd timer, `medui-backup-<installation>`, mounts it, runs the backup as your user
  and unmounts it). Its login and password are in `/etc/medui/<installation>_backup.credentials`,
  readable by root only. A night the computer was off runs at the next start-up.
- **The key.** Backups are encrypted with [age](https://age-encryption.org) to a key pair
  made at setup. This computer keeps only the public half (`BACKUP_AGE_RECIPIENT` in
  `.env`), which can lock backups but not open them. The private half
  (`AGE-SECRET-KEY-1…`) is shown once: keep it in the practice's password manager, or
  printed and locked away. **Without it no backup can be opened**, by anyone. Someone who
  takes this computer or the share can't open the backups either.
- **Who keeps older copies.** Anything this computer can delete, an attacker on it can
  delete too, so older copies are safest kept by the share itself:
  - *The share keeps versions* (the default): MedUI only adds files, never renames or
    deletes, so a login that can only write is enough. The NAS keeps older versions out of
    this computer's reach, by snapshots or by a versioned backup to another drive, and
    clears old files from the share (below).
  - *MedUI keeps the set*: 7 daily, 4 weekly and 12 monthly, in `daily/`, `weekly/` and
    `monthly/`, pruned by MedUI. The login must be able to delete, so these copies are only
    as safe as the share.
- **Checks.** The dump is read back and the encrypted file checked before it leaves. Then
  MedUI reads the copy back from the share and compares its checksum: a copy that differs
  fails the night. A login that can only write can't read it back, so that copy stays
  *checked before sending*; a login that can read and write (with or without delete) gets
  *read back from the share and matched*. **Setup → App Monitor** shows which, and the last
  backup that reached the share, and warns when none has for 36 hours or
  the last night failed (with the reason). On the computer: `sudo journalctl -u medui-backup-<installation>`.
- **Test the key now and then** on a file copied back from the NAS:
  `./medui.sh restore --check <file>`. It opens the backup and reads the dump back, and
  changes nothing.

#### Example: a Synology NAS

1. **A shared folder and a login for MedUI.** Control Panel → Shared Folder: create one (say
   `medui_backup`). Control Panel → User: create a user for MedUI's backups only, with
   *Read/Write* on that folder and nothing else. MedUI only adds files, so you can also take
   away that user's delete rights in the folder's advanced permissions (keep *Create files* and
   *Write*); the versions on the other drive are what keep older copies safe either way.
2. **Versions on another drive.** Hyper Backup: a task that backs up the `medui_backup`
   folder to another drive (a second volume or a USB drive), scheduled about two hours after
   MedUI's backup, with rotation (for example *Smart Recycle*, or 30 daily and 12 monthly
   versions). Hyper Backup copies; it never removes anything from the folder.
3. **Clear the folder.** Control Panel → Task Scheduler → Create → Scheduled Task →
   User-defined script, daily, run as a user that may delete there:
   `find /volume1/medui_backup/ -name 'medui-*' -mtime +14 -delete`
   (14 days stay on the share; older ones are in Hyper Backup's versions.)
4. **On the MedUI computer:** `./medui.sh backup-setup`, share `//<NAS>/medui_backup`, the
   MedUI user, answer **1** (the share keeps versions).

To restore, open the version you want in Hyper Backup Explorer, copy the `medui-….tar.age`
file and its `.sha256` to the MedUI computer, and use `./medui.sh restore` (below).

**Other NAS brands:** the same three parts. A login that can write to one folder; older
versions kept by the NAS where that login can't reach them (snapshots, or a versioned backup
to another drive); and, if those copies stay in the folder, a clean-up on the NAS.

### By hand

```bash
mkdir -p backups
chmod 700 backups
(umask 077; docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > backups/medui.dump)
```

The brackets keep `umask 077` (dump readable only by you) to that one command. Left
set in the shell, it makes files from a later `git pull` unreadable to the app. Copy
`.env`, the `https` folder and the `app_data` volume as well. A Docker volume alone is
not a backup.

## Restore

```bash
./medui.sh restore --check <file or folder>   # opens it and reads the dump back; changes nothing
./medui.sh restore <file or folder>           # replaces this installation's data with it
```

`<file>` is a `medui-….tar.age` from the share (it asks for the key, or `--key-file FILE`);
a folder is one in `backups/`. A restore must run on the **same release** the backup was
made by (the file name says which); it refuses another. It:

1. makes a safety backup of what is there now, into `backups/<date>-<version>-before-restore/`;
2. stops the app and the reader, recreates the database and restores the dump, and restores
   the app data and the `https` folder;
3. takes from the backup's `.env` only `MEDUI_ENCRYPTION_KEY` and `SECRET_KEY`, which the data
   needs; this computer's own settings (ports, addresses, BP connection, database password,
   PIT folder) stay, and those that differ are listed by name;
4. switches messaging and PIT export off until you have checked the restored MedUI, and
   starts the app.

Then check: log in, the practice's settings, and a patient's record. Switch messaging and PIT
back on (`./medui.sh features`), and set up the nightly backup on this computer.

**On a replacement computer:** install the release the backup was made by, with its
installation recipe (`git checkout v<version>` after cloning, before `./install.sh`), then
restore, then `./upgrade.sh` to the current release. Rehearse this once on a spare computer
before you need it.

**By hand**, into a new, empty database only:

```bash
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error --no-owner --no-acl' < backups/medui.dump
```

This deliberately does not drop existing tables. Restore the encryption key and any app
files before starting the restored app, and keep it disconnected from outbound
messaging/PIT until its configuration is checked.

## Upgrades

`./upgrade.sh` runs the steps below in order, with a verified backup into
`backups/<date>-<version>/` (database dump, `.env`, app data) and a confirmation before
anything changes; `--dry-run` shows the plan. It builds the new image before stopping
the app, keeps the previous image as `<project>-app:previous`, and if a step fails it
prints the exact commands to put the previous version back, with the backup only if the
database had changed. The new image gets a trial start while the current version is still running.
If the [PIT folder](setup-guide.md)'s share isn't answering, it is disconnected (with `sudo`) and tried once more;
the upgrade goes on without it if need be, and ends by saying how to connect it again.
Once it knows the new version, it carries on with that version's own `upgrade.sh` ("Continuing
with … upgrade script"), so steps a release adds run in the upgrade that brings it.
The repository is public, so the fetch needs no login. Only an installation cloned from a
private copy (a private fork, say) needs a GitHub token with read access. Git asks for it: the
username, then the token at the password prompt. Or give it for that one run without it reaching
your shell history:

```bash
read -rsp 'GitHub token: ' MEDUI_GIT_TOKEN && export MEDUI_GIT_TOKEN && ./upgrade.sh; unset MEDUI_GIT_TOKEN
```

`upgrade.sh` passes it to git through a temporary helper; it isn't written to disk or to a
command line. `--dry-run` fetches too, so at git's prompt you type the token once for the dry
run and again for the real run. To type it once, set `MEDUI_GIT_TOKEN` and run both before
`unset`. The Windows wrapper (`upgrade_medui_wsl2.ps1`) asks for it itself.

By hand:

1. Take and verify a backup.
2. Stop the app, leaving the database running: `docker compose --profile app stop app`.
3. Build the new app image: `docker compose --profile app build app`. The code is
   built into the image, so after `git pull` a restart alone keeps running the old code.
4. Run `docker compose --profile app run --rm app flask --app wsgi db upgrade`, then
   `docker compose --profile app run --rm app flask --app wsgi install defaults` (adds
   settings new in the release; never changes existing ones).
5. Bring the seeded prompts and workflows up to the new release, after checking
   the dry-run list (see [seed data](seed-data.md#after-an-upgrade-seed-resync)):
   `docker compose --profile app run --rm app flask --app wsgi install resync-seeds --dry-run`,
   then the same without `--dry-run`.
6. Start the app (`docker compose --profile app up -d app`) and verify `/health`,
   login, and the changed features.

The Compose database image tracks supported PostgreSQL 17 patch updates.
Major PostgreSQL upgrades require a separate dump/restore or `pg_upgrade` plan;
do not just change the major image tag on an existing volume. LiteParse source is
pinned to a commit; review/test updates before changing the pin.

The `/health` endpoint checks the web process only. Monitor database health and
perform a real synthetic OCR check separately.

## Removing an installation

**This deletes the installation's data for good.** The simplest way is the menu, in the
installation's folder:

```bash
./medui.sh remove
```

It shows the installation, its folder and ports, whether it reads Best Practice, and the other
MedUI installations on the computer (which it doesn't touch). It offers a backup first, and
moves it and any earlier backups out of the folder, to `~/medui_removed/<name>-<date>/`. Then
it asks you to type the installation's name, does step 1 below, checks nothing of it is left in
Docker, and deletes the folder last. On WSL2 it prints the Windows commands that remain (the
HTTPS firewall rules; and the whole instance, when no other MedUI is in it).

By hand, take a backup first if you might need it (see [backup](#backup)). Run these as the
install user, from the installation's folder.

1. Stop MedUI and delete its containers, its database and app-data volumes, and the app and
   OCR images it built:

   ```bash
   docker compose --profile app --profile ocr --profile https --profile demo down -v --rmi local
   ```

   Each `--profile` brings in a part that may be installed: OCR, HTTPS, and a demo's SQL Server
   with its demo databases. One that isn't installed is simply skipped, so the same command
   removes any installation completely. Leave one out and that part stays behind: its container
   keeps running and keeps the network in use. The SQL Server image stays until step 3.

   With an installation made with `--name`, this takes the project name from `.env`, so run
   it from that installation's own folder. Other MedUI installations on the same computer
   are not touched.
2. Delete the folder, which includes `.env` and, with HTTPS, the `https` folder holding the
   MedUI root's key. Replace `~/medui_os` with the installation's folder:

   ```bash
   cd ~ && rm -rf ~/medui_os
   ```

3. Optional, to free space: delete the images that remain. These are the PostgreSQL and
   Caddy images it downloaded, and after an upgrade the `<project>-app:previous` image that
   `./upgrade.sh` keeps. `docker image ls` lists them; remove MedUI's by name with
   `docker image rm`. `docker image prune -a` removes **every** image no container uses, so
   use it only when no other Docker work runs on this computer.

Left in place:

- **Docker, git and curl**, which the installer added from Ubuntu's repositories. Remove
  them with `apt` only if nothing else on the computer uses them.
- **Workstations' trust in the MedUI root**, if HTTPS used one (`install.sh --https` without
  your own certificate). The root's key is gone with the folder, so nothing new can be
  signed with it, but workstations still list it. To remove it on Windows, open
  `certlm.msc` (or `certmgr.msc` if it was installed for one account only), go to *Trusted
  Root Certification Authorities → Certificates* and delete *MedUI HTTPS root for …*.
  [HTTPS](https.md) covers other systems.
- **Windows firewall rules** from `open_medui_https_port.ps1`, on WSL2. In an administrator
  PowerShell, replace `medui` with the instance name:

  ```powershell
  Get-NetFirewallRule -DisplayName "WSL2 medui MedUI*" | Remove-NetFirewallRule
  Get-NetFirewallHyperVRule | Where-Object DisplayName -like 'WSL2 medui MedUI*' | Remove-NetFirewallHyperVRule
  ```

- **A WSL2 instance made for MedUI.** If MedUI was its only use, removing the whole instance
  replaces steps 1–3: see [removing it](../scripts/windows/README.md#removing-it).
