# Semester Lifecycle and Archive Management Handoff

## 2026-12-06 — Follow-up on main based on c26fead

### Fixes and data boundaries

- `feedback_system/import_data.py` previously treated uploads to the same department as retries without checking the student's timetable. It now compares each roll's incoming department and timetable against non-deleted enrolments and timetables for that academic year and semester. An exact retry is valid. Changing either component rejects the whole upload. Different years and semester promotions remain supported. SQLite takes a write lock before validation and PostgreSQL serializes timetable imports with a transaction advisory lock.
- Only main employee codes participated in the old identity check. The importer now splits multi-person Second Faculty cells on lab rows before writes and validates those codes alongside main faculty against incoming rolls and existing usernames. The admin route reports validation errors with HTTP 422 and releases the claim so a corrected workbook can be retried.
- `feedback_system/semester_lifecycle.py` now assigns distinct SQL aliases to year, branch and both actor fields. PostgreSQL dictionary rows previously collapsed duplicate name columns. This replaced the year in labels and archive audit text and could hide the archiver before restoration. Actor display falls back to username when a name is missing.
- Schema v35 needs no additional migration. Existing duplicate enrolments, missing assignments and inaccurate historical audit text require separate review. This change performs no historical repair.

### Independent verification

Run from a clean checkout using disposable databases, a clean environment and synthetic data. The focused selection is:

```sh
python -m pytest tests/test_semester_lifecycle.py tests/test_import_lab_room_second.py tests/test_second_faculty_multi_cell.py --tb=short
```

- **SQLite 3.49.1 and PostgreSQL 17.11 each passed 47/47** with Python 3.12.10. The selection includes 32 lifecycle, 5 lab/room import and 10 multi-person Second Faculty tests. Five are parser-only. Tests cover cross-upload conflicts, identity preservation, corrected HTTP retry, archive labels and actors, audit content, rollback after writes and native schema inspection.
- The default fixtures explicitly select SQLite. For PostgreSQL an external pytest plugin replaced the test modules' application factory binding with a wrapper that supplied a fresh database URL per application. It verified the local cluster data directory before creating databases. Reproduce with an equivalent isolated fixture override. Setting an environment URL alone will still run SQLite. The local runner, generated records and credentials are excluded from Git.
- A separate serial scenario per backend used 60 students, one Main and two Second Faculty, two phases, Main, Lab and two Second forms per phase across semesters 3–7. Each run verified 40 closed forms, 2,400 submissions and 2,400 response rows, duplicate rejection, stable identities, category ownership, historical counts, archive, restore and reimport.
- A populated v34 database created with `e164273` contained three closed forms and six submissions. On both backends the upgrade to v35 followed by archive and restore preserved all inspected values across 14 domain tables.

### Completed full SQLite regression comparison

The full rerun for the fixes in `edbe786` finished in 32 minutes 15 seconds with **742 passed, 263 pre-existing failures, 304 pre-existing errors and 55 skipped tests**. Comparing test names and outcomes against `c26fead` showed **zero new regressions**. All baseline outcomes matched. Six new lifecycle cases passed, raising the pass count from 736 to 742.

The full run collected tests before the final admin retry case and the strengthened rollback assertion. Both passed in the separate 47/47 focused runs on SQLite and PostgreSQL. The admin test, `test_admin_rejects_conflicting_second_code_and_allows_corrected_retry`, verified HTTP 422 for a conflicting Second Faculty code, release of the failed import claim and successful import of the corrected workbook. The 742 passes exclude this additional test.

### Pending for independent review

- Investigate the pre-existing failures and errors. Run `python -m pytest --tb=short` again with a representative sanitized timetable via `FEEDBACK_XLSX` and the optional browser and PDF dependencies. The original workbook is absent from Git.
- Prior failures include teacher-login tests expecting a CSRF form on a redirect, missing user-reference entries for `teacher_report_access.changed_by` and `historical_scores.imported_by`, and Excel assertions involving the Lab suffix. The earlier synthetic HOD run passed 24/27, with three teacher authorization checks blocked at login. Recheck those flows independently.
- The same-subject-code comparison grouping issue is deferred. Concurrent import, archive and submission races, browser workflows, hosted pooler behavior and load testing remain pending. Use isolated local or staging data only.

## Original implementation record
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
