# HOD semester import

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
