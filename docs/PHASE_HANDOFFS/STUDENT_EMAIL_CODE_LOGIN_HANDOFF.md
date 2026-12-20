# Student sign-in by e-mailed code and "Trust this device"

## Email OTP fallback

As of 2026-12-07 the student dialog offers direct Microsoft login and a separate college email option. Only a unique active student with an exact alphanumeric roll at adityauniversity.in and no conflicting address or linked roll qualifies. A successful OTP login confirms the contact address and grants the existing time-limited enrollment proof. It never creates or replaces a Microsoft binding. Previously trusted cookies cannot start a session. The feedback Authenticator requirement still applies.

Configure MAIL_USER and MAIL_APP_PASSWORD in the server environment for delivery. Missing mail credentials disable email sign-in outside tests. Test mail delivery with a controlled college mailbox before rollout. The fallback requires access to that mailbox and can remain unavailable to a student locked out of their college mail.

The send and verify routes require CSRF. Requests are limited separately by browser and address over 15 minutes. The send limits are 20 per browser and five per address. Verification limits are 40 per browser and ten per address. Each code lasts ten minutes, allows five wrong guesses and has a 60-second resend cooldown. A new code replaces the previous code. The browser challenge participates in the stored HMAC. A PostgreSQL user-row lock or SQLite immediate transaction serializes issuance and consumption. Mail delivery occurs after the transaction releases its lock.

Synthetic verification passed 94 cases on each of SQLite and PostgreSQL with zero failures or skips. Two simultaneous verification attempts produced one authenticated session. The feedback harness confirmed shared-IP login, Authenticator and CSRF gates, deactivation, closure, eligibility and one completion with one anonymous response group under concurrent submission. Mail and Microsoft were mocked. Live delivery, the deployed UI and the full repository suite remain unverified.

Workspace commands with BACKEND set to sqlite or pg:

    work/verified-env/Scripts/python.exe -B -u work/ms_select.py BACKEND suite tests/test_student_email_code_login.py tests/test_student_microsoft_login.py tests/test_microsoft_provisioning.py tests/test_student_mail_hint.py
    work/verified-env/Scripts/python.exe -B -u work/otp_feedback.py BACKEND check

## Directory provisioning

As of 2026-12-07, students may link on first Microsoft sign-in without Graph provisioning or an email code. After token validation the app checks the signed `upn` or, when absent, `preferred_username` against the college's confirmed exclusive roll-based sign-in convention. First linking depends on college control of those mutable names. The token's email field alone cannot establish a link. Guest indicators, conflicting bindings, duplicate rolls and inactive records prevent linking. A successful link records the tenant/object pair, roll and official college contact address. Subsequent logins resolve the immutable pair against the active record and its linked roll.

Local verification on 2026-12-07 passed 82 tests per engine using synthetic SQLite and PostgreSQL databases. The shared-IP first-login harness also confirmed Authenticator and CSRF enforcement, ineligibility and closure checks, one completion and one answer group under duplicate submission, and deactivation. Microsoft was mocked. The live tenant and full suite were outside the run.

Workspace commands for each BACKEND (`sqlite` and `pg`):

    work/verified-env/Scripts/python.exe -B -u work/ms_select.py BACKEND suite tests/test_student_microsoft_login.py tests/test_microsoft_provisioning.py tests/test_student_email_code_login.py tests/test_student_mail_hint.py
    work/verified-env/Scripts/python.exe -B -u work/direct_feedback.py BACKEND check

The following Graph procedure is optional for advance provisioning.

1. Apply the existing startup migrations through version 37. Version 36 stores the unique directory identity and session revocations. Version 37 stores the linked roll. Earlier bindings can complete linking on sign-in when both the object and college sign-in name match.
2. On a restricted administrative host set the existing database target explicitly with `DATABASE_URL`, `SUPABASE_DB_URL` or `FEEDBACK_DB` in that precedence order. Configure `MICROSOFT_TENANT_ID` with the same college GUID as the web app. Use a separate tenant application with admin-consented Microsoft Graph application permission `User.Read.All`. Supply `MS_PROVISION_CLIENT_ID` and `MS_PROVISION_CLIENT_SECRET` only to the provisioning process. Keep them out of the login app, command arguments, logs and source control.
3. Run `python -m feedback_system.provision_students` from the repository root. This reads the roster and queries Microsoft Graph for each exact UPN. Protect the preview as student data. Check the target, student IDs, rolls, object IDs, statuses and review fingerprint. Only enabled member accounts with matching UPNs qualify. Alphanumeric rolls preserve leading zeros. Invalid or duplicate rolls, guests, missing users, duplicate object IDs, and conflicting email or identity assignments require review.
4. After approval run `python -m feedback_system.provision_students --apply REVIEWED_SHA256`, replacing the placeholder with the preview fingerprint. The command repeats the comparison, rejects a changed batch, rechecks the roster under a write lock and commits ready matches together. It records the official college address as verified for account contact and recovery. No network calls occur under the lock. Rerun the preview to confirm matches now show as verified.
5. Repeat after new admissions. Investigate conflicts with college IT. The command never automatically replaces an existing object or disables an existing binding. Suspend the affected local account during a disputed reassignment. Re-enable it after the college resolves ownership and the binding is reviewed. Directory outages and throttling stop a run before any writes. Retry with a new preview. There is no continuous directory sync.

The web app retains its existing tenant-specific OAuth credentials. Existing Authenticator enrollment policies can lead to setup before dashboard access. Login requires no email code. Email-based lost-device recovery remains separate from session creation. Previously issued student sessions retain their configured expiry and logout behavior.

Local verification against the work based on `1991f1d` passed 103 authentication tests per database on SQLite and PostgreSQL. Overlapping follow-up selections passed 74 login and reconciliation cases and 9 provisioning cases per database, including the command-line preview and approved apply. Both engines passed a populated v36 upgrade, simultaneous shared-IP callbacks, feedback Authenticator and CSRF enforcement, eligibility and closure checks, and concurrent duplicate prevention with one completion and one answer group. Microsoft and Graph responses were simulated. The live tenant and full repository suite remain unverified.

**Date:** 2026-11-29 · **Branch:** `student-email-code-login` (from `main` at `3a08aca`, not deployed, not pushed)

## 1. Goal and decisions

After a student types their college mail ID on the sign-in modal they now choose how to continue:

- **Email me a 6-digit code** (new), or
- **Continue with Microsoft** (unchanged; the typed mail ID is passed as a hint).

On the code screen there is an optional **Trust this device for 30 days** box, unticked by default and labelled
"only on your own phone or laptop". A trusted browser skips the code the next time the same college mail ID is typed.

Owner decisions (2026-11-29): build the e-mailed code plus trusted device (not passkeys); accepted that anyone who can
read a student's college mailbox can sign in with the code, without Microsoft's own sign-in.

## 2. Behaviour

| Step | Route | Notes |
|---|---|---|
| Type mail ID | `POST /student/login` | Must be `name@STUDENT_EMAIL_DOMAIN`. Shows the choice. A valid trusted-device cookie for that same student signs in directly. |
| Send code | `POST /student/login/code` | Only an **active student** whose roll number is the part before `@` gets a code. Same page and message for every well-formed college mail ID. |
| Check code | `POST /student/login/code/verify` | Signs in, sets `users.email` / `email_verified` like the Microsoft sign-in, grants the authenticator-setup proof, optionally trusts the device. |
| Microsoft | `POST /student/login/microsoft` | Starts the existing Microsoft sign-in with a `login_hint`. |
| Remove devices | `POST /student/devices/forget` | Student-only; button on Account security when at least one device is trusted. |

Existing code rules are reused (`verification.py`): 6 digits, 10-minute expiry, 5 wrong guesses destroy the code,
60 seconds between sends, only a keyed hash stored.

Extra limits (per mail ID / per IP, 15-minute window, 15-minute lock): sending 5 / 20, checking 10 / 40.

Trusted devices: random 32-byte token in an HttpOnly, SameSite=Lax cookie (path `/student`, `Secure` in production);
only its SHA-256 hash is stored. 30 days, at most 5 per student. Trust ends on expiry, on "Remove all trusted devices",
when the student is deactivated, and when the authenticator is reset (admin reset or lost-device recovery:
`authenticator.remove_authenticator` / `apply_lost_device_reset` now call `trusted_devices.revoke_all`).
A trusted-device sign-in does **not** grant the authenticator-setup proof, and forms that need the authenticator code still ask for it.

## 3. Files

- New: `feedback_system/trusted_devices.py`, `tests/test_student_email_code_login.py` (38 tests).
- Changed: `feedback_system/auth.py`, `authenticator.py`, `account_security.py`, `mailer.py` (sign-in wording),
  `schema.py`, `import_data.py` (`USER_REFERENCES`), `templates/landing.html`, `templates/account_security.html`,
  `static/css/landing.css` (new classes only), `tests/test_student_mail_hint.py` (typing a mail ID used to redirect
  to Microsoft; now it shows the choice, and the Microsoft hint test posts to `/student/login/microsoft`).

## 4. Schema

Migration **v30** (additive): table `student_trusted_devices(user_id → users ON DELETE CASCADE, token_hash UNIQUE,
created_ts, expires_ts, last_used_ts)` plus an index. Migration **v31** additively restores the same table and index if a
database was recorded at v30 without them. The table is listed in `import_data.USER_REFERENCES`, so an imported-timetable
deletion keeps a student account that still has an unexpired trusted device (same treatment as e-mail codes and authenticators).
No new dependency, no new environment variable. **Mail must work:** `MAIL_USER` and `MAIL_APP_PASSWORD` (see `DEPLOY.md`).

## 5. Privacy and security checks

- Feedback anonymity is untouched: no answer, submission or completion table is read or written.
- The code form cannot be used to find out which roll numbers exist (same page, same message, same limits; a mail
  failure is only logged). Not hidden: timing, because a real student's request also sends an e-mail.
- Tests cover: wrong/expired/reused code, 5-guess destruction, per-ID guess limit, code of one student on another,
  CSRF, mail already on another account, forged / expired / other-student / deactivated trusted-device cookies,
  hash-only storage, 5-device cap, removal, and revocation on authenticator reset.

## 6. Tests

See the "Test results" section of `docs/DEVELOPMENT_STATUS.md` for the exact commands and counts.
`pyotp` and `segno` are not installable in the build sandbox; throwaway stand-ins kept outside the repository were used.
Browser check (headless Chrome, 390 px and 1280 px, real Flask server, mail captured): mail ID → choice → code → trust →
signed in, then logout and typing the mail ID signs straight in; no JavaScript errors; cookie is HttpOnly, SameSite=Lax, path `/student`.

## 7. Known limitations

- A trusted browser can sign in as that student without a code for 30 days. The checkbox is opt-in and warns about shared
  computers; a lost phone is covered only by "Remove all trusted devices" (needs a sign-in first) or an authenticator reset.
- Not tested against PostgreSQL or a real mail server.
- Signing out does not remove trust (that is the point of the option); there is no per-device list or name, only "remove all".
- `docs/DEVELOPMENT_STATUS.md` → "Student sign-in flow (current)" is older text (it still mentions roll number + password);
  the code already had Microsoft-only sign-in before this change. This handoff supersedes it.

## 8. Deployment

Restart the local Flask app or deploy the release; migrations v30 and v31 run on start-up. V31 repairs a database already
stamped v30 if the trusted-device table is missing. Confirm `MAIL_USER` / `MAIL_APP_PASSWORD` are set on the live site first.
Passkeys (option C) were not built.

## Student account-security follow-up (2026-11-29)

- The student Password menu item is removed, and direct GET/POST requests to `/change-password` redirect to Security.
  Staff password changes and student forgotten-password recovery are unchanged.
- Security offers **Change authenticator app** to students with an active authenticator. The current six-digit TOTP must
  verify; backup codes are not accepted. On success, the old authenticator and backup codes are replaced atomically by
  a pending enrollment, trusted devices are revoked, and the student must finish setting up the new authenticator.
- Lost-device recovery remains the separate backup-code recovery flow. No schema change is needed.
- `python -m pytest -q tests/test_student_email_code_login.py tests/test_student_mail_hint.py tests/test_student_microsoft_login.py tests/test_import_delete.py`: 71 passed. Python syntax compilation and `git diff --check` passed.
- Broader existing password/authenticator modules were attempted but had 4 failures and 56 errors because their fixtures lack seeded student/staff accounts in this checkout; those legacy results are unverified.

## Student lost-device recovery follow-up (2026-11-29)

- The backup-code recovery form no longer asks students for a current password. Staff still provide their current password.
- If students have no backup code, their verified college e-mail code or Microsoft sign-in can remove the lost authenticator without creating or changing a password. Staff retain the existing new-password step.
- Successful student recovery sends the student back to passwordless student sign-in and requires authenticator re-enrollment. No schema change.
- Added self-contained regression coverage for all three student recovery paths and for the staff password field. Test results are recorded after verification.

## Missing student record during sign-in (2026-11-29)

After Microsoft verifies the college email, `/student/sso/callback` uses the existing active-student lookup. If the roll number has no active match, the login page tells the student to ask their department to check the roll number. The email-code page also explains how to get help if a code never arrives. Its public response stays the same for every well-formed college address.

Deploy the application changes to publish the wording. No schema or configuration change is required for the message. AADSTS50011 occurs at Microsoft before the callback. Start a new sign-in from the site whose callback URL is registered in Entra.

Verification used the bundled Python with `PYTHONPATH` pointing to the existing temporary test packages. The first sandboxed run could not read pytest. With access to those packages:

- `python -X utf8 -m pytest -q tests/test_student_microsoft_login.py tests/test_student_email_code_login.py tests/test_student_mail_hint.py` passed all 67 tests. Microsoft responses and mail delivery were simulated.
- `python -X utf8 -m pytest -q tests --maxfail=5 --tb=line -o addopts=` stopped with 5 failures and 1 skip in 8.59 seconds. Four account-setup tests could not find a student fixture. The teacher password-change test could not find the expected CSRF token. Remaining tests did not run.


## 2026-12-06 — Microsoft student security verification

The startup migration runner applies v36. Existing students begin with a null directory binding and prove their college mailbox once to link a Microsoft tenant and object ID. Importing by roll number does not establish that binding. Check college mail delivery and tenant signing-key access before enabling the updated flow. A directory account replacement requires identity review before changing a binding.

Microsoft login checks the signature, tenant, issuer, audience, authorized party, subject, nonce and validity times. Student Microsoft setup and recovery also check the bound object. Browser and verified-identity throttles isolate normal Microsoft login failures on shared networks. Mailbox and recovery IP limits continue to apply. GET logout displays confirmation and a CSRF-protected POST revokes the session. Reauthentication revokes its predecessor.

Synthetic checks on SQLite and PostgreSQL each passed 43 Microsoft login cases, followed by three passing logout and renewal checks after the session rotation change. The broader login and OTP selections passed 108 cases on SQLite and 113 on PostgreSQL as cases were added during verification. Counts overlap. Both engines upgraded a populated v35 fixture twice and preserved the original student. Real Microsoft login, tenant policy, mail delivery, deployment cookies, the full repository suite and production capacity remain unverified.

## Protected feedback email fallback

The signed-in student can request a separate feedback code at /student/verify-code. The authenticator remains the default. This option requires existing authenticator enrollment and a verified college mailbox. A successful code grants the existing feedback-session permission. Eligibility, closure and duplicate checks still run during submission.

Verification used the local synthetic fixture runner with the following commands for each backend (sqlite and postgres).

    python work/ms_select.py BACKEND suite tests/test_student_email_code_login.py tests/test_student_microsoft_login.py tests/test_microsoft_provisioning.py tests/test_student_mail_hint.py
    python work/email_feedback_probe.py BACKEND check
    python work/otp_feedback.py BACKEND check

The regression suite passed 96 tests on each engine. Delivery used a mock inbox. Live mail delivery requires the existing SMTP configuration.

The email code entry form now uses the same success animation as the authenticator. Both methods generate a separate random display ID for the animation. A local headless Chrome test with simulated server responses verified retry after an invalid email code, six animation tiles after acceptance, and navigation to the form. The SQLite run of tests/test_student_email_code_login.py with -k feedback_email passed both selected tests.

### Copy symbols in HTML email

Shared code boxes and HOD/Dean onboarding credentials now show a decorative copy symbol outside each selectable value. Use the mail app's Copy action. No scripts, extra links, plain text changes, migrations or authentication changes. Deploy mailer.py for new messages.
- python -m pytest -o addopts= -q --tb=short tests/test_mailer.py tests/test_student_email_code_login.py tests/test_hod_dean_mail_delete.py tests/test_admin_change_email.py tests/test_form_open_mail.py tests/test_form_open_mail_wizard.py -rs passed 64 with no skips or errors before final spacing adjustment.
- python -m pytest -o addopts= -q --tb=short tests/test_mailer.py passed 4 after spacing adjustment. Checked sample HTML at 390px in Chrome. No live inbox or full suite verification.
