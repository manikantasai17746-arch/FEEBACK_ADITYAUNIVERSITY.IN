# Faculty Details list (PDF + Excel) — handoff (2026-12-02)

Branch `faculty-directory-pdf-excel` (from `main`, not merged, not deployed, not pushed).

## What it does
A department "Faculty Details" sheet like the CSE faculty list: **Sl.No, Name, Photo,
Designation, Course Expertise (Course taught for no. of times)**.

| Role | Where | Scope |
|---|---|---|
| HOD | Teacher Reports page, buttons "Faculty list (PDF / Excel)" → `/hod/faculty-directory.pdf|xlsx` | HOD's departments |
| Dean | Teacher Reports page, same buttons → `/dean/faculty-directory.pdf|xlsx` | Dean's departments |
| Admin | Teachers page → "Faculty details" → `/admin/faculty-directory` (page) and `/admin/faculty-directory.pdf|xlsx` | all departments, or one with `?branch_id=` |

* PDF: one section per department, each on a new page, logo + "DEPARTMENT OF …" + "Faculty Details" +
  the table (Times, grey header row, photo or initials).
* Excel: one worksheet per department (sheet name = department name, or the department code when the
  name is over Excel's 31-character limit), small embedded photo, Emp Code column added.
* `?branch_id=` narrows to one department; HOD/Dean get 403 outside their scope, Admin 404 for an unknown id.

## "Times taught" rule (owner decision)
Number of **distinct (academic year, semester) terms** in which the teacher was the Main Faculty of that
subject in an imported timetable of the department. First time = 1, second = 2, …; several sections of one
subject in a term count once; subject spelling/case is ignored. Because it is derived from imported
timetables, **the number grows with each imported semester** and only covers imported history.
Courses are listed most-taught first.

## Designation (owner decision)
Uses `users.designation` of the teacher account (falls back to an HOD/Dean account of the same Emp code).
The admin **photo import sheet now reads an optional "Designation" column** (`photos.apply_designations`):
it saves on active *teacher* accounts only, even for rows with no picture; a blank cell never clears a
value; HOD/Dean accounts are not touched; audited as `photos.import.designation`. Import page shows the count.
Order in the list: HoD, Deputy HoDs, Professors, Associate, Assistant, others, no designation.

## Files
New: `feedback_system/faculty_directory.py`, `templates/admin_faculty_directory.html`,
`tests/test_faculty_directory.py`. Changed: `__init__.py` (blueprint), `photos.py`, `admin_photos_import.html`,
`admin_teachers.html`, `hod_teacher_reports.html`, `dean_teacher_reports.html`.
No migration, no new dependency, read-only (only an audit entry is written), GET routes only (no CSRF needed).
Excel text cells are stored as text so imported values can never run as formulas.

## Verification (2026-12-02, SQLite, Python 3.13, `pyotp`/`segno` replaced by minimal stand-ins kept outside the repo)
* `pytest tests/test_faculty_directory.py` — **28 passed** (counts, term rule, scope, sorting, PDF text, Excel
  sheets/photos/formula safety, role gates, audit, designation import).
* Neighbouring suites `test_teacher_report`, `test_dean_teacher_reports`, `test_photo_import_missing_list`,
  `test_photo_import_no_limit`, `test_photos_phase1`: **15 failed, 53 passed, 13 errors both on the untouched
  code and with this change; the failing/erroring test IDs are identical.** Not root-caused here (the
  `test_photos_phase1` errors need the real timetable workbook, which is absent from this checkout).
* Rendered a 4-teacher sample PDF and checked the layout by eye.
* Not run: the full suite, PostgreSQL, a browser, real uploaded photos at scale (64 faculty), the deployed site.

## Known limits / open questions
* Only teachers who have at least one class session in the department's imported timetables are listed;
  inactive teachers are left out.
* Second-faculty / lab-only assignments are **not** counted as "taught" (only Main Faculty class sessions).
* Counts are per department (a teacher's classes in another department appear on that department's sheet).
* Teaching done before the first imported semester is not known; add it only if management supplies it.
* HODs with timetable-level allocations still get the whole department (branch scope), like the teacher list.
