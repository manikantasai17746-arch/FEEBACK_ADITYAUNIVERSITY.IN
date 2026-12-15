# HOD pending submissions

## HOD progress by phase

On /hod/ and /hod/pending, All phases shows separate Phase 1 and Phase 2 charts with a common scale and individual Excel links. A student counts as submitted once per group after any eligible submission within that phase. Unclassified forms are excluded from the comparison. Individual phase filters, Dean reporting and direct legacy combined Excel URLs retain their prior scope. No migration required. Deploy the HOD Python, template and CSS together.

- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_department_progress.py --tb=short` passed 13.
- `PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_department_progress.py tests/test_hod_archived_overview.py tests/test_hod_overview_teacher_reports_card.py tests/test_hod_publish_progress.py tests/test_dean_dashboard_counts.py tests/test_hod_dashboard_unique_counts.py --tb=short -rs` passed 26 with no skips.
- `PYTHONPATH=.:tests:/tmp/pgdeps python ../work/phase_ui.py` (temporary Chromium check using synthetic SQLite data) verified side-by-side at 1440px and stacked at 390px on /hod/pending. No live deployment, PostgreSQL or full suite testing.

## 2026-12-15 - Dean pending student dialog

The Close form uses data-no-loader to avoid triggering the navigation logo. The dean_pending_preview test passed and headless Chrome checks at 390px and 1440px confirmed Close and Escape leave the loader hidden.

Pending Students opens a modal on Overview with an independently scrollable timetable list and a fixed Close button. PDF and Excel links remain optional. No backend or migration changes.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py tests/test_pending_form_filters.py --tb=short` passed 21 tests. A headless Chrome check with synthetic roll numbers at 390px and 1440px verified modal opening, scroll containment, Close, Escape and focus return.

## 2026-12-15 - Pending students on Dean Overview

The chart now loads the selected group's roll numbers below both charts on the Dean Overview. Close clears the panel. The same Overview link works without JavaScript. The previous standalone URL redirects to Overview. PDF and Excel remain optional and Dean-only. No migration required.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py tests/test_pending_form_filters.py --tb=short` passed 21 tests. Node syntax and simulated open, close and focus checks passed. Browser appearance was not verified.

## 2026-12-15 - Dean pending student preview

The Dean chart links to /dean/pending/students for the selected group. The page shows pending roll numbers per timetable and links to PDF and Excel for the same filters. Students pending in two timetables appear in both sections. All three views share the Dean scope and private no-store responses. HOD access remains aggregate only. No migration required.

`python -m pytest -o addopts= -q tests/test_hod_department_progress.py tests/test_dean_dashboard_counts.py tests/test_pending_form_filters.py --tb=short` passed 21 tests on SQLite. No production or visual check was performed.

## Dean-only pending student lists

Supersedes earlier download permissions. Both dashboards show charts, four filters and aggregate Excel summaries. Only Deans can download roll lists at /dean/pending/students.pdf or /dean/pending/students.xlsx within their dashboard scope. The chart links to group and combined PDFs. HOD roll-list URLs including legacy teacher PDFs return 403. Deploy the routes and shared template together. No migration needed.

Chromium verified dashboard links at 390px and 1440px. Focused SQLite tests passed 72 with 5 skipped. PostgreSQL and the full suite were not run.

`PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,dean_dashboard_counts,hod_department_selector,pending_form_filters,dean_removed_hod_departments,pending_all_categories,deadline_and_pending,hod_category_pdf,pending_search}.py tests/test_dean_hod_scope.py::test_dashboard_has_one_view_link_per_hod_with_teachers_anchor tests/test_dean_hod_scope.py::test_out_of_scope_records_are_not_reachable tests/test_dean_hod_scope.py::test_non_dean_roles_are_refused --tb=short`

## HOD timetable pending PDF

The chart's group and combined pending links now use GET /hod/pending/students.pdf. Each timetable starts on a new page, without teacher, subject, category, notes or footer. Each page contains that section's members pending in the selected chart group. Students in multiple sections can appear on multiple pages. Missing rolls are omitted. The legacy XLSX route shares the section grouping. Progress summary remains Excel. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 53 with 5 skipped. Verified a rendered synthetic PDF. Full suite and PostgreSQL not run.

## Download Pending buttons

Each chart group with pending students now has a direct Download Pending link under its label. The two combined downloads remain available. No backend or migration changes. Chromium verified alignment and both group downloads at 390px and 1440px. PYTHONPATH=.:tests:/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_hod_department_progress.py tests/test_pending_form_filters.py passed 13 tests. Full suite not rerun.

## HOD pending student downloads

Below the chart, the progress summary and pending roll numbers have separate Excel links. GET /hod/pending/students.xlsx reuses the chart filters and HOD scope. The optional group selects one chart bar group. Compare timetables for separate timetable files. The response disables caching and excludes names and feedback content. Students without a roll number are omitted. Deploy the Python files, template and CSS together. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 52 with 5 skipped. Chromium checked 390px and 1440px layouts. PostgreSQL and the full suite were not run for this change.

## Pending progress phase filter

Department comes first and follows the HOD dashboard scope. Phase 1 and Phase 2 replace individual form options. Old form links select their phase. The chart and workbook default to Phase 2 when available, otherwise Phase 1. Forms without a recognized phase field or phase title are excluded. No migration required.

PYTHONPATH=/tmp/pgdeps python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 51 with 5 skipped. Chromium verified department switching, both phase choices and the filtered download link. The full suite and PostgreSQL were not rerun for this change.

## HOD pending progress and Excel summary

The Pending submissions panel and /hod/pending now show the progress chart only. This supersedes the previous teacher search, roll list and access-code controls. The teacher PDF and access routes remain unchanged. The chart uses published forms, counts a student once per group and treats any eligible submission in that group as submitted. Session timetables enforce HOD allocations even on forms spanning several timetables. Select one timetable or compare all. A student on two timetables can count in both bars.

GET /hod/pending/progress.xlsx uses the same department, pg_sem, pg_tt and pg_phase filters. The first sheet shows submitted, eligible and percent by department and timetable. Green starts at 80%, yellow at 75%, and lower values are red. The Pending sheet contains counts only. Deploy the Python modules, templates and static JS together. No migration or new dependencies. PostgreSQL was not run.

With PYTHONPATH=/tmp/pgdeps, python -m pytest -o addopts='' -q tests/test_{hod_department_progress,hod_department_selector,pending_search,pending_all_categories,deadline_and_pending,pending_form_filters}.py passed 51 with 5 skipped. Chromium verified tab visibility, comparison and a single timetable using synthetic data. The earlier python -m pytest -o addopts='' -q run collected the old UI assertions and reported 1502 passed, 226 skipped and 32 failed. The focused run covers the 11 superseded pending UI failures.

Re-running the other 21 test IDs with python -m pytest -o addopts='' -q $(cat /tmp/remaining) on both the working tree and a clean archive of e01d602 produced the same 19 failures and 2 passes. /tmp/remaining contained the FAILED node IDs excluding test_deadline_and_pending, test_hod_department_selector and test_pending_* modules. The full suite was not rerun after updating the UI tests.

## Previous search behavior (superseded)

**Goal:** let the HOD find a teacher quickly in the Pending submissions table (dashboard panel and `/hod/pending`).

**Behaviour**
- Client-side live search over the rows already on the page. It matches employee name, emp ID and subject name only (`data-q` on each `tr.pd-row`, lower-cased). Roll numbers and email are deliberately NOT searched.
- Shows "x of y teacher(s)", an empty-state message and a clear (x) button; Esc clears; Enter never submits.
- Teacher name and subject text are highlighted.
- View-only: no route, query, email or PDF behaviour changed. "Email all teachers with pending" still covers every teacher, whatever the search shows.

**Files**
- `templates/hod_pending.html`: search box, `data-q`, empty-state `<p>`, stylesheet + script links.
- `templates/hod_dashboard.html`: links the new CSS and JS (the panel is loaded by `hod_overview.js` via fetch + `innerHTML`, which strips inline `<script>`/`<style>`, so the logic lives in separate files and listens on `document`).
- `static/js/hod_pending_search.js`, `static/css/hod_pending_search.css` (new).
- `tests/test_pending_search.py` (new).

**Schema / migrations:** none. **Dependencies:** none. **Security:** no authorization change; the no-match message is set with `textContent`, highlights are HTML-escaped.

**Limitations**
- Searches the rows of the currently selected form only (change the form dropdown to search another form).
- The existing markup of the teacher cell was left unchanged because `tests/test_pending_all_categories.py` matches it exactly.

## Pending roll number dialog

On 2026-11-28, from `main` at `751a365`, the pending table gained a same-page dialog with the selected teacher, subject, count and scrollable roll list. The standalone page and the dashboard panel use the same template and delegated click handler. Browsers without native modal support can expand the inline list. The dialog uses the existing HOD-scoped completion data. Deploy `hod_pending.html`, `hod_pending_search.js` and `hod_pending_search.css` together. No migration is needed.

- A temporary rendered-template fixture with 150 synthetic rolls in one row and one in another passed in headless Chrome with 400 × 650 and 1440 × 900 window settings. The checks covered row isolation, scrollable content, viewport fit, both close buttons, focus return and the underlying scroll position. Command: `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 .check_roll_dialog.py`.
- `node --check feedback_system/static/js/hod_pending_search.js` passed.
- `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 -m pytest -q tests/test_pending_search.py tests/test_pending_all_categories.py tests/test_deadline_and_pending.py --tb=line -rs -o addopts=` gave 17 passed, 9 skipped, 5 failed and 5 setup errors. The skips required a second-faculty assignment. Five form creations lacked a subject, teacher or period, and five fixture lookups returned no record.
- `uv run --offline --no-project --with-requirements requirements-dev.txt python -X utf8 -m pytest -q tests --maxfail=5 --tb=line -rs -o addopts=` stopped after five account-setup failures. Four lookups returned no user and one page lacked the expected CSRF token. One browser module skipped because Python Playwright was unavailable.
