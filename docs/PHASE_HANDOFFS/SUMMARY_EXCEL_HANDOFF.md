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
