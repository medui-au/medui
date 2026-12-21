---
title: Logging in and access
area: Getting started
roles: [reception, nurse, doctor, admin]
reviewed: 2026-12-21
related: [patient-search]
---

You log in to MedUI with your **Best Practice** login: choose your name, then type your Best
Practice password. What you can do in MedUI follows your group in Best Practice.

## Who can log in {#who-can-log-in}

The list of names comes from Best Practice's users. A user appears when:

- their group is Practice Manager, Practice Owner, Doctor, Practice Nurse or Receptionist;
- their user record is active; and
- they are set up as **full time** or **part time**. Users set up as **locum** don't
  appear and can't log in.

If someone is missing, check their user in Best Practice (*Setup → Users*). A change there
shows in MedUI's list straight away.

There is also a **local administrator** account, made when MedUI was installed. It works even
when Best Practice can't be reached, for setting MedUI up and fixing problems.

If the Best Practice database connection hasn't been set in the installation's settings file
yet, an administrator who logs in is taken to **Application Setup → Database**, which says what
to add, with a notice at the top. This happens at each login until the connection is set; other
users log in as usual.

## What each person can use {#access}

Your access is set from your Best Practice group each time you log in:

| Best Practice group | In MedUI |
|---|---|
| Practice Manager, Practice Owner | Everything, including **Application Setup** and the administration pages |
| Doctor | Patient files, the day sheet and inbox, and the **AI functions** (AI assistant, scribe, chatbots) |
| Practice Nurse, Receptionist | Patient files, the day sheet and inbox; no AI functions |

To change someone's access, change their group in Best Practice; it applies at their next
login. Your name at the top right opens **My settings**, for your own preferences.

## Your password {#password}

MedUI checks your password against Best Practice and doesn't keep a copy of it. To change it,
change it in Best Practice. Sign out at the top right when you leave a shared computer.

## Wrong passwords {#wrong-tries}

MedUI slows down repeated wrong passwords, so the sign-in page can't be used to guess anyone's
password (yours is your Best Practice password).

- **For one name:** five wrong tries in 15 minutes are fine. After that, each try waits a little
  longer after the last wrong one: 15 seconds, then 30, then 60, up to 5 minutes. The page says how
  long. A right password starts the count again.
- **From one computer:** 20 wrong sign-ins in an hour, whatever the names, and that computer can't
  sign anyone in until the oldest of them is an hour old.
- While you are asked to wait, MedUI doesn't check the password at all, so it never reaches Best
  Practice.
- When an administrator signs in after several wrong sign-ins since their last visit, a notice
  says how many and from how many computers. The [sign-in log](help:logging-in.sign-in-log) has
  each one.

If you're asked to wait and you didn't get your password wrong, someone else may have tried your
name: tell the practice manager.

## Your recent sign-ins {#your-sign-ins}

**My settings** lists your last ten sign-ins and wrong tries: when, from which computer (its
network address), and whether it was right. If you see one you don't recognise, tell the
practice manager and change your password in Best Practice.

## The sign-in log (administrators) {#sign-in-log}

**Admin → Sign-in Log** lists every sign-in to MedUI, right or wrong, for the last year.

- **Filters:** a period, right, wrong or refused, one user, or one computer. Click an address to
  see only that computer.
- **The totals** at the top count the whole period, and name the computers with the most wrong
  tries.
- **New computer** marks a right sign-in from a computer that person had never signed in from
  before. **Local administrator** marks the local administrator's sign-ins.
- **Refused** means the login guard asked them to wait, and the password wasn't checked.
- **An unknown name** is a name that matches no user. What was typed isn't kept, in case it was a
  password typed in the wrong box.

The log shows what happened; what to do about it is the practice's call. Many wrong tries from one
computer, or a right sign-in from a computer nobody recognises, are worth asking about.

## Two-step sign-in (local administrator) {#two-step}

The **local administrator** can ask for a code from a phone as well as the password. Someone who
learns the password then still can't sign in. It's for the local administrator only: everyone
else signs in with their Best Practice password.

**Setting it up:** My settings → **Two-step sign-in** → **Set it up**. Scan the picture with an
authenticator app on your phone (Google Authenticator, Microsoft Authenticator, 1Password,
Bitwarden or another), then type the 6-digit code it shows. It's on once that code matches.

**Recovery codes:** MedUI then shows ten recovery codes, **once**. Each works one time, in place
of a code from the phone. Print them or write them down, and keep them locked away, not with the
computer. My settings shows how many are left, and can make new ones (the old ones stop working).

**Signing in:** choose the administrator and type the password as usual, then type the code
from the app. The code changes every 30 seconds. A code can't be used twice.

- Five wrong codes and you start again from the password. Ten wrong codes in a row stop the code
  screen for 15 minutes.
- If codes keep failing, check the time on your phone is set automatically. The server's clock
  matters too.
- **Lost your phone:** sign in with a recovery code, then turn two-step sign-in off and set it up
  again on the new phone.
- **Lost the phone and the recovery codes:** someone with access to the server can turn it off
  for that account (`flask data two-step-off <username>`). Then set it up again.

To turn it off, or to make new recovery codes, you type a code from your phone first.

## Help and About {#help-about}

**Help ▾** at the top right opens **Help** (this guide) and **About**, which shows which
version of MedUI is running. Give the version when you report a problem.
