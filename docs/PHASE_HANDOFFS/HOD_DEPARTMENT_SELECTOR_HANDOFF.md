# HOD Department Selector Handoff

## 2026-12-15 - Timetable progress workbook

The shared Dean and HOD progress workbook labels Submitted, Total Students, Remaining and Submitted % under each timetable. Remaining equals total eligible students minus submitted students, matching the separate Pending sheet. Existing download permissions and filters are unchanged. No migration required.

`python -m pytest -o addopts= -q tests/test_dean_dashboard_counts.py tests/test_hod_department_progress.py --tb=short` passed 15 tests on SQLite, including both export routes and a two-timetable workbook.

## HOD progress defaults

Supersedes the four required selections. Missing or cleared filters default to all authorized departments, semesters, timetables and phases. All phases counts each eligible student once per group and any eligible submission counts as submitted. Downloads follow the chart. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py --tb=short passed 53 with 5 skipped. Chromium verified initial defaults and department switching. Full suite and PostgreSQL not run.

## 2026-12-15 - HOD progress filters

The Overview progress panel and /hod/pending wait for explicit department, semester, timetable and phase choices. All and Compare are intentional selections. Partial links, including legacy form-only links, show filters without counts. The PDF and Excel routes return 404 for incomplete selections. No migration is needed.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_pending_form_filters.py tests/test_hod_department_selector.py tests/test_pending_all_categories.py --tb=short` ran with 26 passed and 4 skipped.

**Date:** 2026-11-30. **Status:** implemented in the working tree; not committed, not deployed. No migration.

## Behavior
- The HOD Overview (`/hod/`) shows a **Department** selector above the four tabs. It lists only departments in the HOD's own scope (`scoped_branches`). With more than one department the first choice is "All my departments"; with exactly one department there is no "All" choice.
- The choice is the URL parameter `branch_id`. `hod._selected_branch()` re-checks it against the HOD's departments on every request; an id outside that scope is ignored (treated as "all my departments"), so a hand-edited URL cannot open another department's data.
- It narrows: the banner counts, category overview, Recent Forms, Teachers by Score Band (chips, downloads, mail form), Pending submissions (list, access-code PDF/ZIP) and Feedback Results (tabs, filters, PDF link).
- Feedback Results' old **Branch** box was removed; the selected department shows as text and is carried in a hidden field.
- Teacher access codes are still bound to **all** of the HOD's departments, so a code does not change with the selector.

## Files
`feedback_system/hod.py` (`_selected_branch`, `dashboard`, `pending`, `_access_code_teachers`, `results`), templates `hod_dashboard.html`, `_hod_bands.html`, `hod_pending.html`, `hod_results.html`, and new `tests/test_hod_department_selector.py`.

## Verification (this sandbox)
- `tests/test_hod_department_selector.py`: 9 passed. 8 of them fail on the code before this change; the ninth (other-department id ignored) passes either way.
- Regression: `pytest -k "hod or dean or pending or result or band or teacher_report"` has the same 72 failures before and after this change (none new). Those failures come from the sandbox: no timetable workbook import and `pyotp` not installed (a throwaway stand-in outside the repo was used to import the app). They are not explained further here.
- Not checked: a real browser, the PDF output, PostgreSQL. Run the full suite on a normal environment before deploying.

## Limitations
- Changing the department reloads the Overview and resets the Score Band chips (semester, time table, form name) because those options differ per department.
- Opening `/hod/results` directly has no selector; use the Overview or pass `?branch_id=`.
