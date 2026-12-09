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
