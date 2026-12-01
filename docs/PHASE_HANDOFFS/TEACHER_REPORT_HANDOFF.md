# Teacher report handoff (2026-11-28)

## Behaviour
- HOD: `/hod/teacher-reports` — per-teacher PDF and all-teachers PDF (Main, Second, Lab),
  closed/archived forms in the HOD's branches only.
- Teacher: public `/teacher-report` — Emp ID + access code. CSRF, rate limited, audited, no-store.
- Access code: HMAC of SECRET_KEY, teacher and covered branches. Nothing stored.
  Changing SECRET_KEY changes every code; one code cannot be revoked on its own.
- New forms use Excellent, Good, Average, Below average, Poor
  scored 5 / 4 / 3 / 2 / 1 points (= 100 / 80 / 60 / 40 / 20 %). Existing forms are unchanged.
- HOD publish buttons and pop-up removed. Publish routes and Admin publishing remain.

## Verification
- New and scoring tests: 40 passed (`tests/test_teacher_report.py`,
  `test_hod_ready_to_publish.py`, `test_form_marks.py`, `test_closed_form_marks.py`,
  `test_score_marks_consistency.py`).
- Broad run before/after (14 files ignored at collection: pyotp missing; pyotp/segno stubbed):
  identical set of 362 failing/erroring tests before and after; passes 282 -> 289 (before the
  last two new tests were added), 34 skipped. Those 362 were not root-caused one by one;
  messages include missing CSRF token on pages and empty timetable data.
- Not verified: PostgreSQL, deployed site, browser check of the HOD and public pages.

No migration and no new dependency (pdfplumber is used by tests only if installed).

## Comments-only download (2026-11-30)
- HOD `/hod/teacher-reports`: fourth button "Download comments only (PDF)" in the filter box.
  Route `GET /hod/teacher-reports/all-comments.pdf` (`hod.teacher_reports_all_comments`).
- Uses the existing `_filtered_reports()` (Main / Second / Lab ticks, HOD branch scope), then keeps only
  teachers and sections that have written comments. No comments -> redirect back with a message.
- PDF (`teacher_report.build_comments_pdf`): per teacher, comments grouped by subject, then section,
  each as a numbered table. Comment order is the one `report_entries` already provides (not answer /
  submission order). No scores, no student identity. Audited as `hod.teacher_report.comments_all`.
- No migration, no new dependency.
- Tests: 3 added in `tests/test_teacher_report.py`; whole file 26 passed (run with a minimal stand-in
  runner because pytest / pyotp were not installable offline). Not verified: PostgreSQL, deployed site, browser.

## Excel summary download (2026-12-01)
- HOD `/hod/teacher-reports`: fifth button "Summary report (Excel)" in the filter box.
  Route `GET /hod/teacher-reports/all-summary.xlsx` (`hod.teacher_reports_all_summary`).
- Uses the existing `_filtered_reports()` (Main / Second / Lab ticks, HOD branch scope).
  Audited as `hod.teacher_report.summary_xlsx`.
- Workbook (`teacher_report.build_summary_xlsx`) follows the III Sem Phase-I summary sheet: letterhead
  image, "DEPARTMENT OF <code>" title with semester / phase / academic year, then S.no, Staff Name,
  Employee ID, Subject Name, Semester, Branch-Section, Total Students, Total Percentage. One sheet per
  department (per department + semester + phase when a department has several); S.no, name and
  Employee ID are merged over a teacher's rows. Percentage is the section's feedback score, 2 decimals;
  blank when a section has no responses.
- Report entries gained `department_code`, `semester`, `phase`, `section_code`, `academic_year`
  (from the new `_section_parts` / `_department` helpers). `section` and the PDFs are unchanged.
- Decisions to confirm: "Total Students" is the number of students who responded (the app does not
  store class strength on the entry); the college line "Applicable for Students of Aditya Engineering
  College (A)" is a constant (`_COLLEGE_LINE`); the letterhead is the logo bundled at
  `static/img/aditya-logo-excel.png`, centred above the title (the sample's wide JPEG is not used).
- No migration, no new dependency (openpyxl was already required).
- Tests: 4 added in `tests/test_teacher_report.py`; whole file 30 passed (run with a minimal stand-in
  runner, because pytest / pyotp / segno are not installable offline). Layout also checked by
  converting the workbook to PDF with LibreOffice. Not verified: PostgreSQL, deployed site, Excel
  desktop, a real multi-department / multi-section HOD account.
