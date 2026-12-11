# HOD Active and Archived Data Overview

**Date:** 2026-12-09 · **Schema:** unchanged

## Behavior

- HOD navigation separates **Active Data** and **Archived Data**.
- Active overview counters, category summaries, and recent forms omit records associated with archived semester terms. Semester-lifecycle predicates account for forms linked through stored term context, their primary session, or covered sessions.
- `/hod/archive` is GET-only and read-only. It lists archived semesters only, with assignment, published, eligible, submitted, pending, and draft counts grouped by semester, category, and faculty. Its semester filter retains only archived terms.
- The archived page links to the existing archived semester history report view. No feedback, report, or other stored record is changed or deleted.
- HOD department and timetable allocation scoping is retained. No migration or backfill is required.

## Files

- `feedback_system/semester_lifecycle.py`: shared archived-form SQL predicate.
- `feedback_system/hod.py`: archived-term exclusions in active overview counts and read-only archive summary route.
- `feedback_system/templates/base.html`, `hod_dashboard.html`, `hod_archived_data.html`: navigation and views.
- `tests/test_hod_archived_overview.py`: active/archive separation, summary counts, filtering, and read-only rendering.

## Verification

- `/tmp/feedback-venv/bin/python -m pytest -q tests/test_hod_archived_overview.py tests/test_hod_timetable_scope.py` — **11 passed**.
- `/tmp/feedback-venv/bin/python -m pytest -q tests/test_semester_lifecycle.py -k 'not test_hod_and_dean_history_pages_are_scoped_to_their_departments'` — **33 passed, 5 skipped** (PostgreSQL-only cases).
- The unfiltered lifecycle suite has one failure in `test_hod_and_dean_history_pages_are_scoped_to_their_departments`, where the pre-existing history page does not render the expected archived term. The same test fails when run alone; it was not shown to be caused by this change.
- `git diff --check` passed. No browser check or PostgreSQL run was performed.

## Follow-up — summary embedded on Import page

The archived semester/category/faculty summary is now embedded in `/hod/import`, with department and archived-semester filters. The HOD dashboard and nav label is **Overview**. The separate `/hod/archive` route, template, and HOD navigation item were removed. The summary remains read-only and uses the existing HOD department and timetable scope; dashboard counts continue to omit archived terms. Archive lifecycle actions and stored records are unchanged.

Verification: `python -m pytest -q tests/test_hod_archived_overview.py tests/test_hod_semester_import.py tests/test_hod_timetable_scope.py` — **25 passed**. No schema change. Browser and PostgreSQL checks were not performed.

## Follow-up — exclude archived teachers from active result views

The Overview's Score Band and Feedback Results panels, their semester/timetable/form filters, and HOD performance-result routes now omit archived forms and teachers. Direct result-detail access and bulk result publishing reject archived forms. The archived summary remains on Import.

Verification: `python -m pytest -o addopts="" -r s tests/test_hod_archived_overview.py tests/test_hod_band_downloads.py tests/test_hod_category_pdf.py tests/test_hod_hides_archived_terms.py tests/test_hod_timetable_scope.py tests/test_hod_feedback_second_and_results.py tests/test_comparison.py` — **46 passed, 1 skipped** (`pdfplumber` unavailable). No schema change. Browser and PostgreSQL checks were not performed.

## Follow-up — hide archived faculty from comparison and reports

HOD comparison lists, teacher detail/PDF views, and teacher-report lists/downloads now exclude archived-term forms. Shared analytics and teacher-report helpers retain their previous defaults for Dean and public callers; HOD opts into the active-only behavior. The Import page remains the HOD access point for archived summaries. No schema change.

Verification:

- `python -m pytest -o addopts="" -r s tests/test_hod_archived_overview.py tests/test_hod_band_downloads.py tests/test_hod_category_pdf.py tests/test_hod_hides_archived_terms.py tests/test_hod_timetable_scope.py tests/test_hod_feedback_second_and_results.py tests/test_comparison.py tests/test_dean_bulk_result_popup.py` — **54 passed, 1 skipped** (`pdfplumber` unavailable).
- `python -m pytest -o addopts="" -r s tests/test_teacher_report.py tests/test_dean_teacher_reports.py tests/test_hod_archived_overview.py` — **45 passed, 16 skipped, 1 failed**. The failure is `test_student_form_shows_marks_for_the_new_scale`, which expects a template comment absent from `student_form.html`; that template is unchanged by this follow-up.
- Browser and PostgreSQL checks were not performed.

## Follow-up — remove archived feedback summary from HOD Import

The HOD Import page no longer shows the archived feedback summary cards/table, archive filters, or archived-report link. The archived-feedback query/helper was removed as it had no other callers. Stored feedback and reports were not changed or deleted. Imported-term status and archive controls remain available for import management. No schema change.

Verification: `python -m pytest -o addopts="" -r s tests/test_hod_archived_overview.py tests/test_hod_semester_import.py tests/test_hod_timetable_scope.py` — **27 passed**. `git diff --check` passed.

## Follow-up — clarify the Import and Archive page label

The HOD navigation item and page heading now read **Import and Archive** to reflect the existing import flow and per-department semester archive controls. The archived-feedback summary and separate archive page remain absent; archive behavior is unchanged.

## Follow-up — exclude archived forms from Form Management

HOD Form Management now applies the archived-form lifecycle predicate to the form list, summary counts, and subject options. This hides archived-semester forms (including forms associated through session links) from the active list while preserving all stored records.

Verification: `python -m pytest -o addopts="" -r s tests/test_hod_archived_overview.py tests/test_recent_forms_filters.py tests/test_recent_forms_search_close.py tests/test_form_deadline_change.py` — **22 passed**. No schema change.
