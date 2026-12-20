# First-login order for Teacher / HOD / Dean — handoff

## 2026-12-14 - Dean and HOD import email

Admin and Dean account imports reuse an authenticated SMTP connection per batch and send one private message per new user. The eight-second cutoff was removed. After a rejection the next recipient gets a fresh connection. The import reports SMTP acceptance and retains the one-time fallback for unconfirmed messages. No schema or configuration change is required.

The mailer includes Date and Message-ID headers. For Outlook delivery issues, check the sender's bounce report and ask the recipient's Microsoft 365 administrator for a message trace. SMTP acceptance alone cannot confirm inbox placement. Sending remains synchronous and large or slow imports may still exceed the host's request timeout.

SQLite and simulated SMTP checks passed (11 tests across test_mailer, test_dean_school_import, test_hod_dean_mail_delete and test_hod_dean_preview). Live mailbox delivery was not tested.

## What changed
The one-time setup now runs in this order for **Teacher, HOD and Dean** (students are unchanged):

| Step | Teacher | HOD / Dean |
|---|---|---|
| 1 | Photo (`/setup/photo`) | Photo (`/setup/photo`) |
| 2 | Replace the temporary password (`/change-password`) | same |
| 3 | Confirm e-mail with a code (`/setup/email`) | HODs verify e-mail and claim scope at `/hod/onboarding`. Deans finish `/dean/onboarding` by verifying e-mail and add HODs later from My HODs. |
| 4 | Authenticator app — only if the role is in `AUTHENTICATOR_ENFORCE_ROLES` | same |
| 5 | Teacher Assignment Setup (`/teacher/assignment-setup`) | — |

Previously a teacher did e-mail → password → authenticator → photo, HOD/Dean did password → onboarding → authenticator with no photo step.

## How it works (`feedback_system/auth.py`)
- `_pending_first_login_step(user)` returns the first unfinished step among photo / password / email. The sign-in gate (`_enforce_account_setup`) now handles all three roles with it, then runs `_authenticator_gate`.
- Every step page also refuses to be reached early (typing the URL): `setup_email`, `verify_email`, `change_password`, `setup_authenticator`, and `hod.onboarding` / `dean.onboarding` redirect to the earlier pending step.
- `users.first_login_complete` now means **"photo step done"** for all three roles (teachers were already grandfathered to 1 by migration v20). HOD/Dean accounts that already finished onboarding (`onboarding_complete=1`) count as photo-done, so existing HOD/Dean are not sent back. **No schema change.**
- Step 5: the gate sets `session['first_login_flow']` whenever it sends a teacher/HOD/Dean to a setup step. When nothing is pending any more, the next GET by a teacher lands once on Teacher Assignment Setup; after authenticator enrolment the backup-codes "continue" button goes there too. The flag lives in the session only.
- Step labels ("Step 2 of 5 · One-time setup") count the authenticator step only when it applies to the role.
- `REQUIRE_ACCOUNT_SETUP=false` still skips the photo and (teacher) e-mail steps, as before.

## Deployment note
The authenticator step is **not** part of first login for Teacher/HOD/Dean unless enforcement is switched on (default is students only). To include it, set `AUTHENTICATOR_ENFORCE_ROLES=student,teacher,hod,dean` (optionally `AUTHENTICATOR_GRACE_UNTIL`) and `TOTP_ENCRYPTION_KEY`.

## Limits / decisions
- A teacher who logs out part-way through and signs in again completes the steps in order, but the one-time landing on Assignment Setup is only guaranteed within the session that started the flow; the page stays reachable from the dashboard.
- A HOD/Dean whose onboarding an admin later resets (`onboarding_complete=0`) and who never had the flag set will see the photo step once more.
- Teachers whose password an admin resets (still grandfathered) go password → landing on Assignment Setup once.

## Tests
`tests/test_first_login_phase2.py` (rewritten for the new order; new HOD/Dean, authenticator-order and no-skipping-ahead tests) and `tests/test_account_setup.py` (two teacher tests updated).

### HOD invitation after email correction

Admin HOD edit, Dean assigned HOD edit and admin photo email edits rotate the temporary password for active HODs with incomplete onboarding and must_change_password=1 on a changed address. Save the hash and clear stale reset codes before sending only to the new address. Personal passwords are preserved. Existing role, scope and CSRF checks apply. Admin or Dean can choose Edit → Resend login details → Save changes for an already corrected address or failed delivery. A failed send leaves the old password invalid. No automatic backfill. SMTP acceptance does not confirm delivery.
Deploy admin.py, photos.py, dean.py, both HOD list templates, the shared dialog and hod_edit.js together. Existing mail settings apply. No migration (schema 56).
- python -m pytest -o addopts= -q --tb=short tests/test_edit_hod_details.py tests/test_admin_change_email.py passed 11 before transaction cleanup.
- python -m pytest -o addopts= -q --tb=short tests/test_edit_hod_details.py tests/test_admin_change_email.py tests/test_dean_add_one_hod.py tests/test_dean_school_import.py tests/test_admin_hod_dean_page_layout.py tests/test_hod_dean_mail_delete.py tests/test_mailer.py tests/test_admin_teacher_emails.py -rs passed 48 after cleanup with no skips or errors.
- node --check feedback_system/static/js/hod_edit.js and git diff --check passed. Tests used SQLite and mocked mail. Live SMTP, PostgreSQL, browser UI and full suite unverified.

### Copy buttons for email credentials and OTPs

Gmail cannot run a clipboard action inside standard HTML mail. New HTML messages link to GET /email-copy. Pressing a button redeems the link once via CSRF-protected POST. The same page can copy both login fields. Clipboard denial selects the text for manual copy. The plain message and standard authentication checks remain unchanged.

Deploy auth.py, mailer.py, email_copy.py, schema.py, email_copy.html, email-copy.css and email_copy.js together. Startup migration 57 adds email_copy_links and an expiry index. Configure APP_BASE_URL to the trusted HTTPS portal origin. Vercel falls back to VERCEL_PROJECT_PRODUCTION_URL or VERCEL_URL. Without a trusted HTTPS base, mail still contains selectable text. Existing emails are unaffected.

Treat the link as confidential. Anyone with the full fragment can redeem it before first use or expiry. Only encrypted values and a key digest are stored. Lifetime is 10 minutes for account details and the stated lifetime for OTPs. Redemption deletes the row. Unused expired rows are purged on later issuance. Link expiry is independent of the underlying code/password, and copying never validates a code. No real messages sent.
- python -m pytest -o addopts= -q --tb=short tests/test_email_copy.py tests/test_mailer.py -rs tests/test_edit_hod_details.py tests/test_hod_dean_mail_delete.py tests/test_student_email_code_login.py tests/test_admin_change_email.py tests/test_admin_init_login.py tests/test_email_lock_stepa.py passed 64, skipped 1 retired email-lock race at test_email_lock_stepa.py:90.
- python -m pytest -o addopts= -q --tb=short tests/test_email_copy.py tests/test_mailer.py -rs passed 9 including subsequent isolated SQLite v56 upgrade, repeated migration and Vercel fallback tests.
- node --check feedback_system/static/js/email_copy.js and git diff --check passed. Local Chrome at 390px with simulated clipboard verified exact synthetic values, denied access and clearing. Actual Gmail, production SMTP, PostgreSQL and full suite unverified.
