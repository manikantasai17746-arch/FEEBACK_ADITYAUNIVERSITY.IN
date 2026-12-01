# Excel Summary Report (HOD + Dean) Handoff

**Date:** 2026-12-01. **Status:** written, not committed, not deployed. No migration, no new dependency
(openpyxl already required; Pillow, which reportlab already pulls in, draws the logo and is optional).

## Behavior
- HOD: Teacher Reports page -> **Excel summary** button -> `/hod/summary-excel`.
  Dean: Dashboard Quick Actions -> **Excel Summary Report** -> `/dean/summary-excel`.
- The page asks for: semester / phase / academic year (only combinations that have closed or archived forms),
  department (HOD / Dean with several departments: one department or all) and the feedback types (Main / Second / Lab).
- The download (`/hod/summary-excel.xlsx`, `/dean/summary-excel.xlsx`) is one workbook with **one sheet per
  department**, laid out like the manual "III Sem Phase-I Feedback Summary Report" sheets: logo, "Applicable for
  Students of Aditya Engineering College (A)", "DEPARTMENT OF <code>", then S.no, Staff Name, Employee ID,
  Subject Name, Semester, Branch-Section ("CSE - Time Table-1"), Total Eligible Students, Responded Students,
  Total Percentage, Overall Percentage. S.no / name / ID / overall are merged over a teacher's rows.
  Overall Percentage = `teacher_report.overall_average` over the teacher's rows on that sheet (simple mean of the row
  scores, rows without responses left out, "-" if none), so it matches the teacher PDF's Overall Average.
- Only closed / archived forms. Numbers come from `scoring.form_marks` and `services.response_count`, the same as
  the teacher PDF, so they agree. Responded = students who submitted; Eligible = active students enrolled in that
  teacher's sessions of the section (`services.eligible_count_for_sessions`), never below Responded. No response -> "-".
- Scope: `scoped_branches(user)` (HOD = own departments, Dean = his scope). `pick_department` ignores a
  `branch_id` outside the scope. Each download is audited (`hod.summary_excel` / `dean.summary_excel`).

## Files
New: `feedback_system/summary_excel.py` (own blueprint), `templates/summary_excel.html`,
`tests/test_summary_excel.py`. One-line edits: `__init__.py` (register blueprint), `hod_teacher_reports.html`
(button), `dean_dashboard.html` (quick action).

## Verification (this sandbox)
- `tests/test_summary_excel.py`: 6 passed; `tests/test_teacher_report.py`: 26 passed (a minimal stand-in runner was
  used because pytest / pyotp could not be installed offline).
- A sample workbook was rendered through LibreOffice and checked by eye. Not checked: a real browser, PostgreSQL,
  the deployed site, real department data.

## Column selection (2026-12-01, branch `summary-excel-column-selection`, not merged)
- "Download Excel summary" opens a dialog listing the 10 columns (all ticked); only ticked columns are exported,
  in the usual order. Sent as `cols=<key>` query values; none / no valid value = all columns (also the no-JS case).
- Only teacher-level columns (S.no, name, ID, overall, optionally semester) = one row per teacher.
- Files: `summary_excel.py`, `summary_excel.html`, new `static/js/summary_columns.js`, `tests/test_summary_excel.py`.
  No migration, no new dependency. The form now has `data-no-loader` (a download does not leave the page).
- Verified: `tests/test_summary_excel.py` passes; Chromium desktop and phone-width download checks on a temporary
  SQLite database. `pyotp` / `qrcode` were not installed and were stubbed outside the repository. Two tests in
  `tests/test_teacher_report.py` fail the same way without this change (cause not investigated). Not run: the rest
  of the suite, PostgreSQL, the deployed site.

## Optional columns (2026-12-01, branch `summary-excel-column-selection`)
- The first column-selection change was merged (PR #77). Added 9 columns, unticked by default: Not Responded,
  Response Rate %, Feedback Type, Subject Code, Department, Academic Year, Phase, Performance Band
  (`hod.SCORE_BANDS` on Total Percentage) and Question-wise Scores (one column per question wording on the sheet,
  `scoring.compute_form_scores`, '-' where not asked). No pick / no-JS = the original 10 columns.
- Verified: `tests/test_summary_excel.py`; Chromium download check on temporary SQLite data (pyotp / qrcode
  stubbed outside the repository). Not run: full suite, PostgreSQL, real department data.
