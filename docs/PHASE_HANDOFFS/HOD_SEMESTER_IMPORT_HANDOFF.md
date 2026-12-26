# HOD semester import

## Incremental re-imports

Semester imports compare the uploaded file with existing student accounts, timetable enrollments and session eligibility. Only new records are inserted, preserving existing enrollments and feedback submissions. Admin and HOD completion screens show the added record counts separately from totals in the file. Python and Jinja compilation passed; tests were not run for this change.

## Student progress after archiving Semester 3

Retained the archive exclusion already in c9d161a for /student/ and /student/progress. Extended the promotion regression through Semester 4 with the same academic year as Semester 3. Counts start fresh, archived submissions remain stored and other active enrolments remain eligible. No migration. Synthetic SQLite only, no production or full suite check.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py -k fresh --tb=short` passed 1, 20 deselected before merging.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py tests/test_student_dashboard_archived_term.py tests/test_student_deadline_ticker.py tests/test_student_portal_theme.py tests/test_hod_department_progress.py --tb=short -rs` passed 60, failed 1, no skips. Before merging the same command without test_student_dashboard_archived_term.py passed 55 with the same failure.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_student_portal_theme.py -k feedback_categories_on_forms_and_history_tabs --tb=short` reproduced the 302 instead of 200 on clean c9d161a (1 failed, 18 deselected).

## B.Tech semester progression

HOD /hod/import now offers optional B.Tech identification and continuation from an archived class. Use the same active rolls with the next timetable, then open new Phase 1 forms for those sessions. Archiving alone creates no enrolments. Semesters 1–2, 3–4, 5–6 and 7–8 share a year within each pair. Semester 8 supports explicit whole-class graduation, cleared on restore. Manual import remains available. /student/ prefers live enrolments and shows the inferred four-year batch for tagged timetables. Existing data is not automatically reclassified or repaired. Batch inference assumes uninterrupted progression.

Back up before deploying and run the normal startup migrations (50 adds timetables.is_btech and semester_lifecycle.graduated, both default zero). Verify on staging before rollout. Only synthetic SQLite data was used. No production changes.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py -k 'fresh or graduation' --tb=short` passed 3, deselected 18.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py tests/test_hod_import_listing.py tests/test_semester_lifecycle.py tests/test_student_deadline_ticker.py tests/test_student_flow_changes.py tests/test_student_phase_flow.py --tb=short -rs` passed 69, skipped 9 (5 require isolated PostgreSQL, 4 retired setup), failed 3 in student_phase_flow (redirect and missing CSRF tokens).
- On clean 76a1686, `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_student_deadline_ticker.py tests/test_student_flow_changes.py tests/test_student_phase_flow.py --tb=short` reproduced those three failures, 8 passed, 4 skipped.
- Local Chromium smoke check via temporary script `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/btech_ui.py` passed semester 1→2 and 2→3 autofill and manual year editing. Full suite not run.

## 2026-12-14 — Manual HOD semester selection

Removed the archived-class selector and automatic year override. Existing requests carrying a promotion token still receive server validation. No migration is required. Chromium confirmed the year stays editable when selecting Semester 2 after archiving Semester 1.

32 passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_hod_semester_import.py tests/test_hod_import_listing.py tests/test_hod_import_delete_term.py`.

## 2026-12-14 - HOD blank semester workbook

HODs can download an empty Excel workbook per assigned department above the import form. GET /hod/import/template/<branch_id>.xlsx uses the existing HOD scope and returns only headers. No migration is needed. The SQLite template test passed, including department restrictions and checking a filled workbook without saving it. The existing timetable ownership test failed once before the edit and passed on a focused rerun.

## 2026-12-13 — HOD import deletion

On /hod/import, select one active department, year and semester and confirm deletion. POST /hod/import/delete rechecks scope, selected timetables, forms and dependencies under lock. Empty open and draft forms are removed with the import. Saved student drafts, submissions, responses, results, closed forms and cross-term forms block deletion. Accounts stay intact. A single-department workbook can be uploaded again after its term is removed. No migration required.

SQLite checks passed in two overlapping runs. PostgreSQL and production were not verified.

- 42 passed with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_hod_import_delete_term.py tests/test_hod_import_listing.py tests/test_hod_semester_import.py tests/test_import_delete.py tests/test_import_lab_room_second.py`
- After adding stale selection and shared form tests, 44 passed and 5 skipped with `PYTHONPATH=/tmp/semdeps python -m pytest -o addopts='' -q tests/test_hod_import_delete_term.py tests/test_semester_lifecycle.py`

## Imported data display, 2026-12-13

The listing groups visible timetables by academic year and semester. It counts distinct subject codes and distinct user IDs within each role, including confirmed second faculty with an employee code. A person teaching both sections counts once in the semester and once in each section. Enrollment rows remain separate from class sessions in the query.

The newest semester and any semester with archived timetables open automatically. Each department retains its own phase indicators and archive controls. Pending phases have one short explanation, with other blockers listed separately. No schema or endpoint changes are needed.

SQLite verification on the local checkout

- `python -m pytest -o addopts= -q tests/test_hod_import_listing.py tests/test_hod_semester_import.py tests/test_hod_import_delete_term.py tests/test_import_lab_room_second.py -k "not slow"` passed 29 tests.
- `python -m pytest -o addopts= -q tests/test_unarchive_requests.py tests/test_hod_archived_overview.py tests/test_hod_hides_archived_terms.py tests/test_hod_picker_archived.py` passed 43 tests.
- `python -m pytest -o addopts= -q tests/test_hod_import_listing.py` passed all 6 after the final second faculty filter and allocation test change.
- Chrome rendered four synthetic CC semesters at 320, 390, 768 and 1180 pixels. Opening and closing the semester details worked with click and keyboard.
- The full application suite and PostgreSQL were not run for this update.

## Behaviour
- New page `/hod/import` (menu: **Import**): check a timetable `.xlsx`, then import it.
- Uses the same parser, validation, duplicate detection and single transaction as the Admin
  import (`read_upload` / `run_upload_import` in `import_data.py`).
- The whole file is refused if: any sheet (even an empty one) is not one of the HOD's
  department codes; a student already has an enrolment in another department; or a
  timetable is allocated to another HOD.
- An HOD who works from `hod_allocations` is given the imported, unowned timetables
  (`allocation_history.reason = 'semester_import'`). Such allocations do not lock the
  Admin's import deletion and are removed with it. HODs with no allocations get none.
- Delete stays Admin only. It still removes a whole semester + year, for all departments.
- Audit actions: `hod.import_timetable`, `hod.import_refused`.

## Deployment
No schema migration and no new dependency.

## Limitations
- Department transfers must be imported by the Admin.
- A roll number with no enrolment yet cannot be checked against a department.
- Not tested against PostgreSQL.

## Tests
`tests/test_hod_semester_import.py`. The tests that auto-import need
`FEEDBACK_XLSX` to point at the timetable workbook, because its committed file name differs
from the default.

Full suite (`pytest -q -n 4`, SQLite, 2026-12-08): before 1476 tests, 1152 passed, 256 failed,
63 errors, 5 skipped; after 1490 tests, 1166 passed, 256 failed, 63 errors, 5 skipped. No test
changed from passing to failing. The causes of the existing failures were not investigated.
