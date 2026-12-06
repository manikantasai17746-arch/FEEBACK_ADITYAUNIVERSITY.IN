# Semester Lifecycle and Archive Management Handoff
**Date:** 2026-12-06 · **Schema:** v34 → v35 · **Branch:** `semester-lifecycle-archive` (local, not pushed)

## What already existed (reused, not duplicated)
- Term identity: `timetables` carry (academic year, semester, branch); `class_sessions`, `enrollments` and `feedback_forms` hang off it. Forms freeze their context in `snapshot_*` columns.
- Permanent identities: students are `users.username = roll`, faculty `users.username = emp_code`; the import uses `INSERT OR IGNORE`.
- Phases (`phase1`/`phase2`), `feedback_requirements`, form statuses (`draft/open/closed/archived`), import fingerprints (`timetable_imports`), audited delete with e-mail OTP.
- HOD `/hod/performance/compare` (form-pair), HOD/Dean `/comparison`, `analytics.build_teacher_profiles`, `scoring.faculty_scores_for_branches`; `historical_scores` (manual Excel of old scores).
## What was missing
- No semester-level status or archive (only per-form `archived`). `academic_years.is_active` is never set by any code.
- Dean `/historical` was a stub (`comparison_available=False`); no HOD/Dean browser of past terms.
- Import: no archived-term protection, no identity-clash or multi-timetable validation, no self-contained rollback.
- **Defect:** the import's session lookup was not limited to the term being imported, so re-importing an older term attached its students to a newer term's session of the same timetable code, subject and teacher. Fixed.

## Changes
Schema v35: table `semester_lifecycle` (unique per academic year + semester + branch; `status active|archived`, archive/restore who/when/why). **A term with no row is active**, so no back-fill and nothing changes for existing data. Additive only; no deletes.
New: `semester_lifecycle.py` (status, readiness, atomic archive/restore, guards), `templates/admin_semesters.html`, `_history_body.html`, `hod_history.html`, `tests/test_semester_lifecycle.py`.
Modified: `schema.py`, `services.py` (submit, publish validation, `set_form_status`, `save_form`, bulk sessions), `category_forms.py` (create/open/`_open_with_snapshot`), `hod.py` (`/hod/history`, payload check), `dean.py` (`/dean/historical`), `admin.py` (`/admin/semesters*`, import 422 handling), `import_data.py`, `analytics.py` (`term_history`), `__init__.py` (409 handler, config), templates `admin_dashboard`, `admin_import`, `dean_historical`, `hod_performance_compare` (links only).

## Behaviour
- Archive (admin only, per department's semester): blocked while any form is open/draft or a required feedback has no closed form; warns (needs a tick) if a phase has no closed form. All-or-nothing, re-checked inside the transaction, audited. Form statuses and all data are untouched.
- Archived term: cannot open/create/answer feedback (service guards, form save, in-transaction submit re-check, 409 JSON/page), not offered for bulk creation, import into it refused, its import cannot be deleted. Admin can restore (reason required, audited).
- Import: one transaction (rollback on any failure); refuses archived terms, a student in two timetables, a roll/emp code already used by another role. A student still active in an earlier un-archived semester gives a **warning**; set `ENFORCE_ARCHIVE_BEFORE_PROMOTION=1` to make it a **refusal** (default off to keep existing workflows).
- History (HOD/Dean, existing branch scope): filters year, semester, department, faculty, subject, active/archived, feedback type (default Main). Per faculty: each term with subjects, average and change vs previous term, plus per-subject trend across terms. Rounds are never mixed across terms.

## Verification (exact)
`python -m pytest tests/test_semester_lifecycle.py` → 26 passed.
Full suite, `python -m pytest -q -p no:randomly --ignore=tests/test_student_default_password.py`, pristine export of HEAD vs this branch: **267 failed / 304 errors in both, identical sets, no new failure.** These failures exist because the timetable workbook (`FEEDBACK_XLSX`) is not in the repository, so every test using the shared session database cannot run here. The recorded baseline of 334 passed (2026-11-13) was not reproducible here and must be re-run where the workbook exists. `test_user_reference_list_matches_schema` fails on pristine too (`teacher_report_access.changed_by`, `historical_scores.imported_by` missing from `USER_REFERENCES`); not changed.
Mutation check: removing the session-scope fix makes `test_reused_timetable_code_never_leaks_between_terms` fail.
Production database never opened; every test uses a temporary SQLite file.

## Limitations / risks
- Not run against PostgreSQL (SQL uses only the shared dialect and `INSERT OR IGNORE`, which the adapter translates; `BEGIN IMMEDIATE` is skipped there). Needs a staging run.
- The legacy `assignments` table is unique on (roll, course, emp) with no term; repeat enrolments in the same course are ignored there. It is not used for feedback.
- Archiving does not hide anything from existing reports (forms stay `closed`), by design.
- Students in two timetables of one workbook are now refused; confirm real workbooks never do this.
- `academic_years.is_active` is still never set (Dean dashboard defaults to "All years").
- Template pages were exercised with logged-in HOD/Dean but not visually reviewed in a browser.
- No synthetic multi-year data was created, per instructions; the tests use a few rows per term and two semesters, not multiple academic years.

## Operating instructions
**Archive:** Admin → Semester archive. Close all feedback forms for the department's semester (HOD closes phases, or Admin → Forms). The row shows "Ready to archive"; tick it (several at once is fine), add a note, tick the acknowledgement if warned, Archive selected. Restore from the same page with a reason.
**New semester:** archive the previous semester of those students first, then Admin → Import: choose the new semester number and academic year, upload the workbook, review the file check, import. Roll numbers and employee codes stay the same, so students are promoted and faculty reused automatically. Re-uploading the same file changes nothing. A refusal lists every problem and nothing is saved.
**History:** HOD → History, Dean → Historical.
