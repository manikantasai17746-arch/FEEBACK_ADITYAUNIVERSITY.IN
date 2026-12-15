# Admin teacher photos (college Excel import) — handoff

## Teacher Master Import

After requiring photos, `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py --tb=short` passed 8 and `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py tests/test_photos_phase1.py tests/test_admin_teacher_emails.py tests/test_photo_import_missing_list.py --tb=short -rs` passed 45 with no skips.

Admin → Teachers → Teacher Master Import (/admin/teachers/import) uses the existing blank employee photo XLSX template. Use a single sheet with unchanged headings, up to 5,000 rows within the configured upload size. Employee ID, name and official email are required. Each new teacher requires an embedded JPEG or PNG. A missing photo rejects the whole batch with the row number. Designation is optional. Existing teacher IDs are skipped. Duplicate IDs or emails in the sheet and conflicting accounts block the batch. The admin-only CSRF-protected import creates records before enrolment, without passwords sent, student data or changes to faculty sign-in. Match employee IDs exactly in later timetables.

Back up before deploying. Run startup migration 51 before serving imports or timetable deletion. The users.teacher_master flag protects newly created master records from unused-account cleanup. Existing records default to zero. No backfill or new dependencies. Synthetic SQLite tests only. PostgreSQL, production and the full suite were not tested.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py --tb=short` passed 6 initially and 7 after adding photo rollback coverage.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_teacher_master.py tests/test_hod_semester_import.py tests/test_import_delete.py tests/test_photos_phase1.py tests/test_admin_teacher_emails.py tests/test_photo_import_missing_list.py --tb=short -rs` passed 72 initially, then 73 with no skips.
- `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/master_ui.py` (temporary Chromium check) confirmed navigation and control widths at 1440px and 390px. Uploads were tested through Flask.

## Access code e-mail sending removed, 2026-12-15

The system no longer e-mails the permanent access code to teachers. Removed: `_send_access_code` and the `/admin/photos/access-codes/<uid>/send` route, the automatic send during the photo import (`apply_emails_and_send_codes` is now `apply_emails` and only saves addresses), `mailer.access_code_email`, and the Send/Resend/Send selected controls with their batch JavaScript. The admin directory is now **Teacher emails** at `/admin/photos/teacher-emails` (route `photos.teacher_emails`; edit endpoint `/admin/photos/teacher-emails/<uid>/email`). It lists active teachers and lets the admin search, filter by email status (Email saved, No email, Invalid email, Test address) and correct an address. The import result key `codes` is now `emails` and no longer reports sent or failed counts. Assets and template were renamed to `admin_teacher_emails.*`.

Unchanged on purpose: the stored permanent code (`teacher_report.permanent_code`), the public report and pending pages that ask for Emp ID plus the code, and the HOD access-code slips (`/hod/pending/access-codes.pdf` and `.zip`). Migration 48 columns `emailed_at` and `emailed_to` stay in the database for history and are no longer written. Old `teacher.access_code.sent` and `.failed` audit rows remain. No migration or dependency change.

Tests: `tests/test_admin_access_codes.py` became `tests/test_admin_teacher_emails.py` (no send endpoint, no mail on import or edit); `tests/test_permanent_access_code.py` now asserts imports save the address and send nothing. The 2026-12-13 section below describes the removed sending and is historical.

## Email updates and permanent access codes, 2026-12-13

Open the admin-only directory at `/admin/photos/access-codes` from Photos or the photo import results. It lists active teachers with employee codes and supports filtering by teacher, employee code, address or send status. The last successful send time is shown in IST. Sent means the mailer accepted the message. Inbox delivery is not tracked. The last failed attempt remains visible after refresh using audit history. No codes are displayed or added to the audit detail.

The email edit and send endpoints are CSRF-protected admin POSTs under `/admin/photos/access-codes/<uid>/email` and `/admin/photos/access-codes/<uid>/send`. Saving an edit marks the address unverified and does not send a message. A confirmed batch runs sequentially from the browser with a separate request per recipient. Keep the tab open. The server rechecks the teacher and saved destination on each request. A failed attempt leaves the previous successful timestamp and recipient intact.

Imports skip incoming example.com, example.org and example.net addresses. Real addresses can replace these saved placeholders. Use **Update existing teacher emails from this file** to change other saved addresses. Blank cells do not erase addresses. When an address changes after the code was previously sent, filter for **Email changed** and confirm a resend to the new address. The existing permanent code remains valid.

### Verification

- `python -m pytest -o addopts= -q tests/test_admin_change_email.py tests/test_photos_phase1.py tests/test_photo_import_missing_list.py tests/test_photo_import_no_limit.py tests/test_permanent_access_code.py tests/test_admin_access_codes.py` passed all 48 tests after correcting the empty-email lookup. The earlier run had 47 passes and one failure in the workbook reader without a Flask context.
- `node --check feedback_system/static/js/admin_access_codes.js` passed. Local `python ../../work/check_codes_ui.py` checked Chrome at 1200, 390 and 320 pixels, selection, confirmation, a partial failure, refresh, editing and sending.
- `python ../../work/pg_photo_check.py --codes` tested a placeholder replacement and resend with PostgreSQL 17.11. `python ../../work/cc_updated_import.py` used 32 synthetic rows with three substituted addresses after parsing. All photos saved, three addresses changed, 29 placeholders were skipped and no message was repeated.
- The local scripts live outside the repository. Email was simulated. The full suite and production delivery were not tested. No schema or dependency changes.

## PostgreSQL audit fix, 2026-12-13

The old batch audit sent the string `bulk` to `audit_log.entity_id`, an integer. PostgreSQL rejected the insert and the next query for employees without photos failed on the aborted transaction. Earlier writes commit separately. Check Admin → Photos before retrying a failed upload.

Use NULL for the batch ID and keep counts in the audit detail. Single uploads and removals use the numeric ID from the matched employee. Photo matching and storage still use Emp.Code. Deploy the application code without a database migration.

- `python -m pytest -o addopts= -q tests/test_photos_phase1.py tests/test_photo_import_missing_list.py tests/test_photo_import_no_limit.py tests/test_permanent_access_code.py` passed all 41 tests on SQLite.
- `python ../../work/pg_photo_check.py` ran a local verification outside the repository with a temporary PostgreSQL 17.11 database and mocked email. The 32-teacher workbook reproduced the failure before the fix and returned HTTP 200 after it. The audit showed 32 saved with no rejected or unmatched photos.
- A second PostgreSQL upload with replacement disabled skipped all 32 saved photos and made no repeat email calls. The single-photo upload and removal audits matched the intended user for an alphanumeric employee code.
- The full application suite and a live production import were not run.

## Blank templates, 2026-12-13

Admins can download `/admin/photos/import/template.xlsx` or `/admin/photos/import/template.csv`
above the upload form. Both files contain S.No, Emp.Code, Emp.Name, Photo, Designation and Email.
The reader matches employees by Emp.Code and ignores the Time Table column in older workbooks.
The workbook formats Emp.Code as text and makes room for pictures. CSV is for preparing text fields.
Save it as an Excel workbook and add photos before uploading. Downloads do not send email or modify accounts.
No migration or new dependency is needed.

### Template checks

- After removing Time Table, `python -m pytest -o addopts= -q tests/test_photos_phase1.py tests/test_photo_import_missing_list.py tests/test_photo_import_no_limit.py` passed all 34 tests, including the six-column template and older photo sheets. Both downloaded files had identical headers.
- The following broader and focused checks ran before the column removal.
- `python -m pytest -o addopts= -q tests/test_photos_phase1.py tests/test_photo_import_missing_list.py tests/test_photo_import_no_limit.py tests/test_faculty_directory.py tests/test_permanent_access_code.py` passed 70 tests. Seven PDF checks skipped because the optional pdfplumber package was unavailable.
- `python -m pytest -o addopts= -q tests/test_photos_phase1.py -k "photo_templates or only_admin_can_reach"` passed both tests with 28 deselected. The Excel test adds a picture, an employee code with leading zeros, a designation and an email, then uses the existing reader.
- Chrome displayed the buttons at 320, 390 and 1160 pixels. Both files downloaded through the Flask test client.
- The full application suite and PostgreSQL were not run.

## What changed
- **Admin → Photos** (`/admin/photos`): list of teachers/HODs/Deans with photo status, search and
  "with / without photo" filter, per-row **Add / Replace** (existing `photos.manage` page) and **Remove**.
- **Admin → Photos → Import** (`/admin/photos/import`): upload the college sheet (`.xlsx`, columns
  S.No, Emp.Code, Emp.Name, Photo, optional Designation and Email). Each embedded picture is matched to its row, then to the
  user by `Emp.Code`, and saved through the existing `photos.save_photo` (JPG/PNG check, resize,
  EXIF strip). Optional "Replace photos that already exist". The result page lists added / replaced /
  skipped / unknown Emp.Code / rejected / rows without a picture. Several sheets per file are read.
- **Teachers can no longer choose their own photo**: `photos.can_manage` is false for a teacher's own
  code; the profile page and the first-login photo step (`/setup/photo`) are read-only and the step now
  just shows the photo and continues. `/photos/me` sends teachers to `/profile`.
- HOD/Dean own-photo upload and HOD on-behalf upload for teachers of the HOD's departments are unchanged.
- No schema change (reuses `employee_photos`). New audit actions: `photo.import`, `photo.delete`.

## Files
`feedback_system/photos.py`, `auth.py` (`setup_photo`), templates `admin_photos.html`,
`admin_photos_import.html`, `setup_photo.html`, `profile.html`, `photo_manage.html`,
`admin_teachers.html`, `base.html` (admin nav "Photos").
Tests: `test_photos_phase1.py`, `test_first_login_phase2.py`, `test_profile_and_second_views.py`.

## Limits / notes
- The admin photo import is exempt from the application's global upload size limit.
- Only pictures anchored to a row with an Emp.Code are used; floating pictures not on a listed row are ignored.
- Emp.Codes with no active teacher/HOD/Dean account are reported, never created.
- Legacy `static/img/teachers/<code>.jpg` still shows when no stored photo exists.
