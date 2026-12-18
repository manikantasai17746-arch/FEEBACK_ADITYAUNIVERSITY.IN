# E-mail to students when the HOD opens feedback forms

Implemented on 2026-12-18 from `0c83215`.

## Behaviour

- When a Head of Department opens feedback forms, each eligible student gets one e-mail ("Your feedback matters"): the forms of their semester "are now open" (the mail never says who opened them), the submission date, the anonymity promise and a **Give feedback** button to the portal landing page.
- The greeting is the student's **roll number** (upper-cased), never the name: `Dear 23B21A0512,`. With no roll it reads `Dear Student,`.
- One message per student per semester, however many forms were opened in the same action (a semester has a form per subject and category). The date is the **earliest** deadline among those forms, shown in college time (`APP_UTC_OFFSET_MINUTES`, default +05:30). No deadline: the date box is left out.
- Recipients follow `services.notify_form_published` (the in-app notice): active students of the form's sessions, limited to the frozen eligible list when one exists, never a student who already submitted that form. The address is the roll-number college address; the stored address is used only when there is no roll (same rule as the pending-feedback reminder).

## Where it fires

Only on a first opening (draft to open), after the forms are committed:

| Route | File |
| --- | --- |
| Main, Lab and Second Faculty wizards (`publish: true`) | `hod_feedback.py` (three return sites) |
| `POST /hod/forms/publish-selected` | `hod.py` |
| `POST /hod/forms/<id>/status` with `status=open` on a draft | `hod.py` |

Not mailed, deliberately: reopening a closed form (`/forms/reopen-phase`, `/forms/<id>/status` on a closed form, deadline changes), and anything the **Administrator** opens (`admin.py`). Say if either should also mail.

## Code

- `mailer.forms_opened_email(roll, semester, deadline, link)` and the small `mailer.callout()` box. Same card, helpers and return shape as `pending_feedback_email`.
- `form_open_mail.notify_opened(form_ids)` finds the recipients, sends over one SMTP connection (`mailer.import_sender`) and returns counts only (`recipients`, `sent`, `failed`, `no_email`, `left`). It **never raises**, so a mail problem cannot fail a publication.
- `services.format_deadline_date(iso)` gives the local date (`30 Dec 2026`).
- The JSON of the wizard, bulk-publish and AJAX status routes gained a `mail` key with those counts. The wizard page does not display it yet.
- Audit action `hod.forms.open_mail` records counts only, never who.

## Limits and decisions

- Sending stops after 25 seconds, or after five failures in a row, so a large department cannot run the serverless request out of time. Students left over show as `left`; the HOD's existing **Email pending students** button reaches them. There is no queue and no migration.
- A student can receive more than one mail for a semester if the HOD publishes in separate actions (for example Main on Monday, Lab on Tuesday). There is no stored "already mailed" marker.
- On Vercel with no mail account configured, nothing is attempted (`status: not_configured`).

## Verification

See the "2026-12-18 - E-mail to students when the HOD opens forms" entry in `docs/DEVELOPMENT_STATUS.md` for the exact commands and results. Not exercised: a real SMTP send and the live deployment.
